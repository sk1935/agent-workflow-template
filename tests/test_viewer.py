from contextlib import redirect_stdout
import io
from pathlib import Path
import sqlite3
import tempfile
import unittest

from agent_workflow import Conflict, Store
from agent_workflow.cli import demo


class ViewerStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_list_tasks_counts_cancelled_runs_and_sorts_updates(self):
        with redirect_stdout(io.StringIO()):
            demo(self.root, "en")
        with Store(self.root) as store:
            store.create_task("TASK-NEW", objective="New work", owner="owner:test",
                              destination="local:inbox", event_id="new")
            store.queue_run("TASK-NEW", actor="owner:test", request_key="cancelled")
            store.set_control("TASK-NEW", actor="owner:test", status="paused", reason="Wait.")
            expected = store.task("TASK-NEW")
            event_time = store.history("TASK-NEW")[-1]["created_at"]
        with Store.open_readonly(self.root) as store:
            tasks = store.list_tasks()
            self.assertEqual(["TASK-NEW", "TASK-DEMO"], [task["id"] for task in tasks])
            self.assertEqual({**expected, "runs_used": 1, "last_event_at": event_time}, tasks[0])
            self.assertEqual(2, tasks[1]["runs_used"])

    def test_list_tasks_empty_and_without_events(self):
        with Store(self.root) as store:
            self.assertEqual([], store.list_tasks())
            # A direct fixture covers imported state with no event or run history.
            store.db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?)",
                             ("TASK-EMPTY", "owner:test", "Empty history", "local:inbox",
                              "ready", 0, 4, "Wait.", "2026-01-01T00:00:00+00:00"))
            task = store.list_tasks()[0]
            self.assertEqual(0, task["runs_used"])
            self.assertIsNone(task["last_event_at"])

    def test_readonly_store_rejects_writes(self):
        with Store(self.root):
            pass
        with Store.open_readonly(self.root) as store:
            with self.assertRaises(sqlite3.OperationalError):
                store.db.execute("CREATE TABLE forbidden (id TEXT)")

    def test_readonly_store_never_initializes_missing_or_unknown_state(self):
        missing = self.root / "missing"
        with self.assertRaisesRegex(Conflict, "demo"):
            Store.open_readonly(missing)
        self.assertFalse(missing.exists())
        for version in (0, 99):
            with self.subTest(version=version):
                (self.root / "state").mkdir(exist_ok=True)
                db = sqlite3.connect(self.root / "state" / "workflow.sqlite3")
                try:
                    db.execute(f"PRAGMA user_version={version}")
                    with self.assertRaisesRegex(Conflict, "Unsupported state version"):
                        Store.open_readonly(self.root)
                    self.assertEqual(version, db.execute("PRAGMA user_version").fetchone()[0])
                    self.assertEqual([], db.execute("SELECT name FROM sqlite_master").fetchall())
                finally:
                    db.close()


if __name__ == "__main__":
    unittest.main()
