"""Local read-only HTTP access to persisted workflow facts and packaged assets."""

import codecs
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import PackageNotFoundError, version
import json
import mimetypes
from pathlib import Path
import sqlite3
import tomllib
from urllib.parse import unquote

from .store import Conflict, Store
from .projects import projects_for
from .events import EventHub


WEB_ROOT = Path(__file__).resolve().with_name("web")
TEXT_LIMIT = 1024 * 1024


def _version() -> str:
    try:
        return version("three-layer-agent-workflow")
    except PackageNotFoundError:
        # PYTHONPATH=src works without installing the distribution.
        with (Path(__file__).resolve().parents[2] / "pyproject.toml").open("rb") as source:
            return tomllib.load(source)["project"]["version"]


def _within(path: Path, directory: Path) -> Path:
    try:
        resolved = path.resolve()
        if resolved.is_relative_to(directory) and resolved.is_file():
            return resolved
    except (OSError, RuntimeError, ValueError):
        pass
    raise FileNotFoundError("File not found")


def _artifact(root: Path, artifact: dict, *, content: bool = False) -> dict:
    path = _within(root / artifact["path"], root / "workspace")
    digest, size, preview = hashlib.sha256(), 0, bytearray()
    with path.open("rb") as source:
        while chunk := source.read(64 * 1024):
            digest.update(chunk)
            size += len(chunk)
            if content and len(preview) < TEXT_LIMIT:
                preview.extend(chunk[:TEXT_LIMIT - len(preview)])
    result = {**artifact, "intact": digest.hexdigest() == artifact["sha256"], "size": size}
    if content:
        # Do not split a UTF-8 character at the byte limit. Invalid bytes are replaced.
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        result["content"] = decoder.decode(preview, final=size <= TEXT_LIMIT)
        if size > TEXT_LIMIT:
            result["truncated"] = True
    return result


class ViewerServer(ThreadingHTTPServer):
    # A page can request several assets and API resources at once.
    request_queue_size = 64

    def __init__(self, root: str | Path, host: str = "127.0.0.1", port: int = 8765):
        if not 0 <= port <= 65535:
            raise ValueError("Port must be between 0 and 65535.")
        self.root = Path(root).resolve()
        # Validate before binding. The writer's Store constructor is never called.
        with Store.open_readonly(self.root):
            pass
        self.version = _version()
        self.allowed_hosts = {"127.0.0.1", "localhost", "::1", host.strip("[]").lower()}
        self.projects = projects_for([self.root])
        self.event_hub = None
        super().__init__((host, port), ViewerHandler)
        try:
            self.event_hub = EventHub(self.projects)
        except BaseException:
            self.server_close()
            raise

    def server_close(self):
        if self.event_hub is not None:
            self.event_hub.close()
        super().server_close()


class ViewerHandler(BaseHTTPRequestHandler):
    def parse_request(self):
        if not super().parse_request():
            return False
        # BaseHTTPRequestHandler folds leading // in self.path. Validate the original
        # request target before any method dispatch, including unsupported methods.
        target = self.requestline.split()[1]
        encoded, _, query = target.partition("?")
        try:
            path = unquote(encoded, errors="strict")
            if (not encoded.startswith("/") or encoded.startswith("//")
                    or "%2f" in encoded.lower() or "#" in target
                    or not path.startswith("/") or "//" in path or "\\" in path
                    or any(ord(c) < 32 or ord(c) == 127 for c in path)):
                raise ValueError("Invalid request target")
            parts = [] if path == "/" else path[1:].split("/")
            if any(part in ("", ".", "..") for part in parts):
                raise ValueError("Invalid path segment")
        except (ValueError, UnicodeError):
            self.send_error(404, "Not found")
            return False
        self.route_path, self.route_parts, self.route_query = path, parts, query
        return True

    def log_message(self, format, *args):
        if getattr(self, "path", "").split("?", 1)[0] != "/api/events":
            super().log_message(format, *args)

    def _reply(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if status == 405:
            self.send_header("Allow", getattr(self, "allowed_methods", "GET, HEAD"))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: dict):
        self._reply(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8")

    def send_error(self, code, message=None, explain=None):
        # BaseHTTPRequestHandler dispatches every unimplemented method here.
        if code == 501:
            code, message = 405, "Method not allowed"
        self.close_connection = True
        self._json(code, {"error": message or self.responses.get(code, ("Error",))[0]})

    def _host_allowed(self) -> bool:
        # A page on another site can rebind its own hostname to 127.0.0.1 and read this API.
        # Only accept requests addressed to the loopback names or the address the server bound.
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):
            name = host[1:host.find("]")] if "]" in host else host
        else:
            name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        return name in self.server.allowed_hosts

    def do_GET(self):
        if not self._host_allowed():
            self.send_error(403, "Host not allowed")
            return
        try:
            path, parts = self.route_path, self.route_parts
            if parts == ["api", "events"]:
                if self.command == "HEAD":
                    self._reply(200, b"", "text/event-stream")
                else:
                    self.server.event_hub.stream(self)
                return
            if parts == ["api", "projects"]:
                self._json(200, {"projects": [p.state() for p in self.server.projects.values()]})
                return
            if parts[:2] == ["api", "projects"]:
                if len(parts) < 4 or parts[2] not in self.server.projects or parts[3] != "tasks":
                    raise FileNotFoundError
                parts = ["api", *parts[3:]]
            with Store.open_readonly(self.server.root) as store:
                store.db.execute("BEGIN")
                if parts == ["api", "meta"]:
                    self._json(200, {"root": str(store.root), "version": self.server.version})
                elif parts == ["api", "tasks"]:
                    self._json(200, {"tasks": store.list_tasks()})
                elif parts[:1] == ["api"]:
                    self._api(store, parts)
                else:
                    self._static(path)
        except FileNotFoundError:
            self.send_error(404, "Not found")
        except (UnicodeError, ValueError):
            self.send_error(404, "Not found")
        except (Conflict, sqlite3.Error):
            self.send_error(503, "Workflow state is unavailable")
        except OSError:
            self.send_error(500, "Unable to read file")

    do_HEAD = do_GET

    def _api(self, store: Store, parts: list[str]):
        if len(parts) not in (3, 5) or parts[:2] != ["api", "tasks"]:
            raise FileNotFoundError
        if len(parts) == 5:
            if parts[3] != "artifacts":
                raise FileNotFoundError
            row = store.db.execute("SELECT * FROM artifacts WHERE task_id=? AND id=?",
                                   (parts[2], parts[4])).fetchone()
            if row is None:
                raise FileNotFoundError
            self._json(200, _artifact(store.root, dict(row), content=True))
            return
        try:
            snapshot = store.snapshot(parts[2])
        except Conflict as exc:
            raise FileNotFoundError from exc
        for index, artifact in enumerate(snapshot["artifacts"]):
            try:
                snapshot["artifacts"][index] = _artifact(store.root, artifact)
            except OSError:
                snapshot["artifacts"][index] = {**artifact, "intact": False, "size": None}
        self._json(200, snapshot)

    def _static(self, path: str):
        candidate = WEB_ROOT / ("index.html" if path == "/" else path.lstrip("/"))
        if path == "/" and not candidate.exists() and not candidate.is_symlink():
            self._reply(200, b"Local workflow viewer. Frontend files are not installed. "
                        b"Read task data at /api/tasks.\n", "text/plain; charset=utf-8")
            return
        source = _within(candidate, WEB_ROOT)
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "application/json"):
            content_type += "; charset=utf-8"
        self._reply(200, source.read_bytes(), content_type)


def serve(root: str | Path, host: str = "127.0.0.1", port: int = 8765) -> int:
    try:
        server = ViewerServer(root, host, port)
    except (OSError, sqlite3.Error) as exc:
        raise Conflict(f"Cannot start local viewer: {exc}") from exc
    with server:
        address, bound_port = server.server_address
        print(f"Local viewer: http://{address}:{bound_port}/ (Ctrl-C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
