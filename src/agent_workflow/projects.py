"""Project identity, live availability, and shared read-only response construction."""

from contextlib import closing
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import threading

from .errors import Conflict
from .migrations import connect_existing


def project_id(root):
    root = Path(root).resolve()
    slug = re.sub('[^a-z0-9]', '-', root.name.lower()).strip('-')[:32] or 'project'
    return slug + '-' + hashlib.sha1(str(root).encode('utf-8')).hexdigest()[:6]


def acquire_project_lock(root):
    """Platform seam for studio's lifetime lock (POSIX; replace for Windows)."""
    import fcntl
    descriptor = None
    try:
        descriptor = os.open(Path(root) / 'state' / 'studio.lock',
                             os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return descriptor
    except OSError:
        if descriptor is not None:
            os.close(descriptor)
        return None


class Project:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.id = project_id(self.root)
        self.busy = False
        self.exclusive = False
        self._lock = None
        self._guard = threading.RLock()
        self._closed = False

    def _refresh_lock(self):
        with self._guard:
            if not self.exclusive:
                return
            if self._closed:
                self.busy = True
                return
            if self._lock is not None:
                try:
                    path = (self.root / 'state' / 'studio.lock').stat()
                    held = os.fstat(self._lock)
                    if (path.st_dev, path.st_ino) == (held.st_dev, held.st_ino):
                        self.busy = False
                        return
                except OSError:
                    pass
                os.close(self._lock)
            self._lock = acquire_project_lock(self.root)
            self.busy = self._lock is None

    def close(self):
        with self._guard:
            self._closed = True
            if self._lock is not None:
                os.close(self._lock)
                self._lock = None

    def state(self):
        self._refresh_lock()
        version, error = None, None
        try:
            with closing(connect_existing(self.root, readonly=True)) as db:
                db.execute('PRAGMA busy_timeout=100')
                version = db.execute('PRAGMA user_version').fetchone()[0]
            if version not in (1, 2):
                raise Conflict('Unsupported state version.')
            state = 'busy' if self.busy else ('ready' if version == 2 else 'needs_migration')
        except (Conflict, OSError, sqlite3.Error) as exc:
            state, error = 'unavailable', str(exc)
        return {'id': self.id, 'name': self.root.name, 'root': str(self.root),
                'state': state, 'version': version, 'error': error}


def projects_for(roots):
    projects = {}
    for root in roots:
        project = Project(root)
        if project.id in projects and projects[project.id].root != project.root:
            raise ValueError('Different project roots have the same project ID.')
        projects[project.id] = project
    return projects


def snapshot_payload(store, task_id):
    from .viewer import _artifact
    snapshot = store.snapshot(task_id)
    for index, artifact in enumerate(snapshot['artifacts']):
        try:
            snapshot['artifacts'][index] = _artifact(store.root, artifact)
        except OSError:
            snapshot['artifacts'][index] = {**artifact, 'intact': False, 'size': None}
    return snapshot
