from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import json
import sqlite3
import threading
import time
from unittest.mock import patch

from agent_workflow import Store
from agent_workflow.channels import folder
from agent_workflow.studio import StudioServer
from support import StoreCase


class StudioEdgeTests(StoreCase):
    def server(self, roots=None):
        server = StudioServer(roots or [self.root], me=self.me, port=0)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01})
        thread.start()
        def stop():
            server.shutdown(); server.server_close(); thread.join(5)
            self.assertFalse(thread.is_alive())
        self.addCleanup(stop)
        return server

    def request(self, server, method, path, data=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
        sent = {'X-Engine-Token': server.token, 'Content-Type': 'application/json'}
        sent.update(headers or {})
        try:
            connection.request(method, path, data, sent)
            response = connection.getresponse()
            body = response.read()
            return response.status, body
        finally:
            connection.close()

    def test_invalid_json_and_static_without_token(self):
        server = self.server()
        pid = next(iter(server.projects))
        url = f'/api/projects/{pid}/tasks/T/inputs'
        for body in (b'{', b'{"text": NaN}', b'null', b'"string"', b'\xff'):
            status, payload = self.request(server, 'POST', url, body)
            self.assertEqual(400, status, payload)
            self.assertEqual('invalid', json.loads(payload)['code'])
        status, body = self.request(server, 'GET', '/', headers={'X-Engine-Token': ''})
        self.assertEqual(200, status)
        self.assertTrue(body)
        status, body = self.request(server, 'GET', '/api/events?token=%E4%B8%AD%E6%96%87',
                                    headers={'X-Engine-Token': ''})
        self.assertEqual(401, status)
        self.assertEqual('unauthorized', json.loads(body)['code'])

    def test_matching_alternate_file_blocks_manual_not_sent(self):
        artifact, _, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        _, primary, alt, _ = folder.candidates(self.store, delivery['id'])
        server = self.server()
        # Install matching receiver bytes after startup reconciliation has run.
        alt.write_bytes((self.root / artifact['path']).read_bytes())
        pid = next(iter(server.projects))
        url = f'/api/projects/{pid}/tasks/T/deliveries/{delivery["id"]}/not-sent'
        status, payload = self.request(server, 'POST', url, json.dumps({'reason': 'absent'}))
        self.assertEqual(409, status)
        self.assertIn('reconcile', json.loads(payload)['error'])
        self.assertFalse(primary.exists())
        self.assertEqual('sending', self.store.delivery_context(delivery['id'])['delivery']['status'])

    def test_multiple_projects_aggregate_ready_and_busy_running(self):
        other = self.root / 'other'
        with Store(other) as store:
            store.create_task('OTHER', owner=self.owner, objective='other', destination='x', event_id='o')
            run = store.queue_run('OTHER', actor=self.owner, request_key='run')
            store.claim_run(run['id'], worker='w')
        lock_owner = self.server([other])
        server = self.server([self.root, other, self.root / 'missing'])
        q = self.question()
        status, payload = self.request(server, 'GET', '/api/attention')
        data = json.loads(payload)
        self.assertEqual(200, status)
        self.assertEqual(1, data['running'])
        self.assertEqual(q['id'], data['items'][0]['object_id'])
        states = {p['state'] for p in json.loads(self.request(server, 'GET', '/api/projects')[1])['projects']}
        self.assertEqual({'ready', 'busy', 'unavailable'}, states)

    def test_changed_version_is_rechecked_on_each_request(self):
        server = self.server()
        pid = next(iter(server.projects))
        with closing(sqlite3.connect(self.root/'state'/'workflow.sqlite3')) as db:
            db.execute('PRAGMA user_version=1')
        status, payload = self.request(server, 'GET', f'/api/projects/{pid}/tasks')
        self.assertEqual(409, status)
        self.assertEqual('needs_migration', json.loads(payload)['code'])
        with closing(sqlite3.connect(self.root/'state'/'workflow.sqlite3')) as db:
            db.execute('PRAGMA user_version=99')
        status, payload = self.request(server, 'GET', f'/api/projects/{pid}/tasks')
        self.assertEqual(503, status)
        self.assertEqual('unavailable', json.loads(payload)['code'])

    def test_periodic_sse_ping_and_fresh_connect_hello(self):
        server = self.server()
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
        with patch('agent_workflow.events.PING_SECONDS', .05):
            conn.request('GET', '/api/events', headers={'X-Engine-Token': server.token})
            response = conn.getresponse()
            try:
                self.assertEqual(200, response.status)
                self.assertEqual(b'retry: 2000\n', response.readline())
                received = b''
                for _ in range(20):
                    line = response.readline()
                    self.assertTrue(line)
                    received += line
                    if b': ping\n' in received:
                        break
                self.assertIn(b': ping\n', received)
                self.assertIn(b'event: hello\ndata: {}', received)
            finally:
                response.close(); conn.close()

    def test_two_folder_sends_share_project_mutex_across_connections(self):
        _, _, first = self.delivery()
        self.store.create_task('OTHER', owner=self.owner, objective='other', destination='folder:'+str(self.root), event_id='o')
        artifact = self.output(task='OTHER', key='other', filename='other.txt')
        approval = self.store.approve('OTHER', artifact['id'], actor=self.owner)
        second = self.store.prepare_delivery(approval['id'], authorized_by=self.me)
        link = folder.os.link
        guard = threading.Lock()
        active, maximum = 0, 0
        def slow_link(*args):
            nonlocal active, maximum
            with guard:
                active += 1; maximum = max(maximum, active)
            try:
                time.sleep(.05)
                return link(*args)
            finally:
                with guard: active -= 1
        start = threading.Barrier(2)
        def send(identity):
            with Store.open_existing(self.root) as store:
                start.wait(timeout=3)
                return folder.deliver(store, identity)['status']
        with patch.object(folder.os, 'link', slow_link), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(send, [first['id'], second['id']]))
        self.assertEqual(['confirmed', 'confirmed'], results)
        self.assertEqual(1, maximum)
