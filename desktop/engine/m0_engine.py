"""M0 probe engine: the packaged Python serves the viewer and reports attention items.

Runs with the bundled interpreter. It reuses the read-only viewer unchanged, adds a token-guarded
/api/attention endpoint for the shell, and prints one JSON line on stdout once it is listening.
"""

import contextlib
import json
import secrets
import sys
import threading
from pathlib import Path

# The shell runs the interpreter isolated (-I), so the engine adds its own directory explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_workflow.cli import demo  # noqa: E402
from agent_workflow.store import Store  # noqa: E402
from agent_workflow.viewer import ViewerHandler, ViewerServer  # noqa: E402

# Same set as the viewer's "Needs you" filter.
ATTENTION = {"approved", "waiting_input", "paused"}


class ProbeHandler(ViewerHandler):
    def do_GET(self):
        if self.path == "/api/attention":
            if not self._host_allowed() or self.headers.get("X-Engine-Token") != self.server.token:
                self.send_error(403, "Forbidden")
                return
            with Store.open_readonly(self.server.root) as store:
                tasks = store.list_tasks()
            items = [{"task_id": t["id"], "status": t["status"], "objective": t["objective"]}
                     for t in tasks if t["status"] in ATTENTION]
            running = sum(t["status"] == "running" for t in tasks)
            self._json(200, {"items": items, "running": running})
            return
        super().do_GET()

    def log_message(self, *_):
        pass


def main() -> int:
    root = Path(sys.argv[1]).resolve()
    if not (root / "state" / "workflow.sqlite3").is_file():
        # First launch: seed the fictional demo. Stdout carries only the handshake line.
        with contextlib.redirect_stdout(sys.stderr):
            demo(root, "zh-CN")
    server = ViewerServer(root, "127.0.0.1", 0)
    server.RequestHandlerClass = ProbeHandler
    server.token = secrets.token_hex(16)
    print(json.dumps({"port": server.server_address[1], "token": server.token}), flush=True)
    # The shell owns this process: when its stdin closes, the engine exits.
    threading.Thread(target=lambda: (sys.stdin.read(), server.shutdown()), daemon=True).start()
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
