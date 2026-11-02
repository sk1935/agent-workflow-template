from contextlib import redirect_stderr
import http.client
import io
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import threading
import time
from unittest.mock import patch

from agent_workflow import Store
from agent_workflow.projects import project_id
from agent_workflow.studio import StudioServer
from agent_workflow.viewer import ViewerServer, ViewerHandler
from support import StoreCase


def frame(response):
    lines = []
    while True:
        line = response.readline()
        if not line:
            raise AssertionError('SSE closed before an event')
        if line == b'\n':
            if any(x.startswith(b'event:') for x in lines):
                return b''.join(lines)
            lines = []
        else:
            lines.append(line)


class LifecycleTests(StoreCase):
    def start(self, server):
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        def cleanup():
            server.shutdown()
            server.server_close()
            thread.join(5)
            self.assertFalse(thread.is_alive())
        self.addCleanup(cleanup)
        return server

    def sse(self, server, token=True):
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
        path = '/api/events' + ('?token=' + server.token if token else '')
        conn.request('GET', path)
        response = conn.getresponse()
        self.assertEqual(200, response.status)
        self.assertEqual('text/event-stream', response.getheader('Content-Type'))
        self.assertIn(b'event: hello\ndata: {}', frame(response))
        self.addCleanup(conn.close)
        self.addCleanup(response.close)
        return response

    def test_sse_notifies_committed_writes_with_query_token(self):
        server = self.start(StudioServer([self.root], me=self.me, port=0))
        response = self.sse(server)
        self.store.submit_input('T', actor=self.me, text='new', request_key='i')
        event = frame(response)
        self.assertIn(b'event: change', event)
        self.assertIn(project_id(self.root).encode(), event)
        # A second commit must still be seen, not hidden by a long read transaction.
        self.store.submit_input('T', actor=self.me, text='second', request_key='i2')
        self.assertIn(b'event: change', frame(response))

    def test_sse_detects_deletion_recreation_and_replacement(self):
        self.store.close()
        server = self.start(StudioServer([self.root], me=self.me, port=0))
        response = self.sse(server)
        path = self.root / 'state' / 'workflow.sqlite3'
        path.rename(path.with_suffix('.saved'))
        self.assertIn(b'event: change', frame(response))
        self.assertEqual('unavailable', next(iter(server.projects.values())).state()['state'])
        with Store(self.root):
            pass
        self.assertIn(b'event: change', frame(response))
        replacement = self.root / 'replacement'
        with Store(replacement) as store:
            store.create_task('NEW', owner=self.owner, objective='replacement', destination='x', event_id='new')
        (replacement / 'state' / 'workflow.sqlite3').replace(path)
        self.assertIn(b'event: change', frame(response))
        with Store.open_readonly(self.root) as store:
            self.assertEqual(['NEW'], [t['id'] for t in store.list_tasks()])

    def test_startup_reconciles_only_lock_owner_and_logs_to_stderr(self):
        artifact, _, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        (self.root / 'result.txt').write_bytes((self.root / artifact['path']).read_bytes())
        output = io.StringIO()
        with redirect_stderr(output):
            first = self.start(StudioServer([self.root], me=self.me, port=0))
        self.assertEqual('confirmed', self.store.delivery_context(delivery['id'])['delivery']['status'])
        self.assertIn('confirmed', output.getvalue())
        with patch('agent_workflow.studio.StudioServer._reconcile_startup', side_effect=AssertionError('busy must not reconcile')):
            second = self.start(StudioServer([self.root], me=self.me, port=0))
        self.assertEqual('busy', next(iter(second.projects.values())).state()['state'])
        first.server_close()
        self.assertEqual('ready', next(iter(second.projects.values())).state()['state'])

    def test_viewer_new_routes_are_readonly_and_legacy_shapes_unchanged(self):
        artifact = self.output()
        with patch.object(ViewerHandler, 'log_message'):
            server = self.start(ViewerServer(self.root, port=0))
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
            self.addCleanup(conn.close)
            def get(path):
                conn.request('GET', path)
                response = conn.getresponse()
                self.assertEqual(200, response.status)
                return json.loads(response.read())
            projects = get('/api/projects')['projects']
            base = '/api/projects/' + projects[0]['id']
            self.assertEqual(get('/api/tasks'), get(base + '/tasks'))
            self.assertEqual(get('/api/tasks/T'), get(base + '/tasks/T'))
            self.assertNotIn('allowed', get(base + '/tasks/T'))
            self.assertEqual(get('/api/tasks/T/artifacts/' + artifact['id']), get(base + '/tasks/T/artifacts/' + artifact['id']))
            self.assertEqual({'root', 'version'}, set(get('/api/meta')))
            conn.request('GET', '/api/attention')
            response = conn.getresponse()
            self.assertEqual(404, response.status)
            self.assertEqual({'error'}, set(json.loads(response.read())))
            self.assertFalse((self.root / 'state' / 'studio.lock').exists())
            stream = self.sse(server, token=False)
            self.store.submit_input('T', actor=self.me, text='new', request_key='input')
            self.assertIn(b'event: change', frame(stream))

    def child(self):
        process = subprocess.Popen([sys.executable, '-m', 'agent_workflow', 'studio',
                                    '--root', str(self.root), '--port', '0', '--handshake'],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        def cleanup():
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)
            for pipe in (process.stdin, process.stdout, process.stderr):
                if pipe is not None:
                    pipe.close()
        self.addCleanup(cleanup)
        self.assertTrue(select.select([process.stdout], [], [], 5)[0], 'no handshake')
        handshake = json.loads(process.stdout.readline())
        self.assertEqual({'port', 'token'}, set(handshake))
        return process, handshake

    def test_handshake_eof_and_sigterm_exit_with_sse_and_slow_clients(self):
        for stop in ('eof', 'sigterm'):
            with self.subTest(stop=stop):
                process, info = self.child()
                connection = http.client.HTTPConnection('127.0.0.1', info['port'], timeout=3)
                connection.request('GET', '/api/events?token=' + info['token'])
                response = connection.getresponse()
                self.assertIn(b'event: hello', frame(response))
                slow = socket.create_connection(('127.0.0.1', info['port']), timeout=3)
                slow.sendall((f"POST /api/projects/{project_id(self.root)}/tasks/T/inputs HTTP/1.1\r\n"
                              f"Host: 127.0.0.1\r\nX-Engine-Token: {info['token']}\r\n"
                              'Content-Type: application/json\r\nContent-Length: 100\r\n\r\n{').encode())
                started = time.monotonic()
                try:
                    if stop == 'eof':
                        process.stdin.close()
                        process.stdin = None
                    else:
                        process.send_signal(signal.SIGTERM)
                    stdout, stderr = process.communicate(timeout=2)
                    elapsed = time.monotonic() - started
                    self.assertLess(elapsed, 2)
                    self.assertEqual(0, process.returncode, stderr)
                    self.assertEqual('', stdout)
                    self.assertNotIn(info['token'], stderr)
                    self.assertNotIn('Traceback', stderr)
                finally:
                    response.close()
                    connection.close()
                    slow.close()

    def test_cross_process_lock_busy_api_then_released(self):
        first = self.start(StudioServer([self.root], me=self.me, port=0))
        process, info = self.child()
        connection = http.client.HTTPConnection('127.0.0.1', info['port'], timeout=3)
        self.addCleanup(connection.close)
        headers = {'X-Engine-Token': info['token'], 'Content-Type': 'application/json'}
        connection.request('GET', '/api/projects', headers=headers)
        response = connection.getresponse()
        self.assertEqual('busy', json.loads(response.read())['projects'][0]['state'])
        connection.request('POST', '/api/projects/' + project_id(self.root) + '/tasks/T/control',
                           json.dumps({'status': 'paused', 'reason': 'x'}), headers)
        response = connection.getresponse()
        self.assertEqual(409, response.status)
        self.assertEqual('busy', json.loads(response.read())['code'])
        first.server_close()
        connection.request('GET', '/api/projects', headers=headers)
        response = connection.getresponse()
        self.assertEqual('ready', json.loads(response.read())['projects'][0]['state'])
        process.stdin.close()
        process.stdin = None
        _, stderr = process.communicate(timeout=2)
        self.assertEqual(0, process.returncode, stderr)
        self.assertNotIn(info['token'], stderr)
