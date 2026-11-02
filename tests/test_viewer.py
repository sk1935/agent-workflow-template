from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import select
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from agent_workflow import Conflict, Store
from agent_workflow.cli import demo, main
from agent_workflow.viewer import TEXT_LIMIT, ViewerHandler, ViewerServer


class ViewerStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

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


class ViewerHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        with redirect_stdout(io.StringIO()):
            demo(self.root, "en")
        with Store.open_readonly(self.root) as store:
            self.snapshot = store.snapshot("TASK-DEMO")
            self.tokens = [row[0] for row in store.db.execute("SELECT token FROM runs")]
        self.artifact = self.snapshot["artifacts"][0]
        self.artifact_path = self.root / self.artifact["path"]
        self.artifact_url = "/api/tasks/TASK-DEMO/artifacts/" + self.artifact["id"]
        self.assets = self.root / "assets"
        self.assets.mkdir()
        self.addCleanup(patch.stopall)
        patch("agent_workflow.viewer.WEB_ROOT", self.assets).start()
        patch.object(ViewerHandler, "log_message").start()
        self.server = ViewerServer(self.root, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.01})
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.assertFalse(self.thread.is_alive())

    def request(self, path, method="GET"):
        try:
            response = urlopen(Request(self.url + path, method=method), timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            return response.status, response.headers, response.read()

    def json_response(self, path, status=200):
        actual, headers, body = self.request(path)
        self.assertEqual(status, actual)
        self.assertEqual("application/json; charset=utf-8", headers["Content-Type"])
        payload = json.loads(body)
        if status != 200:
            self.assertEqual({"error"}, set(payload))
            self.assertIsInstance(payload["error"], str)
        return payload

    def test_tasks_and_meta(self):
        tasks = self.json_response("/api/tasks")["tasks"]
        self.assertEqual([{**self.snapshot["task"], "runs_used": 2,
                           "last_event_at": self.snapshot["events"][-1]["created_at"]}], tasks)
        with (Path(__file__).resolve().parents[1] / "pyproject.toml").open("rb") as source:
            version = tomllib.load(source)["project"]["version"]
        self.assertEqual({"root": str(self.root.resolve()), "version": version},
                         self.json_response("/api/meta"))
        self.assertEqual("127.0.0.1", self.server.server_address[0])

    def test_snapshot_matches_store_and_omits_tokens(self):
        snapshot = self.json_response("/api/tasks/TASK-DEMO")
        for artifact in snapshot["artifacts"]:
            self.assertTrue(artifact.pop("intact"))
            self.assertEqual((self.root / artifact["path"]).stat().st_size, artifact.pop("size"))
        self.assertEqual(self.snapshot, snapshot)
        for run in snapshot["runs"]:
            self.assertNotIn("token", run)
        for token in self.tokens:
            self.assertNotIn(token, json.dumps(snapshot))

    def test_artifact_content_and_integrity(self):
        content = self.artifact_path.read_text(encoding="utf-8")
        self.assertEqual({**self.artifact, "intact": True,
                          "size": len(content.encode("utf-8")), "content": content},
                         self.json_response(self.artifact_url))

    def test_changed_and_missing_artifact(self):
        self.artifact_path.write_text("已修改", encoding="utf-8")
        changed = self.json_response(self.artifact_url)
        self.assertFalse(changed["intact"])
        self.assertEqual(9, changed["size"])
        self.assertEqual("已修改", changed["content"])
        snapshot = self.json_response("/api/tasks/TASK-DEMO")
        self.assertFalse(snapshot["artifacts"][0]["intact"])
        self.assertEqual(9, snapshot["artifacts"][0]["size"])
        self.artifact_path.unlink()
        missing = self.json_response("/api/tasks/TASK-DEMO")["artifacts"][0]
        self.assertFalse(missing["intact"])
        self.assertIsNone(missing["size"])
        self.json_response(self.artifact_url, 404)

    def test_artifact_truncation_hashes_full_file_and_preserves_utf8(self):
        for data in (b"a" * TEXT_LIMIT, b"a" * TEXT_LIMIT + b"b",
                     ("中" * (TEXT_LIMIT // 3 + 1)).encode("utf-8")):
            with self.subTest(size=len(data)):
                self.artifact_path.write_bytes(data)
                with Store(self.root) as store:
                    store.db.execute("UPDATE artifacts SET sha256=? WHERE id=?",
                                     (hashlib.sha256(data).hexdigest(), self.artifact["id"]))
                artifact = self.json_response(self.artifact_url)
                self.assertTrue(artifact["intact"])
                self.assertEqual(len(data), artifact["size"])
                self.assertEqual(len(data) > TEXT_LIMIT, artifact.get("truncated", False))
                self.assertEqual(data[:TEXT_LIMIT].decode("utf-8", errors="ignore"), artifact["content"])

    def test_non_utf8_artifact_is_readable_with_replacement(self):
        self.artifact_path.write_bytes(b"text\xff")
        self.assertEqual("text\ufffd", self.json_response(self.artifact_url)["content"])

    def test_unknown_routes_tasks_and_artifact_ownership(self):
        with Store(self.root) as store:
            store.create_task("TASK-OTHER", objective="Other", owner="owner:test",
                              destination="local:inbox", event_id="other")
        for path in ("/api", "/api/unknown", "/api/tasks/unknown", "/missing.txt",
                     "/api/tasks/TASK-DEMO/unknown/value", self.artifact_url + "/extra",
                     "/api/tasks/TASK-DEMO/artifacts/unknown",
                     "/api/tasks/TASK-OTHER/artifacts/" + self.artifact["id"]):
            with self.subTest(path=path):
                self.json_response(path, 404)

    def test_all_non_read_methods_are_rejected(self):
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT", "CUSTOM"):
            with self.subTest(method=method):
                status, headers, body = self.request("/api/tasks", method)
                self.assertEqual(405, status)
                self.assertEqual("GET, HEAD", headers["Allow"])
                self.assertEqual("application/json; charset=utf-8", headers["Content-Type"])
                self.assertEqual({"error": "Method not allowed"}, json.loads(body))

    def test_head_matches_get_headers_without_body(self):
        (self.assets / "sample.txt").write_text("静态内容", encoding="utf-8")
        for path in ("/api/tasks", "/api/tasks/TASK-DEMO", self.artifact_url,
                     "/api/meta", "/", "/sample.txt", "/missing"):
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                head_status, head_headers, head_body = self.request(path, "HEAD")
                self.assertEqual(status, head_status)
                self.assertEqual(headers["Content-Type"], head_headers["Content-Type"])
                self.assertEqual(str(len(body)), head_headers["Content-Length"])
                self.assertEqual(b"", head_body)

    def test_static_files_placeholder_and_query_strings(self):
        status, headers, body = self.request("/")
        self.assertEqual(200, status)
        self.assertEqual("text/plain; charset=utf-8", headers["Content-Type"])
        self.assertIn(b"/api/tasks", body)
        nested = self.assets / "nested"
        nested.mkdir()
        for name, content_type in (("sample.txt", "text/plain; charset=utf-8"),
                                   ("sample.json", "application/json; charset=utf-8"),
                                   ("sample.png", "image/png"),
                                   ("sample.unknown", "application/octet-stream")):
            with self.subTest(name=name):
                data = "静态样本".encode("utf-8")
                (nested / name).write_bytes(data)
                status, headers, body = self.request("/nested/" + name + "?v=1")
                self.assertEqual(200, status)
                self.assertEqual(content_type, headers["Content-Type"])
                self.assertEqual(data, body)
        self.json_response("/nested", 404)
        self.assertIn("tasks", self.json_response("/api/tasks?refresh=1"))

    def test_static_traversal_and_symlink_escape_are_rejected(self):
        outside = self.root / "outside.txt"
        outside.write_text("Outside assets", encoding="utf-8")
        (self.assets / "escape.txt").symlink_to(outside)
        for path in ("/../outside.txt", "/%2e%2e/outside.txt", "/%2e%2e%2foutside.txt",
                     "/nested/../../outside.txt", "/%5c..%5coutside.txt", "/%00", "/escape.txt"):
            with self.subTest(path=path):
                self.json_response(path, 404)

    def test_artifact_traversal_and_symlink_escape_are_rejected(self):
        outside = self.root / "outside.txt"
        outside.write_text("Outside workspace", encoding="utf-8")
        link = self.root / "workspace" / "escape.txt"
        link.symlink_to(outside)
        for path in ("outside.txt", str(outside), "workspace/../outside.txt", "workspace/escape.txt"):
            with self.subTest(path=path):
                with Store(self.root) as store:
                    store.db.execute("UPDATE artifacts SET path=? WHERE id=?", (path, self.artifact["id"]))
                self.json_response(self.artifact_url, 404)
                artifact = self.json_response("/api/tasks/TASK-DEMO")["artifacts"][0]
                self.assertFalse(artifact["intact"])
                self.assertIsNone(artifact["size"])

    def test_parallel_requests_leave_state_and_files_unchanged(self):
        database = self.root / "state" / "workflow.sqlite3"
        before = database.read_bytes()
        files = {path: path.read_bytes() for path in (self.root / "workspace").rglob("*") if path.is_file()}
        paths = ["/api/tasks", "/api/tasks/TASK-DEMO", self.artifact_url, "/api/meta"] * 4
        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(lambda path: self.request(path)[0], paths))
        self.assertEqual([200] * len(paths), statuses)
        self.assertEqual(before, database.read_bytes())
        for path, content in files.items():
            self.assertEqual(content, path.read_bytes())
        with Store.open_readonly(self.root) as store:
            self.assertEqual(self.snapshot, store.snapshot("TASK-DEMO"))

    def test_each_request_reads_new_state_and_uses_literal_unicode(self):
        self.assertEqual(1, len(self.json_response("/api/tasks")["tasks"]))
        with Store(self.root) as store:
            store.create_task("TASK-NEW", objective="新任务", owner="owner:test",
                              destination="local:inbox", event_id="new")
        status, _, body = self.request("/api/tasks")
        self.assertEqual(200, status)
        self.assertEqual(2, len(json.loads(body)["tasks"]))
        self.assertIn("新任务".encode("utf-8"), body)

    def test_database_removed_after_start_is_not_recreated(self):
        database = self.root / "state" / "workflow.sqlite3"
        database.rename(database.with_suffix(".saved"))
        self.json_response("/api/tasks", 503)
        self.assertFalse(database.exists())


class ViewerCLITests(unittest.TestCase):
    def test_cli_prints_address_serves_and_exits_cleanly_on_interrupt(self):
        with tempfile.TemporaryDirectory() as temp:
            with redirect_stdout(io.StringIO()):
                demo(Path(temp), "en")
            process = subprocess.Popen(
                [sys.executable, "-m", "agent_workflow", "serve", "--root", temp, "--port", "0"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                self.assertTrue(select.select([process.stdout], [], [], 5)[0], "No startup address")
                line = process.stdout.readline()
                self.assertIn("http://127.0.0.1:", line)
                address = line.split()[2]
                with urlopen(address + "api/tasks", timeout=5) as response:
                    self.assertEqual("delivered", json.load(response)["tasks"][0]["status"])
                process.send_signal(signal.SIGINT)
                _, stderr = process.communicate(timeout=5)
                self.assertEqual(0, process.returncode, stderr)
                self.assertNotIn("Traceback", stderr)
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.communicate(timeout=5)
                process.stdout.close()
                process.stderr.close()

    def test_serve_refuses_missing_database_without_creating_root(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "missing"
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(2, main(["serve", "--root", str(root), "--port", "0"]))
            self.assertIn("demo", stderr.getvalue())
            self.assertIn("workflow.sqlite3", stderr.getvalue())
            self.assertFalse(root.exists())


if __name__ == "__main__":
    unittest.main()


class ViewerHostAndAssetTests(unittest.TestCase):
    def test_foreign_host_header_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with redirect_stdout(io.StringIO()):
                demo(root, "en")
            with patch.object(ViewerHandler, "log_message"):
                server = ViewerServer(root, port=0)
                thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
                thread.start()
                try:
                    url = f"http://127.0.0.1:{server.server_port}/api/tasks"
                    with urlopen(url, timeout=5) as ok:
                        self.assertEqual(200, ok.status)
                    with self.assertRaises(HTTPError) as caught:
                        urlopen(Request(url, headers={"Host": "attacker.example"}), timeout=5)
                    self.assertEqual(403, caught.exception.code)
                    caught.exception.close()
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)

    def test_packaged_frontend_files_exist(self):
        from agent_workflow import viewer
        for name in ("index.html", "app.js", "style.css", "bloub.js", "i18n.js", "util.js", "bots.js",
                     "api.js", "stage.js", "detail.js", "actions.js"):
            self.assertTrue((viewer.WEB_ROOT / name).is_file(), name)

