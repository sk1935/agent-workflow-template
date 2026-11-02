"""Explicit, lock-protected storage upgrades. Never initialize missing state."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from .errors import Conflict

VERSION = 2
# Exact baseline v1 DDL, retained for old-state fixtures and migration tooling.
V1_SCHEMA = """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, objective TEXT NOT NULL,
                destination TEXT NOT NULL, status TEXT NOT NULL, revision INTEGER NOT NULL,
                max_runs INTEGER NOT NULL, next_action TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, event_key TEXT UNIQUE NOT NULL,
                task_id TEXT NOT NULL REFERENCES tasks(id), kind TEXT NOT NULL,
                actor TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS requirements (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
                text TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL,
                revision INTEGER NOT NULL, request_key TEXT UNIQUE NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
                revision INTEGER NOT NULL, status TEXT NOT NULL, resource TEXT NOT NULL,
                request_key TEXT UNIQUE NOT NULL, worker TEXT, token TEXT,
                lease_until REAL, handoff TEXT NOT NULL DEFAULT ''
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_live_run ON runs(task_id)
                WHERE status IN ('queued', 'running');
            CREATE TABLE IF NOT EXISTS resources (
                id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
                lease_until REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS artifacts (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
                run_id TEXT UNIQUE NOT NULL REFERENCES runs(id), path TEXT NOT NULL,
                sha256 TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS approvals (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
                artifact_id TEXT NOT NULL REFERENCES artifacts(id), revision INTEGER NOT NULL,
                destination TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS deliveries (
                id TEXT PRIMARY KEY, approval_id TEXT UNIQUE NOT NULL REFERENCES approvals(id),
                status TEXT NOT NULL, authorized_by TEXT NOT NULL, evidence_id TEXT,
                received_sha256 TEXT, received_destination TEXT
            );
            PRAGMA user_version=1;
        """

V2_STATEMENTS = (
    """CREATE TABLE questions (
        id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
        revision INTEGER NOT NULL, run_id TEXT REFERENCES runs(id),
        asked_by TEXT NOT NULL, question TEXT NOT NULL, options TEXT NOT NULL,
        state TEXT NOT NULL, request_key TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL,
        answer TEXT, answered_by TEXT, answer_event_id TEXT, answered_at TEXT
    )""",
    """CREATE TABLE inputs (
        id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
        text TEXT NOT NULL, source TEXT NOT NULL, submitted_by TEXT NOT NULL,
        status TEXT NOT NULL, request_key TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL,
        requirement_id TEXT REFERENCES requirements(id), resolved_by TEXT, note TEXT, resolved_at TEXT
    )""",
)
# Each entry advances exactly n -> n + 1.
STEPS = {1: V2_STATEMENTS}


def empty_v0(db):
    return (db.execute("PRAGMA user_version").fetchone()[0] == 0
            and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone() is None)


def check_version(version: int, root: Path, db=None):
    if version == 0 and db is not None and empty_v0(db):
        raise Conflict(f"Unsupported state version 0 (empty database); run agent-workflow init --root {root}.")
    if version == 1:
        raise Conflict(f"State version 1 requires agent-workflow migrate --root {root} (backs up first).")
    if version != VERSION:
        raise Conflict("Unsupported state version; migrate a backup explicitly.")


def connect_existing(root: str | Path, *, readonly=False):
    path = Path(root).resolve() / "state" / "workflow.sqlite3"
    if not path.is_file():
        raise Conflict(f"State database not found: {path}. Run agent-workflow demo --root {Path(root).resolve()} first.")
    return sqlite3.connect(path.as_uri() + ("?mode=ro" if readonly else "?mode=rw"),
                           uri=True, timeout=30, isolation_level=None)


def _counts(db):
    tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return {name: db.execute('SELECT COUNT(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0]
            for name in tables}


def _validate_backup(path, source):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as backup:
        if (backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or backup.execute("PRAGMA user_version").fetchone()[0] != 1
                or _counts(backup) != _counts(source)):
            raise Conflict("Migration backup validation failed.")


def _reserve_backup(root):
    directory = root / "state" / "backups"
    directory.mkdir(exist_ok=True)
    stem = "workflow-v1-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    number = 1
    while True:
        path = directory / (stem + (f"-{number}" if number > 1 else "") + ".sqlite3")
        try:
            with path.open("xb"):
                pass
            return path
        except FileExistsError:
            number += 1


def migrate(root: str | Path) -> dict:
    root = Path(root).resolve()
    backup = None
    with closing(connect_existing(root)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        try:
            version = lock.execute("PRAGMA user_version").fetchone()[0]
            if version == VERSION:
                lock.execute("COMMIT")
                return {"version": VERSION, "backup": None}
            if version not in STEPS:
                check_version(version, root, lock)
            # No writes before backup. Open its read-only source AFTER obtaining the lock.
            backup = _reserve_backup(root)
            with closing(connect_existing(root, readonly=True)) as source:
                with closing(sqlite3.connect(backup)) as target:
                    source.backup(target)
                    # The backup is a standalone file, not a second live WAL database.
                    target.execute("PRAGMA journal_mode=DELETE")
            _validate_backup(backup, lock)
            while version < VERSION:
                for statement in STEPS[version]:
                    lock.execute(statement)
                version += 1
                lock.execute(f"PRAGMA user_version={version}")
            lock.execute("COMMIT")
        except BaseException:
            if lock.in_transaction:
                lock.execute("ROLLBACK")
            if backup is not None:
                backup.unlink(missing_ok=True)
            raise
    return {"version": VERSION, "backup": str(backup)}
