"""Shared SSE change notifications; the polling thread owns its SQLite connections."""

import json
import sqlite3
import threading
import time

from .errors import Conflict
from .migrations import connect_existing

PING_SECONDS = 15


class EventHub:
    def __init__(self, projects):
        self.projects = projects
        self.condition = threading.Condition()
        self.stopped = threading.Event()
        self.initialized = threading.Event()
        self.revisions = {}
        self.thread = threading.Thread(target=self._poll, name='workflow-events', daemon=True)
        self.thread.start()
        if not self.initialized.wait(1):
            self.close()
            raise RuntimeError('Cannot initialize workflow event polling.')

    def _poll(self):
        connections, previous, identities = {}, {}, {}
        try:
            while not self.stopped.is_set():
                for project in list(self.projects.values()):
                    pid = project.id
                    path = project.root / 'state' / 'workflow.sqlite3'
                    try:
                        stat = path.stat()
                        identity = (stat.st_dev, stat.st_ino)
                    except OSError:
                        identity = None
                    if identity != identities.get(pid):
                        old = connections.pop(pid, None)
                        if old is not None:
                            old.close()
                    state = project.state()
                    if state['state'] == 'unavailable':
                        old = connections.pop(pid, None)
                        if old is not None:
                            old.close()
                    identities[pid] = identity
                    version = None
                    try:
                        if identity is not None and state['state'] != 'unavailable':
                            if pid not in connections:
                                connections[pid] = connect_existing(project.root, readonly=True)
                                connections[pid].execute('PRAGMA busy_timeout=100')
                                connections[pid].execute('PRAGMA query_only=ON')
                            # No BEGIN: data_version must observe other connections' commits.
                            version = connections[pid].execute('PRAGMA data_version').fetchone()[0]
                    except (Conflict, OSError, sqlite3.Error):
                        old = connections.pop(pid, None)
                        if old is not None:
                            old.close()
                    fingerprint = (identity, state['state'], state['version'], state['error'], version)
                    if pid in previous and previous[pid] != fingerprint:
                        with self.condition:
                            self.revisions[pid] = self.revisions.get(pid, 0) + 1
                            self.condition.notify_all()
                    previous[pid] = fingerprint
                self.initialized.set()
                self.stopped.wait(0.5)
        finally:
            for db in connections.values():
                db.close()
            self.initialized.set()

    def close(self):
        self.stopped.set()
        with self.condition:
            self.condition.notify_all()
        self.thread.join(timeout=0.6)

    def stream(self, handler):
        handler.close_connection = True
        with self.condition:
            seen = self.revisions.copy()
        handler.send_response(200)
        handler.send_header('Content-Type', 'text/event-stream')
        handler.send_header('Cache-Control', 'no-cache')
        handler.send_header('X-Content-Type-Options', 'nosniff')
        handler.end_headers()
        try:
            handler.wfile.write(b'retry: 2000\n\nevent: hello\ndata: {}\n\n')
            handler.wfile.flush()
            ping_at = time.monotonic() + PING_SECONDS
            while not self.stopped.is_set():
                with self.condition:
                    self.condition.wait_for(lambda: self.stopped.is_set() or seen != self.revisions,
                                            timeout=max(0, ping_at - time.monotonic()))
                    changed = [pid for pid, revision in self.revisions.items() if revision != seen.get(pid, 0)]
                    seen = self.revisions.copy()
                if self.stopped.is_set():
                    break
                for pid in changed:
                    data = json.dumps({'project': pid}).encode('utf-8')
                    handler.wfile.write(b'event: change\ndata: ' + data + b'\n\n')
                if time.monotonic() >= ping_at:
                    handler.wfile.write(b': ping\n\n')
                    ping_at = time.monotonic() + PING_SECONDS
                handler.wfile.flush()
        except (OSError, ValueError):
            pass
