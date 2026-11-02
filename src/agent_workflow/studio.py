"""Authenticated local human-decision API. Store remains the final authority."""

from contextlib import contextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import sqlite3
import sys
import threading
from urllib.parse import parse_qs

from .attention import allowed, attention, running_runs, sort_key
from .channels import channel_for, project_lock
from .channels.folder import candidates, candidate_observations
from .errors import Conflict
from .events import EventHub
from .migrations import migrate
from .projects import projects_for, snapshot_payload
from .store import Store
from .viewer import ViewerHandler, _artifact, _version
from http.server import ThreadingHTTPServer

BODY_LIMIT = 256 * 1024


class APIError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


def _not_found():
    raise APIError(404, 'not_found', 'Not found.')


def _fields(body, required=(), optional=()):
    # Unknown fields, including all identity assertions, are deliberately ignored.
    result = {}
    for name in (*required, *optional):
        if name not in body:
            if name in required:
                raise ValueError(f'Missing {name}.')
            continue
        value = body[name]
        if name == 'locked':
            if not isinstance(value, bool):
                raise ValueError('locked must be a boolean.')
        elif name == 'max_runs':
            if type(value) is not int or value < 1 or value > 9223372036854775807:
                raise ValueError('max_runs must be a positive SQLite integer.')
        else:
            limit = 20000 if name in ('objective', 'question', 'text', 'answer', 'reason') else 512
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError(f'{name} must be a nonempty string of at most {limit} characters.')
            # Delivery identity is exact, not a display value that may be normalized.
            if name != 'destination':
                value = value.strip()
        result[name] = value
    return result


def _object(store, table, identity, task_id):
    row = store.db.execute(f'SELECT * FROM {table} WHERE id=?', (identity,)).fetchone()
    if row is None:
        _not_found()
    owner = row['task_id'] if table != 'deliveries' else store.delivery_context(identity)['approval']['task_id']
    if owner != task_id:
        _not_found()
    return dict(row)


class StudioServer(ThreadingHTTPServer):
    request_queue_size = 64
    daemon_threads = True
    block_on_close = False

    def __init__(self, roots, *, me='human:local', host='127.0.0.1', port=8766):
        if not isinstance(me, str) or re.fullmatch(r'human:\S.{0,63}', me) is None:
            raise ValueError('me must match ^human:\\S.{0,63}$.')
        if not 0 <= port <= 65535:
            raise ValueError('Port must be between 0 and 65535.')
        self.me, self.token = me, secrets.token_urlsafe(32)
        self.projects = projects_for(roots)
        self.version = _version()
        self.allowed_hosts = {'127.0.0.1', 'localhost', '::1', host.strip('[]').lower()}
        self._connections = set()
        self._connections_guard = threading.Lock()
        self._connections_done = threading.Condition(self._connections_guard)
        self.event_hub = None
        super().__init__((host, port), StudioHandler)
        try:
            for project in self.projects.values():
                project.exclusive = True
                if project.state()['state'] == 'ready':
                    self._reconcile_startup(project)
            self.event_hub = EventHub(self.projects)
        except BaseException:
            self.server_close()
            raise

    def _reconcile_startup(self, project):
        with Store.open_existing(project.root) as store:
            rows = list(store.db.execute("SELECT d.id,a.destination FROM deliveries d "
                                         "JOIN approvals a ON a.id=d.approval_id WHERE d.status IN ('sending','uncertain')"))
            for row in rows:
                channel = channel_for(row['destination'])
                if channel:
                    try:
                        result = channel.reconcile(store, row['id'])
                        print(f"Studio reconcile {project.id} {row['id']}: {result['status']}", file=sys.stderr)
                    except Exception as exc:
                        print(f"Studio reconcile {project.id} {row['id']}: {type(exc).__name__}", file=sys.stderr)

    def get_request(self):
        connection, address = super().get_request()
        with self._connections_guard:
            self._connections.add(connection)
        return connection, address

    def close_request(self, request):
        with self._connections_done:
            self._connections.discard(request)
            self._connections_done.notify_all()
        super().close_request(request)

    def handle_error(self, request, client_address):
        # Daemon request threads must not hold Python's buffered stderr lock while
        # the CLI interpreter exits. Never include request URLs or tokens here.
        try:
            os.write(2, b'Studio request failed.\n')
        except OSError:
            pass

    def server_close(self):
        if self.event_hub is not None:
            self.event_hub.close()
        with self._connections_guard:
            connections = list(self._connections)
        for connection in connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
        super().server_close()
        with self._connections_done:
            finished = self._connections_done.wait_for(lambda: not self._connections, timeout=0.3)
        def release_projects():
            # A slow in-flight write retains ownership until it ends (or process exit).
            with self._connections_done:
                self._connections_done.wait_for(lambda: not self._connections)
            for project in self.projects.values():
                project.close()
        if finished:
            release_projects()
        else:
            threading.Thread(target=release_projects, daemon=True).start()


class StudioHandler(ViewerHandler):
    allowed_methods = 'GET, POST'

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, *_):
        # Never log URL query strings or tokens, including error requests.
        pass

    def _error(self, status, code, message):
        self.close_connection = True
        try:
            self._json(status, {'error': message, 'code': code})
        except OSError:
            pass  # Client disconnected, including shutdown of a slow body reader.

    def send_error(self, code, message=None, explain=None):
        if code == 501:
            return self._error(405, 'method_not_allowed', 'Method not allowed.')
        if code == 404:
            return self._error(404, 'not_found', 'Not found.')
        self._error(code, 'invalid' if code < 500 else 'internal', message or 'Request failed.')

    def _authenticate(self, parts, query):
        supplied = self.headers.get('X-Engine-Token', '')
        if self.command == 'GET' and parts == ['api', 'events'] and not supplied:
            supplied = parse_qs(query).get('token', [''])[0]
        if not hmac.compare_digest(supplied.encode('utf-8'), self.server.token.encode('utf-8')):
            raise APIError(401, 'unauthorized', 'Missing or invalid engine token.')

    def _body(self):
        if self.headers.get_content_type() != 'application/json':
            raise APIError(415, 'unsupported_media_type', 'Content-Type must be application/json.')
        origin = self.headers.get('Origin')
        if origin is not None and origin not in (f'http://127.0.0.1:{self.server.server_port}',
                                                 f'http://localhost:{self.server.server_port}'):
            raise APIError(403, 'forbidden_origin', 'Origin not allowed.')
        lengths = self.headers.get_all('Content-Length', [])
        if not lengths:
            raise APIError(411, 'length_required', 'Content-Length is required.')
        if len(lengths) != 1 or not re.fullmatch(r'[0-9]+', lengths[0]):
            raise ValueError('Invalid Content-Length.')
        if len(lengths[0]) > 10 or int(lengths[0]) > BODY_LIMIT:
            raise APIError(413, 'too_large', 'Request body exceeds 256 KB.')
        if self.headers.get('Transfer-Encoding') is not None:
            raise ValueError('Transfer-Encoding is not supported.')
        data = self.rfile.read(int(lengths[0]))
        if len(data) != int(lengths[0]):
            raise ValueError('Incomplete request body.')
        body = json.loads(data.decode('utf-8'))
        if not isinstance(body, dict):
            raise ValueError('JSON body must be an object.')
        return body

    def _dispatch(self):
        try:
            if not self._host_allowed():
                raise APIError(403, 'forbidden_host', 'Host not allowed.')
            parts = self.route_parts
            is_api = parts[:1] == ['api']
            if self.command not in ('GET', 'POST'):
                raise APIError(405, 'method_not_allowed', 'Method not allowed.')
            if is_api:
                self._authenticate(parts, self.route_query)
            if self.command == 'POST':
                body = self._body()
                self._json(200, self._write(parts, body))
            elif not is_api:
                self._static(self.route_path)
            elif parts == ['api', 'events']:
                self.server.event_hub.stream(self)
            else:
                self._json(200, self._read(parts))
        except APIError as exc:
            self._error(exc.status, exc.code, exc.message)
        except FileNotFoundError:
            self._error(404, 'not_found', 'Not found.')
        except (ValueError, UnicodeError, TimeoutError):
            self._error(400, 'invalid', 'Invalid request parameters or body.')
        except Conflict as exc:
            self._error(409, 'conflict', str(exc))
        except sqlite3.Error:
            self._error(503, 'unavailable', 'Workflow state is unavailable.')
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            self._error(500, 'internal', 'Internal error.')

    do_GET = _dispatch
    do_POST = _dispatch
    do_HEAD = _dispatch
    do_OPTIONS = _dispatch

    def _project_route(self, parts):
        if len(parts) < 3 or parts[:2] != ['api', 'projects']:
            _not_found()
        project = self.server.projects.get(parts[2])
        if project is None:
            _not_found()
        return project, parts[3:]

    @contextmanager
    def _store(self, project, *, write=False, allow_migration=False):
        state = project.state()
        if state['state'] == 'unavailable':
            raise APIError(503, 'unavailable', state['error'] or 'Workflow state is unavailable.')
        if write and state['state'] == 'busy':
            raise APIError(409, 'busy', 'Project is owned by another studio.')
        if state['version'] == 1:
            if allow_migration:
                yield None
                return
            raise APIError(409, 'needs_migration', 'Migrate this project first (backs up before upgrading).')
        opener = Store.open_existing if write else Store.open_readonly
        try:
            store = opener(project.root)
        except (Conflict, sqlite3.Error, OSError) as exc:
            state = project.state()
            if state['version'] == 1 and state['state'] != 'unavailable':
                raise APIError(409, 'needs_migration', 'Migrate this project first.') from exc
            raise APIError(503, 'unavailable', 'Workflow state is unavailable.') from exc
        with store:
            if not write:
                store.db.execute('BEGIN')
            yield store

    def _read(self, parts):
        if parts == ['api', 'meta']:
            return {'version': self.server.version, 'me': self.server.me, 'mode': 'studio'}
        if parts == ['api', 'projects']:
            return {'projects': [p.state() for p in self.server.projects.values()]}
        if parts == ['api', 'attention']:
            items, running = [], 0
            for project in self.server.projects.values():
                state = project.state()
                if state['state'] in ('ready', 'busy') and state['version'] == 2:
                    with self._store(project) as store:
                        items.extend(attention(store, me=self.server.me, project=project.id))
                        running += running_runs(store)
            return {'items': sorted(items, key=sort_key), 'running': running}
        project, parts = self._project_route(parts)
        with self._store(project) as store:
            if parts == ['tasks']:
                return {'tasks': store.list_tasks()}
            if len(parts) not in (2, 4) or parts[0] != 'tasks':
                _not_found()
            if not store.db.execute('SELECT 1 FROM tasks WHERE id=?', (parts[1],)).fetchone():
                _not_found()
            if len(parts) == 2:
                result = snapshot_payload(store, parts[1])
                result['allowed'] = allowed(store, parts[1], me=self.server.me, busy=project.state()['state'] == 'busy')
                return result
            if parts[2] != 'artifacts':
                _not_found()
            artifact = _object(store, 'artifacts', parts[3], parts[1])
            return _artifact(store.root, artifact, content=True)

    def _write(self, parts, body):
        project, parts = self._project_route(parts)
        if parts == ['migrate']:
            with self._store(project, write=True, allow_migration=True):
                return migrate(project.root)
        with self._store(project, write=True) as store:
            me = self.server.me
            if parts == ['tasks']:
                values = _fields(body, ('request_key', 'objective', 'destination', 'owner'), ('max_runs', 'task_id'))
                key = values.pop('request_key')
                destination = values['destination']
                if channel_for(destination) is None or not Path(destination[len('folder:'):]).is_dir():
                    raise ValueError('Destination must be an existing absolute folder directory.')
                identity = values.pop('task_id', 'TASK-' + hashlib.sha256(key.encode('utf-8')).hexdigest()[:8].upper())
                if values['owner'] == 'me':
                    values['owner'] = me
                return store.create_task(identity, **values, actor=me, event_id='studio:' + key)
            if len(parts) < 3 or parts[0] != 'tasks':
                _not_found()
            tid, route = parts[1], parts[2:]
            if not store.db.execute('SELECT 1 FROM tasks WHERE id=?', (tid,)).fetchone():
                _not_found()
            if route == ['inputs']:
                return store.submit_input(tid, actor=me, **_fields(body, ('request_key', 'text')))
            if route == ['control']:
                return store.human_control(tid, actor=me, **_fields(body, ('status', 'reason')))
            if route == ['owner']:
                values = _fields(body, ('owner', 'reason'))
                return store.reassign_owner(tid, actor=me, new_owner=me if values['owner'] == 'me' else values['owner'], reason=values['reason'])
            if route == ['approve']:
                identity = _fields(body, ('artifact_id',))['artifact_id']
                _object(store, 'artifacts', identity, tid)
                return store.approve(tid, identity, actor=me)
            if len(route) == 3 and route[0] == 'questions' and route[2] == 'answer':
                _object(store, 'questions', route[1], tid)
                return store.answer_question(route[1], actor=me, **_fields(body, ('answer',)))
            if len(route) == 3 and route[0] == 'inputs':
                _object(store, 'inputs', route[1], tid)
                if route[2] == 'register':
                    return store.register_input(route[1], actor=me, **_fields(body, ('request_key',), ('text', 'replaces', 'locked')))
                if route[2] == 'dismiss':
                    return store.dismiss_input(route[1], actor=me, **_fields(body, ('reason',)))
            if route == ['deliveries'] or (len(route) == 3 and route[0] == 'deliveries'):
                with project_lock(store.root):
                    return self._delivery(store, tid, route, body)
            _not_found()

    def _delivery(self, store, tid, route, body):
        me = self.server.me
        if route == ['deliveries']:
            aid = _fields(body, ('approval_id',))['approval_id']
            approval = _object(store, 'approvals', aid, tid)
            channel = channel_for(approval['destination'])
            if channel is None:
                raise APIError(409, 'no_channel', 'No supported delivery channel.')
            old = store.db.execute('SELECT * FROM deliveries WHERE approval_id=?', (aid,)).fetchone()
            # Preserve the existing Store.prepare_delivery guard (requires approved).
            # Completed/uncertain retries already have authorization; never re-authorize
            # or resend them merely to obtain their row, including after task delivery.
            if old and old['status'] == 'confirmed':
                return dict(old)
            if old and old['status'] in ('sending', 'uncertain'):
                return channel.reconcile(store, old['id'])
            if old and old['status'] == 'superseded':
                raise Conflict('Delivery is superseded.')
            row = store.prepare_delivery(aid, authorized_by=me)
            return channel.deliver(store, row['id'])
        row = _object(store, 'deliveries', route[1], tid)
        facts = store.delivery_context(row['id'])
        channel = channel_for(facts['approval']['destination'])
        if channel is None:
            raise APIError(409, 'no_channel', 'No supported delivery channel.')
        if route[2] == 'retry':
            if (row['status'] != 'not_sent' or facts['approval']['status'] != 'valid'
                    or facts['approval']['revision'] != facts['task']['revision']):
                raise Conflict('Retry requires not_sent under the current valid approval.')
            return channel.deliver(store, row['id'])
        if route[2] == 'reconcile':
            return channel.reconcile(store, row['id'])
        if route[2] == 'not-sent':
            reason = _fields(body, ('reason',))['reason']
            _, primary, alt, _ = candidates(store, row['id'])
            observed = candidate_observations(primary, alt)
            if facts['artifact']['sha256'] in observed.values():
                raise Conflict('A matching candidate file exists; reconcile delivery first.')
            evidence = reason + f"; primary={observed['primary']}; alt={observed['alt']}"
            return store.confirm_not_sent(row['id'], actor=me, evidence=evidence)
        _not_found()


def studio(roots, *, me='human:local', host='127.0.0.1', port=8766, handshake=False):
    with StudioServer(roots, me=me, host=host, port=port) as server:
        stopped = threading.Event()
        old_handler = signal.signal(signal.SIGTERM, lambda *_: stopped.set())
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        thread.start()
        if handshake:
            def watch_stdin():
                try:
                    # Raw fd reads avoid a buffered-stdin lock during SIGTERM shutdown.
                    while os.read(sys.stdin.fileno(), 4096):
                        pass
                except OSError:
                    pass
                finally:
                    stopped.set()
            threading.Thread(target=watch_stdin, daemon=True).start()
            print(json.dumps({'port': server.server_port, 'token': server.token}), flush=True)
        else:
            print(f'Local studio: http://127.0.0.1:{server.server_port}/#token={server.token}', flush=True)
        try:
            stopped.wait()
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
            thread.join(timeout=0.2)
            signal.signal(signal.SIGTERM, old_handler)
    return 0
