from contextlib import closing
import hashlib
import http.client
import json
from pathlib import Path
import sqlite3
import threading
from unittest.mock import patch

from agent_workflow import Store
from agent_workflow.migrations import V1_SCHEMA
from agent_workflow.projects import Project, project_id, projects_for
from agent_workflow.studio import StudioServer
from support import StoreCase


class StudioTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.server = StudioServer([self.root], me=self.me, port=0)
        self.project = next(iter(self.server.projects.values()))
        self.base = '/api/projects/' + self.project.id
        self.task_url = self.base + '/tasks/T'
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())

    def request(self, method, path, body=None, headers=None, token=True):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        data = json.dumps(body).encode() if body is not None else None
        sent = {'X-Engine-Token': self.server.token} if token else {}
        if body is not None:
            sent['Content-Type'] = 'application/json'
        sent.update(headers or {})
        try:
            conn.request(method, path, data, headers=sent)
            response = conn.getresponse()
            payload = response.read()
            self.assertIsNone(response.getheader('Access-Control-Allow-Origin'))
            return response.status, json.loads(payload)
        finally:
            conn.close()

    def post(self, suffix, body, status=200):
        code, payload = self.request('POST', self.task_url + suffix, body)
        self.assertEqual(status, code, payload)
        return payload

    def test_token_host_origin_content_type_and_methods(self):
        for headers, token in [({}, False), ({'X-Engine-Token': 'wrong'}, True), ({'X-Engine-Token': 'é'}, True)]:
            code, body = self.request('GET', '/api/meta', headers=headers, token=token)
            self.assertEqual(401, code)
            self.assertEqual('unauthorized', body['code'])
        self.assertEqual(401, self.request('GET', '/api/meta?token=' + self.server.token, token=False)[0])
        code, body = self.request('GET', '/api/meta', headers={'Host': 'evil.example'})
        self.assertEqual((403, 'forbidden_host'), (code, body['code']))
        for headers, expected in [({'Origin': 'https://evil.example'}, (403, 'forbidden_origin')),
                                  ({'Content-Type': 'text/plain'}, (415, 'unsupported_media_type'))]:
            code, body = self.request('POST', self.task_url + '/control', {'status': 'paused', 'reason': 'x'}, headers=headers)
            self.assertEqual(expected, (code, body['code']))
        for method in ('OPTIONS', 'PUT', 'DELETE', 'PATCH', 'HEAD'):
            # HEAD has no response body by HTTP convention.
            if method == 'HEAD':
                conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port)
                conn.request(method, '/api/meta', headers={'X-Engine-Token': self.server.token})
                self.assertEqual(405, conn.getresponse().status)
                conn.close()
            else:
                self.assertEqual(405, self.request(method, '/api/meta', token=False)[0])
        code, meta = self.request('GET', '/api/meta')
        self.assertEqual(200, code)
        self.assertEqual({'version', 'me', 'mode'}, set(meta))
        self.assertEqual('studio', meta['mode'])

    def test_missing_length_and_large_body(self):
        for length, expected in [(None, 411), ('262145', 413), ('-1', 400)]:
            conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
            try:
                conn.putrequest('POST', self.task_url + '/control')
                conn.putheader('X-Engine-Token', self.server.token)
                conn.putheader('Content-Type', 'application/json')
                if length is not None:
                    conn.putheader('Content-Length', length)
                conn.endheaders()
                response = conn.getresponse()
                self.assertEqual(expected, response.status)
                response.read()
            finally:
                conn.close()

    def test_invalid_fields_json_types_and_oversize_strings(self):
        for body in ([], {'status': [], 'reason': 'x'}, {'status': 'paused'},
                     {'status': 'paused', 'reason': 'x' * 20001}, {'status': 'x' * 513, 'reason': 'x'}):
            result = self.post('/control', body, 400)
            self.assertEqual('invalid', result['code'])
        for value in ('4', True, 0, 2**64):
            code, body = self.request('POST', self.base + '/tasks', {'request_key': 'new', 'objective': 'x',
                                      'destination': 'folder:' + str(self.root), 'owner': 'me', 'max_runs': value})
            self.assertEqual(400, code, body)

    def test_create_task_identity_is_bound_and_stable(self):
        data = {'request_key': 'new', 'objective': '虚构任务', 'destination': 'folder:' + str(self.root),
                'owner': 'me', 'actor': 'manager:spoof', 'submitted_by': 'human:spoof', 'max_runs': 3}
        code, task = self.request('POST', self.base + '/tasks', data)
        self.assertEqual(200, code)
        self.assertEqual(self.me, task['owner'])
        self.assertEqual('TASK-' + hashlib.sha256(b'new').hexdigest()[:8].upper(), task['id'])
        self.assertEqual(self.me, self.store.history(task['id'])[0]['actor'])
        self.assertEqual((200, task), self.request('POST', self.base + '/tasks', data))
        for destination in ('folder:relative', 'email:missing', 'folder:' + str(self.root / 'missing')):
            self.assertEqual(400, self.request('POST', self.base + '/tasks', {**data, 'destination': destination})[0])

    def test_question_input_owner_register_dismiss_control_and_approve(self):
        q = self.question()
        row = self.post('/questions/' + q['id'] + '/answer', {'answer': 'custom', 'actor': self.owner})
        self.assertEqual(self.me, row['answered_by'])
        first = self.post('/inputs', {'request_key': 'i1', 'text': 'feedback', 'submitted_by': self.owner})
        second = self.post('/inputs', {'request_key': 'i2', 'text': 'discard'})
        self.assertEqual(self.me, first['submitted_by'])
        self.post('/inputs/' + first['id'] + '/register', {'request_key': 'r'}, 409)
        self.post('/owner', {'owner': 'me', 'reason': 'take over', 'actor': 'manager'})
        req = self.post('/inputs/' + first['id'] + '/register', {'request_key': 'r', 'text': 'rewrite', 'locked': True})
        self.assertEqual('locked', req['status'])
        self.assertEqual('dismissed', self.post('/inputs/' + second['id'] + '/dismiss', {'reason': 'irrelevant'})['status'])
        self.assertEqual('paused', self.post('/control', {'status': 'paused', 'reason': 'pause'})['status'])
        self.assertEqual('ready', self.post('/control', {'status': 'ready', 'reason': 'resume'})['status'])
        artifact = self.output()
        self.assertEqual('valid', self.post('/approve', {'artifact_id': artifact['id'], 'actor': 'spoof'})['status'])
        code, snap = self.request('GET', self.task_url)
        self.assertEqual(200, code)
        self.assertTrue(snap['artifacts'][0]['intact'])
        self.assertIn('allowed', snap)
        self.assertEqual(200, self.request('GET', self.task_url + '/artifacts/' + artifact['id'])[0])
        self.post('/control', {'status': 'cancelled', 'reason': 'stop'})

    def test_object_task_mismatch_and_unknown_are_404(self):
        q = self.question()
        self.store.create_task('OTHER', owner=self.owner, objective='other', destination='x', event_id='other')
        url = self.base + '/tasks/OTHER/questions/' + q['id'] + '/answer'
        self.assertEqual(404, self.request('POST', url, {'answer': 'x'})[0])
        self.post('/questions/missing/answer', {'answer': 'x'}, 404)
        self.assertEqual(404, self.request('GET', self.base + '/tasks/missing')[0])

    def test_delivery_end_to_end_repeated_post_does_not_send_twice(self):
        artifact = self.output()
        approval = self.store.approve('T', artifact['id'], actor=self.owner)
        row = self.post('/deliveries', {'approval_id': approval['id'], 'authorized_by': 'spoof'})
        self.assertEqual('confirmed', row['status'])
        self.assertEqual(self.me, row['authorized_by'])
        count = len(self.store.history('T'))
        with patch('agent_workflow.channels.folder.FolderChannel.deliver',
                   side_effect=AssertionError('duplicate send')) as send:
            again = self.post('/deliveries', {'approval_id': approval['id']})
            send.assert_not_called()
        self.assertEqual(row, again)
        self.assertEqual(count, len(self.store.history('T')))
        self.assertEqual(1, len(list(self.root.glob('result*.txt'))))

    def test_no_channel_leaves_no_authorization(self):
        artifact = self.output()
        self.store.db.execute("UPDATE tasks SET destination='mail:unimplemented'")
        approval = self.store.approve('T', artifact['id'], actor=self.owner)
        before = self.store.snapshot('T')
        error = self.post('/deliveries', {'approval_id': approval['id']}, 409)
        self.assertEqual('no_channel', error['code'])
        self.assertEqual(before, self.store.snapshot('T'))

    def test_delivery_reconcile_not_sent_retry_and_candidate_guard(self):
        artifact, approval, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        # Repeated authorization of sending only reconciles; missing files remain sending.
        self.assertEqual('sending', self.post('/deliveries', {'approval_id': approval['id']})['status'])
        suffix = '/deliveries/' + delivery['id']
        self.assertEqual('sending', self.post(suffix + '/reconcile', {})['status'])
        self.assertEqual('not_sent', self.post(suffix + '/not-sent', {'reason': 'checked'})['status'])
        self.assertEqual('confirmed', self.post(suffix + '/retry', {})['status'])
        self.assertEqual('conflict', self.post(suffix + '/not-sent', {'reason': 'no'}, 409)['code'])
        self.post(suffix + '/retry', {}, 409)

    def test_busy_reads_with_empty_allowed_and_writes_conflict(self):
        second = StudioServer([self.root], me=self.me, port=0)
        thread = threading.Thread(target=second.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            with patch.object(self, 'server', second):
                self.assertEqual(200, self.request('GET', self.base + '/tasks')[0])
                code, snap = self.request('GET', self.task_url)
                self.assertEqual(200, code)
                self.assertTrue(all(not x for x in snap['allowed'].values()))
                self.assertEqual('busy', self.post('/inputs', {'text': 'x', 'request_key': 'i'}, 409)['code'])
                self.assertEqual(200, self.request('GET', '/api/attention')[0])

        finally:
            second.shutdown()
            second.server_close()
            thread.join(5)

    def test_migrate_live_project_states_and_missing_root(self):
        oldroot = self.root / 'old'
        (oldroot / 'state').mkdir(parents=True)
        with closing(sqlite3.connect(oldroot / 'state' / 'workflow.sqlite3')) as db:
            db.executescript(V1_SCHEMA)
        old = Project(oldroot)
        missing = Project(self.root / 'absent')
        self.server.projects[old.id] = old
        self.server.projects[missing.id] = missing
        url = '/api/projects/' + old.id
        self.assertEqual('needs_migration', self.request('GET', url + '/tasks')[1]['code'])
        code, result = self.request('POST', url + '/migrate', {})
        self.assertEqual(200, code, result)
        self.assertEqual(2, result['version'])
        self.assertTrue(Path(result['backup']).is_file())
        self.assertEqual('ready', old.state()['state'])
        self.assertEqual((200, {'version': 2, 'backup': None}), self.request('POST', url + '/migrate', {}))
        self.assertEqual(503, self.request('POST', '/api/projects/' + missing.id + '/migrate', {})[0])
        self.assertFalse(missing.root.exists())

    def test_project_dedup_and_identity(self):
        self.assertEqual(1, len(projects_for([self.root, self.root / '.'])))
        self.assertEqual(project_id(self.root), self.project.id)
        for actor in ('owner:x', 'human:', 'human: x', 'human:' + 'x' * 65):
            with self.assertRaises(ValueError):
                StudioServer([self.root], me=actor, port=0)
        with patch('agent_workflow.projects.project_id', return_value='collision'):
            with self.assertRaises(ValueError):
                projects_for([self.root, self.root / 'other'])

    def test_unexpected_exception_has_no_traceback_in_body(self):
        with patch('agent_workflow.studio.snapshot_payload', side_effect=RuntimeError('private internal detail')):
            code, error = self.request('GET', self.task_url)
        self.assertEqual((500, {'error': 'Internal error.', 'code': 'internal'}), (code, error))

    def test_unresolved_delivery_controls_and_allowed_match_store(self):
        _, _, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        before = self.store.snapshot('T')
        for status in ('paused', 'cancelled'):
            error = self.post('/control', {'status': status, 'reason': 'stop'}, 409)
            self.assertEqual('A send is unresolved; reconcile it or confirm it was not sent first.', error['error'])
        self.assertEqual(before, self.store.snapshot('T'))
        _, snap = self.request('GET', self.task_url)
        self.assertFalse(snap['allowed']['pause'])
        self.assertFalse(snap['allowed']['cancel'])

    def test_conflicting_primary_can_confirm_not_sent_and_retry_to_alt(self):
        from agent_workflow.channels import folder
        artifact, _, delivery = self.delivery()
        _, primary, alt, _ = folder.candidates(self.store, delivery['id'])
        primary.write_text('unrelated older file')
        digest = hashlib.sha256(primary.read_bytes()).hexdigest()
        self.store.begin_send(delivery['id'])  # Crash before publishing alt.
        suffix = '/deliveries/' + delivery['id']
        self.assertEqual('sending', self.post(suffix + '/reconcile', {})['status'])
        row = self.post(suffix + '/not-sent', {'reason': 'Checked the interrupted attempt'})
        self.assertEqual('not_sent', row['status'])
        self.assertEqual(self.me + ':Checked the interrupted attempt; primary=' + digest + '; alt=absent', row['evidence_id'])
        history = self.store.history('T')
        self.assertEqual(row, self.post(suffix + '/not-sent', {'reason': 'Checked the interrupted attempt'}))
        self.assertEqual(history, self.store.history('T'))
        self.assertEqual('confirmed', self.post(suffix + '/retry', {})['status'])
        self.assertEqual('unrelated older file', primary.read_text())
        self.assertEqual(artifact['sha256'], hashlib.sha256(alt.read_bytes()).hexdigest())
        self.assertEqual('delivered', self.store.task('T')['status'])

    def test_matching_candidate_blocks_not_sent_but_different_files_are_recorded(self):
        from agent_workflow.channels import folder
        artifact, _, delivery = self.delivery()
        _, primary, alt, _ = folder.candidates(self.store, delivery['id'])
        self.store.begin_send(delivery['id'])
        suffix = '/deliveries/' + delivery['id'] + '/not-sent'
        for candidate in (primary, alt):
            candidate.write_bytes((self.root / artifact['path']).read_bytes())
            before = self.store.snapshot('T')
            error = self.post(suffix, {'reason': 'checked'}, 409)
            self.assertIn('reconcile', error['error'])
            self.assertEqual(before, self.store.snapshot('T'))
            candidate.write_text('different ' + candidate.name)
        reason = 'x' * 20000
        result = self.post(suffix, {'reason': reason})
        self.assertEqual('not_sent', result['status'])
        self.assertEqual(self.me + ':' + reason + '; primary=' + hashlib.sha256(primary.read_bytes()).hexdigest()
                         + '; alt=' + hashlib.sha256(alt.read_bytes()).hexdigest(), result['evidence_id'])

    def test_unreadable_candidate_cannot_be_misreported_as_absent(self):
        from agent_workflow.channels import folder
        _, _, delivery = self.delivery()
        _, primary, _, _ = folder.candidates(self.store, delivery['id'])
        primary.write_text('present')
        self.store.begin_send(delivery['id'])
        with patch('agent_workflow.channels.folder._sha', side_effect=PermissionError('unreadable')):
            error = self.post('/deliveries/' + delivery['id'] + '/not-sent', {'reason': 'checked'}, 409)
        self.assertIn('Cannot inspect', error['error'])
        self.assertEqual('sending', self.store.delivery_context(delivery['id'])['delivery']['status'])

    def test_duplicate_unresolved_authorization_uses_reconcile_not_deliver(self):
        _, approval, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        before = self.store.snapshot('T')
        with patch('agent_workflow.channels.folder.FolderChannel.deliver',
                   side_effect=AssertionError('must reconcile, never resend')) as send:
            self.assertEqual('sending', self.post('/deliveries', {'approval_id': approval['id']})['status'])
            send.assert_not_called()
        self.assertEqual(before, self.store.snapshot('T'))
