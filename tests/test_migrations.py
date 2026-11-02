from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from agent_workflow import Conflict, Store
from agent_workflow.cli import main
from agent_workflow import migrations as m


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # macOS temp paths are symlinks (/var -> /private/var); the CLI prints resolved paths.
        self.root = Path(self.temp.name).resolve()
        self.path = self.root / 'state' / 'workflow.sqlite3'

    def v1(self):
        self.path.parent.mkdir()
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(m.V1_SCHEMA)
            db.execute("INSERT INTO tasks VALUES('T','owner','fictional','local:x','ready',0,4,'next','now')")
        return self.contents(self.path)

    def contents(self, path):
        with closing(sqlite3.connect(path)) as db:
            return (db.execute('PRAGMA user_version').fetchone()[0],
                    db.execute('SELECT * FROM sqlite_master ORDER BY name').fetchall(),
                    list(db.iterdump()))

    def test_migrate_backups_v1_and_preserves_data(self):
        before = self.v1()
        workspace = self.root / 'workspace'
        workspace.mkdir()
        (workspace / 'kept').write_text('unchanged')
        result = m.migrate(self.root)
        backup = Path(result['backup'])
        self.assertEqual(2, result['version'])
        self.assertTrue(backup.is_absolute())
        self.assertEqual(before, self.contents(backup))
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual('ok', db.execute('PRAGMA integrity_check').fetchone()[0])
        with Store.open_existing(self.root) as store:
            self.assertEqual('fictional', store.task('T')['objective'])
        self.assertEqual('unchanged', (workspace / 'kept').read_text())
        self.assertEqual({'version': 2, 'backup': None}, m.migrate(self.root))
        self.assertEqual(1, len(list(backup.parent.iterdir())))

    def test_new_store_v2_and_migration_noop(self):
        with Store(self.root) as store:
            self.assertEqual(2, store.db.execute('PRAGMA user_version').fetchone()[0])
        before = self.contents(self.path)
        self.assertEqual({'version': 2, 'backup': None}, m.migrate(self.root))
        self.assertEqual(before, self.contents(self.path))
        self.assertFalse((self.path.parent / 'backups').exists())

    def test_unknown_version_refused_without_change(self):
        self.v1()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('PRAGMA user_version=99')
        before = self.contents(self.path)
        for opener in (Store, Store.open_existing, Store.open_readonly, m.migrate):
            with self.subTest(opener=opener), self.assertRaises(Conflict):
                opener(self.root)
            self.assertEqual(before, self.contents(self.path))

    def test_v1_openers_give_command_and_do_not_mutate(self):
        before = self.v1()
        binary = self.path.read_bytes()
        for opener in (Store, Store.open_existing, Store.open_readonly):
            with self.subTest(opener=opener), self.assertRaisesRegex(Conflict, 'agent-workflow migrate --root'):
                opener(self.root)
            self.assertEqual(before, self.contents(self.path))
            self.assertEqual(binary, self.path.read_bytes())

    def test_missing_state_not_created(self):
        for opener in (Store.open_existing, Store.open_readonly, m.migrate):
            with self.assertRaises(Conflict):
                opener(self.root / 'missing')
            self.assertFalse((self.root / 'missing').exists())

    def test_transaction_rechecks_version(self):
        with Store(self.root) as store:
            with closing(sqlite3.connect(self.path, isolation_level=None)) as other:
                other.execute('PRAGMA user_version=99')
            with self.assertRaises(Conflict):
                store.create_task('T', owner='o', objective='x', destination='x', event_id='e')
            self.assertFalse(store.db.in_transaction)
            self.assertEqual([], store.list_tasks())

    def test_failures_rollback_schema_data_and_remove_backup(self):
        before = self.v1()
        for injection in (
            patch.object(m, '_validate_backup', side_effect=RuntimeError('injected')),
            patch.dict(m.STEPS, {1: (m.V2_STATEMENTS[0], 'INVALID SQL')}),
        ):
            with injection, self.assertRaises((RuntimeError, sqlite3.Error)):
                m.migrate(self.root)
            self.assertEqual(before, self.contents(self.path))
            self.assertEqual([], list((self.path.parent / 'backups').iterdir()))

    def test_backup_name_never_overwrites(self):
        self.v1()
        with patch.object(m, 'datetime') as clock:
            clock.now.return_value.strftime.return_value = '20260101T000000Z'
            reserved = m._reserve_backup(self.root)
            reserved.write_bytes(b'keep')
            result = m.migrate(self.root)
        self.assertEqual(b'keep', reserved.read_bytes())
        self.assertTrue(result['backup'].endswith('-2.sqlite3'))

    def test_writer_waits_through_backup_and_migration(self):
        self.v1()
        held, release, attempting, written = (threading.Event() for _ in range(4))
        validate = m._validate_backup
        def guarded(path, source):
            validate(path, source)
            self.assertTrue(source.in_transaction)
            held.set()
            self.assertTrue(release.wait(5))
        def writer():
            with closing(m.connect_existing(self.root)) as db:
                attempting.set()
                db.execute('BEGIN IMMEDIATE')
                version = db.execute('PRAGMA user_version').fetchone()[0]
                db.execute("UPDATE tasks SET objective='after' WHERE id='T'")
                db.execute('COMMIT')
                written.set()
                return version
        with patch.object(m, '_validate_backup', guarded), ThreadPoolExecutor(max_workers=2) as pool:
            migration = pool.submit(m.migrate, self.root)
            self.assertTrue(held.wait(5))
            concurrent = pool.submit(writer)
            try:
                self.assertTrue(attempting.wait(5))
                self.assertFalse(written.wait(0.15))
            finally:
                release.set()
            result = migration.result(timeout=5)
            self.assertEqual(2, concurrent.result(timeout=5))
        with closing(sqlite3.connect(result['backup'])) as db:
            self.assertEqual('fictional', db.execute('SELECT objective FROM tasks').fetchone()[0])
        with Store.open_existing(self.root) as store:
            self.assertEqual('after', store.task('T')['objective'])

    def test_two_migrations_only_one_backup(self):
        self.v1()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(m.migrate, [self.root, self.root]))
        self.assertEqual([2, 2], [r['version'] for r in results])
        self.assertEqual(1, sum(r['backup'] is not None for r in results))
        self.assertEqual(1, len(list((self.path.parent / 'backups').iterdir())))

    def test_cli_init_and_migrate(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(0, main(['init', '--root', str(self.root)]))
        self.assertIn(str(self.path), out.getvalue())
        with redirect_stderr(err):
            self.assertEqual(2, main(['init', '--root', str(self.root)]))
        self.assertIn('already exists', err.getvalue())
        with redirect_stdout(out := io.StringIO()):
            self.assertEqual(0, main(['migrate', '--root', str(self.root)]))
        self.assertEqual({'version': 2, 'backup': None}, json.loads(out.getvalue()))

    def test_empty_v0_existing_open_and_migrate_point_to_init_without_mutation(self):
        self.path.parent.mkdir()
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute('PRAGMA journal_mode=WAL')
        before = self.contents(self.path)
        for opener in (Store.open_existing, Store.open_readonly, m.migrate):
            with self.subTest(opener=opener), self.assertRaisesRegex(Conflict, 'agent-workflow init --root'):
                opener(self.root)
            self.assertEqual(before, self.contents(self.path))
        self.assertFalse((self.path.parent / 'backups').exists())
        with Store(self.root) as store:
            self.assertEqual(2, store.db.execute('PRAGMA user_version').fetchone()[0])
            self.assertEqual('wal', store.db.execute('PRAGMA journal_mode').fetchone()[0])
            self.assertEqual([], store.list_tasks())

    def test_init_recovers_zero_byte_database_and_still_refuses_initialized(self):
        self.path.parent.mkdir()
        self.path.touch()
        with redirect_stdout(out := io.StringIO()):
            self.assertEqual(0, main(['init', '--root', str(self.root)]))
        self.assertEqual(str(self.path), out.getvalue().strip())
        with Store.open_existing(self.root) as store:
            self.assertEqual([], store.list_tasks())
        with redirect_stderr(err := io.StringIO()):
            self.assertEqual(2, main(['init', '--root', str(self.root)]))
        self.assertIn('already exists', err.getvalue())

    def test_populated_v0_remains_unknown_and_is_never_initialized(self):
        self.path.parent.mkdir()
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute('CREATE TABLE unrelated(value TEXT)')
            db.execute("INSERT INTO unrelated VALUES('preserve')")
        before = self.contents(self.path)
        binary = self.path.read_bytes()
        for opener in (Store, Store.initialize, Store.open_existing, Store.open_readonly, m.migrate):
            with self.subTest(opener=opener), self.assertRaisesRegex(Conflict, 'Unsupported state version'):
                opener(self.root)
            self.assertEqual(before, self.contents(self.path))
            self.assertEqual(binary, self.path.read_bytes())
        with redirect_stderr(io.StringIO()):
            self.assertEqual(2, main(['init', '--root', str(self.root)]))
        self.assertEqual(before, self.contents(self.path))

    def test_concurrent_initializers_converge_on_one_complete_v2(self):
        for trial in range(10):
            root = self.root / str(trial)
            barrier = threading.Barrier(2)
            def initialize(_):
                barrier.wait(timeout=5)
                with Store(root) as store:
                    return (store.db.execute('PRAGMA user_version').fetchone()[0],
                            store.db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall())
            with self.subTest(trial=trial), ThreadPoolExecutor(max_workers=2) as pool:
                first, second = list(pool.map(initialize, range(2)))
                self.assertEqual(2, first[0])
                self.assertEqual([tuple(r) for r in first[1]], [tuple(r) for r in second[1]])
                self.assertEqual(11, len(first[1]))  # Ten tables plus sqlite_sequence.

    def test_initializer_rechecks_for_foreign_table_after_waiting_for_write_lock(self):
        self.path.parent.mkdir()
        lock = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(lock.close)
        lock.execute('BEGIN IMMEDIATE')
        lock.execute('CREATE TABLE foreign_data(value TEXT)')
        waiting = threading.Event()
        connect = m.connect_existing
        def observed_connect(root):
            db = connect(root)
            db.set_trace_callback(lambda sql: waiting.set() if sql == 'BEGIN IMMEDIATE' else None)
            return db
        with patch('agent_workflow.store.connect_existing', observed_connect), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(Store, self.root)
            try:
                self.assertTrue(waiting.wait(5))
            finally:
                lock.execute('COMMIT')
            with self.assertRaisesRegex(Conflict, 'Unsupported state version'):
                future.result(timeout=5)
        self.assertEqual(0, lock.execute('PRAGMA user_version').fetchone()[0])
        self.assertEqual([('foreign_data',)], lock.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())

    def test_explicit_init_rechecks_completed_initializer_and_refuses_overwrite(self):
        self.path.parent.mkdir()
        lock = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(lock.close)
        lock.execute('BEGIN IMMEDIATE')
        waiting = threading.Event()
        connect = m.connect_existing
        def observed_connect(root):
            db = connect(root)
            db.set_trace_callback(lambda sql: waiting.set() if sql == 'BEGIN IMMEDIATE' else None)
            return db
        with patch('agent_workflow.store.connect_existing', observed_connect), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(Store.initialize, self.root)
            try:
                self.assertTrue(waiting.wait(5))
                for sql in m.V1_SCHEMA.split(';'):
                    if sql.strip() and 'PRAGMA user_version' not in sql:
                        lock.execute(sql)
                for sql in m.V2_STATEMENTS:
                    lock.execute(sql)
                lock.execute('PRAGMA user_version=2')
            finally:
                lock.execute('COMMIT')
            with self.assertRaisesRegex(Conflict, 'already exists'):
                future.result(timeout=5)
        self.assertEqual(2, lock.execute('PRAGMA user_version').fetchone()[0])
