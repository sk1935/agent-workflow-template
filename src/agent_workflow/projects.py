"""Project identity, live availability, and shared read-only response construction."""

from contextlib import closing
import hashlib
from pathlib import Path
import re
import sqlite3

from .errors import Conflict
from .migrations import connect_existing


def project_id(root):
    root = Path(root).resolve()
    slug = re.sub('[^a-z0-9]', '-', root.name.lower()).strip('-')[:32] or 'project'
    return slug + '-' + hashlib.sha1(str(root).encode('utf-8')).hexdigest()[:6]


class Project:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.id = project_id(self.root)
        self.busy = False

    def state(self):
        version, error = None, None
        try:
            with closing(connect_existing(self.root, readonly=True)) as db:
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
