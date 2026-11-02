"""Raw request-target regressions for the independently reported token bypass."""
import json
import socket
import threading
from unittest.mock import patch

from agent_workflow.studio import StudioServer
from agent_workflow.viewer import ViewerHandler, ViewerServer
from support import StoreCase


class RouteValidationTests(StoreCase):
    def start(self, server):
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01})
        thread.start()
        def stop():
            server.shutdown()
            server.server_close()
            thread.join(5)
            self.assertFalse(thread.is_alive())
        self.addCleanup(stop)
        return server

    def raw(self, server, method, target, *, token=None):
        data = json.dumps({'status': 'cancelled', 'reason': 'unauthenticated change'}).encode() if method == 'POST' else b''
        headers = (f'{method} {target} HTTP/1.0\r\nHost: 127.0.0.1\r\n'
                   f'Content-Type: application/json\r\nContent-Length: {len(data)}\r\n')
        if token is not None:
            headers += 'X-Engine-Token: ' + token + '\r\n'
        with socket.create_connection(('127.0.0.1', server.server_port), timeout=3) as sock:
            sock.sendall(headers.encode('ascii') + b'\r\n' + data)
            response = b''
            while chunk := sock.recv(65536):
                response += chunk
        head, body = response.split(b'\r\n\r\n', 1)
        return int(head.split()[1]), json.loads(body)

    @staticmethod
    def malformed(path):
        return ('/%2F' + path[1:], '/%2f' + path[1:], '/' + path, '//' + path,
                path[1:], path.replace('/api/', '/api//', 1),
                path.replace('/api/', '/api%2F', 1), path + '/')

    def test_studio_rejects_raw_aliases_before_auth_or_writes(self):
        server = self.start(StudioServer([self.root], me=self.me, port=0))
        base = '/api/projects/' + next(iter(server.projects)) + '/tasks/T'
        before = self.store.snapshot('T')
        for method, path in [('GET', base), ('POST', base + '/control')]:
            for target in self.malformed(path):
                for token in (None, server.token):
                    with self.subTest(method=method, target=target, authenticated=token is not None):
                        status, body = self.raw(server, method, target, token=token)
                        self.assertEqual(404, status, body)
                        self.assertEqual('not_found', body['code'])
                        self.assertNotIn('task', body)
            self.assertEqual(401, self.raw(server, method, path)[0])
        self.assertEqual(before, self.store.snapshot('T'))
        self.assertEqual(200, self.raw(server, 'GET', base, token=server.token)[0])

    def test_encoded_api_segment_still_requires_token(self):
        server = self.start(StudioServer([self.root], me=self.me, port=0))
        base = '/%61pi/projects/' + next(iter(server.projects)) + '/tasks/T'
        for method, path in [('GET', base), ('POST', base + '/control')]:
            self.assertEqual(401, self.raw(server, method, path)[0])
        self.assertEqual('ready', self.store.task('T')['status'])
        self.assertEqual(200, self.raw(server, 'GET', base, token=server.token)[0])

    def test_viewer_rejects_same_raw_aliases_and_keeps_legacy_errors(self):
        with patch.object(ViewerHandler, 'log_message'):
            server = self.start(ViewerServer(self.root, port=0))
            base = '/api/projects/' + next(iter(server.projects)) + '/tasks/T'
            for method in ('GET', 'POST'):
                for path in (base, '/api/tasks/T'):
                    for target in self.malformed(path):
                        with self.subTest(method=method, target=target):
                            status, body = self.raw(server, method, target)
                            self.assertEqual((404, {'error': 'Not found'}), (status, body))
            self.assertEqual(200, self.raw(server, 'GET', base)[0])
            self.assertEqual((405, {'error': 'Method not allowed'}), self.raw(server, 'POST', base))
