"""Small, transactional reference for task ownership, execution, and delivery.

SQLite holds control state; immutable output files hold work. No external API,
model, account, messaging application, or device is contacted by this module.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid


from .errors import Conflict
from .migrations import VERSION, V1_SCHEMA, V2_STATEMENTS, check_version, connect_existing, empty_v0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _id(prefix: str) -> str:
    return prefix + "-" + uuid.uuid4().hex[:16]


def _text(value, name: str, limit: int = 512) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name} must be a nonempty string of at most {limit} characters.")
    return value.strip()


def _human(actor):
    if not isinstance(actor, str) or not actor.startswith("human:"):
        raise Conflict("This action requires a human actor.")


class Store:
    def __init__(self, root: str | Path):
        self._open_or_initialize(root)

    def _open_or_initialize(self, root, *, initialize_only=False):
        self.root = Path(root).resolve()
        path = self.root / "state" / "workflow.sqlite3"
        new = not path.exists()
        if new:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(path, timeout=30, isolation_level=None)
        else:
            self.db = connect_existing(self.root)
        try:
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys=ON")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0 or initialize_only:
                self.db.execute("BEGIN IMMEDIATE")
                # Both the version and absence of tables must be checked under lock.
                version = self.db.execute("PRAGMA user_version").fetchone()[0]
                if empty_v0(self.db):
                    for statement in V1_SCHEMA.split(";"):
                        if statement.strip() and "PRAGMA user_version" not in statement:
                            self.db.execute(statement)
                    for statement in V2_STATEMENTS:
                        self.db.execute(statement)
                    self.db.execute(f"PRAGMA user_version={VERSION}")
                else:
                    check_version(version, self.root, self.db)
                    if initialize_only:
                        raise Conflict("State database already exists.")
                self.db.execute("COMMIT")
                self._enable_wal()
            else:
                check_version(version, self.root, self.db)
        except BaseException:
            self.db.close()
            raise

    def _enable_wal(self):
        # Changing journal mode cannot occur in a transaction and may race another
        # initializer's reader. SQLite does not always apply busy_timeout to this pragma.
        deadline = time.monotonic() + 30
        while True:
            try:
                self.db.execute("PRAGMA journal_mode=WAL")
                return
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)

    @classmethod
    def initialize(cls, root: str | Path) -> Store:
        """Initialize only absent or empty-v0 state; refuse an already initialized DB."""
        store = cls.__new__(cls)
        store._open_or_initialize(root, initialize_only=True)
        return store

    @classmethod
    def _open(cls, root, *, readonly):
        store = cls.__new__(cls)
        store.root = Path(root).resolve()
        store.db = connect_existing(store.root, readonly=readonly)
        try:
            store.db.row_factory = sqlite3.Row
            store.db.execute("PRAGMA query_only=ON" if readonly else "PRAGMA foreign_keys=ON")
            check_version(store.db.execute("PRAGMA user_version").fetchone()[0], store.root, store.db)
        except BaseException:
            store.db.close()
            raise
        return store

    @classmethod
    def open_existing(cls, root: str | Path) -> Store:
        """Open version 2 for writing without creating missing state."""
        return cls._open(root, readonly=False)

    @classmethod
    def open_readonly(cls, root: str | Path) -> Store:
        """Open existing version 2 without initializing or migrating state."""
        return cls._open(root, readonly=True)

    def close(self) -> None:
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @contextmanager
    def _transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            check_version(self.db.execute("PRAGMA user_version").fetchone()[0], self.root)
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _row(self, table: str, identity: str) -> dict:
        # table is supplied only by this module, never by an external request.
        row = self.db.execute(f"SELECT * FROM {table} WHERE id=?", (identity,)).fetchone()
        if row is None:
            raise Conflict(f"Unknown {table} identity: {identity}")
        return dict(row)

    def _owner(self, task_id: str, actor: str) -> dict:
        task = self._row("tasks", task_id)
        if task["owner"] != actor:
            raise Conflict("This decision belongs to the task owner.")
        return task

    def _event(self, task_id: str, kind: str, actor: str, payload: dict, key=None):
        key = key or _id("event")
        self.db.execute("INSERT INTO events(event_key,task_id,kind,actor,payload,created_at) "
                        "VALUES(?,?,?,?,?,?)", (key, task_id, kind, actor,
                                              json.dumps(payload, ensure_ascii=False), _now()))
        return key

    def _status(self, task_id: str, status: str, next_action: str):
        self.db.execute("UPDATE tasks SET status=?,next_action=?,updated_at=? WHERE id=?",
                        (status, next_action, _now(), task_id))

    def create_task(self, task_id: str, *, objective: str, owner: str, destination: str,
                    event_id: str, max_runs: int = 4, actor: str = "manager") -> dict:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", task_id):
            raise ValueError("Task IDs use 1–64 letters, digits, underscores, or hyphens.")
        if not all(str(x).strip() for x in (objective, owner, destination, event_id)) or max_runs < 1:
            raise ValueError("Objective, owner, destination, event ID, and a positive run limit are required.")
        with self._transaction():
            event = self.db.execute("SELECT task_id FROM events WHERE event_key=?",
                                    ("intake:" + event_id,)).fetchone()
            if event:
                existing = self._row("tasks", event[0])
                if any(existing[k] != v for k, v in {"id": task_id, "objective": objective,
                       "owner": owner, "destination": destination, "max_runs": max_runs}.items()):
                    raise Conflict("The intake event was already used with different content.")
                return existing
            if self.db.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone():
                raise Conflict("The task already exists; route new input to its current owner.")
            self.db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?)",
                            (task_id, owner, objective, destination, "ready", 0, max_runs,
                             "Owner prepares requirements and an execution request.", _now()))
            self._event(task_id, "task.created", actor, {"objective": objective, "owner": owner}, "intake:" + event_id)
        return self.task(task_id)

    def task(self, task_id: str) -> dict:
        return self._row("tasks", task_id)

    def delivery_context(self, delivery_id: str) -> dict:
        """Read the exact approval, output, and task bound to a delivery."""
        delivery = self._row("deliveries", delivery_id)
        approval = self._row("approvals", delivery["approval_id"])
        artifact = self._row("artifacts", approval["artifact_id"])
        return {"delivery": delivery, "approval": approval, "artifact": artifact,
                "task": self.task(approval["task_id"])}

    def list_tasks(self) -> list[dict]:
        """List tasks by last update, including cancelled runs in their usage."""
        return [dict(row) for row in self.db.execute("""
            SELECT t.*,
                   (SELECT COUNT(*) FROM runs r WHERE r.task_id=t.id) AS runs_used,
                   (SELECT e.created_at FROM events e WHERE e.task_id=t.id
                    ORDER BY e.seq DESC LIMIT 1) AS last_event_at
            FROM tasks t ORDER BY t.updated_at DESC
        """)]

    def history(self, task_id: str) -> list[dict]:
        rows = self.db.execute("SELECT * FROM events WHERE task_id=? ORDER BY seq", (task_id,))
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]

    def snapshot(self, task_id: str) -> dict:
        result = {"task": self.task(task_id), "events": self.history(task_id)}
        for table in ("requirements", "runs", "artifacts", "approvals"):
            result[table] = [{k: row[k] for k in row.keys() if k != "token"}
                             for row in self.db.execute(f"SELECT * FROM {table} WHERE task_id=? ORDER BY rowid", (task_id,))]
        result["deliveries"] = [dict(row) for row in self.db.execute(
            "SELECT d.* FROM deliveries d JOIN approvals a ON a.id=d.approval_id WHERE a.task_id=? ORDER BY d.rowid", (task_id,))]
        result["questions"] = [self._question(dict(row)) for row in self.db.execute(
            "SELECT * FROM questions WHERE task_id=? ORDER BY rowid", (task_id,))]
        result["inputs"] = [dict(row) for row in self.db.execute(
            "SELECT * FROM inputs WHERE task_id=? ORDER BY rowid", (task_id,))]
        return result

    @staticmethod
    def _question(row):
        return {**row, "options": json.loads(row["options"])}

    def ask_question(self, task_id, *, actor, question, options=(), request_key, run_id=None):
        with self._transaction():
            task = self._owner(task_id, actor)
            question = _text(question, "question", 20000)
            request_key = _text(request_key, "request_key")
            if not isinstance(options, (list, tuple)):
                raise ValueError("options must be a list of strings.")
            options = [_text(option, "option", 20000) for option in options]
            if len(set(options)) != len(options):
                raise ValueError("options must be distinct after trimming.")
            if run_id is not None:
                run_id = _text(run_id, "run_id")
                if self._row("runs", run_id)["task_id"] != task_id:
                    raise Conflict("The run belongs to another task.")
            old = self.db.execute("SELECT * FROM questions WHERE request_key=?", (request_key,)).fetchone()
            if old:
                row = self._question(dict(old))
                if any(row[k] != v for k, v in {"task_id": task_id, "question": question,
                                                "options": options, "run_id": run_id}.items()):
                    raise Conflict("The question key was reused with different content.")
                return row
            if task["status"] == "cancelled":
                raise Conflict("Cannot ask a question on a cancelled task.")
            identity = _id("question")
            self.db.execute("INSERT INTO questions(id,task_id,revision,run_id,asked_by,question,options,state,request_key,created_at) "
                            "VALUES(?,?,?,?,?,?,?,'open',?,?)", (identity, task_id, task["revision"], run_id,
                            actor, question, json.dumps(options, ensure_ascii=False), request_key, _now()))
            self._event(task_id, "question.asked", actor, {"question_id": identity})
            return self._question(self._row("questions", identity))

    def answer_question(self, question_id, *, actor, answer):
        _human(actor)
        with self._transaction():
            answer = _text(answer, "answer", 20000)
            row = self._row("questions", question_id)
            if row["state"] == "resolved" and (row["answer"], row["answered_by"]) == (answer, actor):
                return self._question(row)
            if row["state"] != "open":
                raise Conflict("The question is no longer open.")
            task = self.task(row["task_id"])
            event = self._event(row["task_id"], "question.answered", actor,
                                {"question_id": question_id, "answer": answer,
                                 "question_revision": row["revision"], "task_revision": task["revision"]})
            self.db.execute("UPDATE questions SET state='resolved',answer=?,answered_by=?,answer_event_id=?,answered_at=? WHERE id=?",
                            (answer, actor, event, _now(), question_id))
            return self._question(self._row("questions", question_id))

    def withdraw_question(self, question_id, *, actor, reason):
        with self._transaction():
            row = self._row("questions", question_id)
            self._owner(row["task_id"], actor)
            reason = _text(reason, "reason", 20000)
            if row["state"] == "superseded":
                return self._question(row)
            if row["state"] != "open":
                raise Conflict("A resolved question cannot be withdrawn.")
            self.db.execute("UPDATE questions SET state='superseded' WHERE id=?", (question_id,))
            self._event(row["task_id"], "question.withdrawn", actor, {"question_id": question_id, "reason": reason})
            return self._question(self._row("questions", question_id))

    def add_requirement(self, task_id: str, *, actor: str, text: str, source: str,
                        request_key: str, replaces: str | None = None, locked: bool = False) -> dict:
        if not all(str(x).strip() for x in (text, source, request_key)):
            raise ValueError("A requirement needs text, source, and a stable request key.")
        with self._transaction():
            return self._add_requirement(task_id, actor=actor, text=text, source=source,
                                         request_key=request_key, replaces=replaces, locked=locked)

    def _add_requirement(self, task_id, *, actor, text, source, request_key, replaces=None, locked=False):
        """Requirement mutation inside the caller's single write transaction."""
        task = self._owner(task_id, actor)
        if task["status"] == "cancelled":
            raise Conflict("A cancelled task requires a new task identity.")
        old = self.db.execute("SELECT * FROM requirements WHERE request_key=?", (request_key,)).fetchone()
        if old:
            recorded = self.db.execute("SELECT payload FROM events WHERE event_key=?",
                                       ("requirement:" + request_key,)).fetchone()
            expected = {"text": text, "source": source, "replaces": replaces, "locked": locked}
            original = json.loads(recorded[0]) if recorded else {}
            if old["task_id"] != task_id or any(original.get(k) != v for k, v in expected.items()):
                raise Conflict("A requirement key was reused with different content.")
            return dict(old)
        if replaces:
            previous = self._row("requirements", replaces)
            if previous["task_id"] != task_id or previous["status"] != "active":
                raise Conflict("Only an active requirement in this task can be replaced; unlock locked items first.")
            self.db.execute("UPDATE requirements SET status='replaced' WHERE id=?", (replaces,))
        revision = task["revision"] + 1
        req_id = _id("req")
        self.db.execute("INSERT INTO requirements VALUES(?,?,?,?,?,?,?)",
                        (req_id, task_id, text, source, "locked" if locked else "active", revision, request_key))
        self.db.execute("UPDATE tasks SET revision=?,updated_at=? WHERE id=?", (revision, _now(), task_id))
        self.db.execute("UPDATE approvals SET status='superseded' WHERE task_id=? AND status='valid'", (task_id,))
        self.db.execute("UPDATE deliveries SET status='superseded' WHERE status IN ('queued','not_sent') "
                        "AND approval_id IN (SELECT id FROM approvals WHERE task_id=?)", (task_id,))
        self.db.execute("UPDATE runs SET status='cancelled' WHERE task_id=? AND status='queued'", (task_id,))
        if task["status"] not in ("running", "paused", "waiting_input"):
            self._status(task_id, "ready", "Owner arranges work for the current requirements.")
        self._event(task_id, "requirement.added", actor,
                    {"id": req_id, "revision": revision, "text": text, "source": source,
                     "replaces": replaces, "locked": locked}, "requirement:" + request_key)
        return self._row("requirements", req_id)

    def submit_input(self, task_id, *, actor, text, request_key, source=None):
        _human(actor)
        with self._transaction():
            task = self.task(task_id)
            text = _text(text, "text", 20000)
            request_key = _text(request_key, "request_key")
            source = "studio:" + request_key if source is None else _text(source, "source")
            old = self.db.execute("SELECT * FROM inputs WHERE request_key=?", (request_key,)).fetchone()
            if old:
                if (old["task_id"], old["submitted_by"], old["text"]) != (task_id, actor, text):
                    raise Conflict("The input key was reused with different content or submitter.")
                return dict(old)
            if task["status"] == "cancelled":
                raise Conflict("Cannot submit input to a cancelled task.")
            identity = _id("input")
            self.db.execute("INSERT INTO inputs(id,task_id,text,source,submitted_by,status,request_key,created_at) "
                            "VALUES(?,?,?,?,?,'received',?,?)", (identity, task_id, text, source, actor, request_key, _now()))
            self._event(task_id, "input.received", actor, {"input_id": identity})
            if task["owner"] == actor:
                self._register_input(self._row("inputs", identity), actor=actor, request_key="input:" + identity,
                                     text=text, replaces=None, locked=False)
            return self._row("inputs", identity)

    def register_input(self, input_id, *, actor, request_key, text=None, replaces=None, locked=False):
        with self._transaction():
            row = self._row("inputs", input_id)
            self._owner(row["task_id"], actor)
            request_key = _text(request_key, "request_key")
            text = row["text"] if text is None else _text(text, "text", 20000)
            if replaces is not None:
                replaces = _text(replaces, "replaces")
            if not isinstance(locked, bool):
                raise ValueError("locked must be a boolean.")
            return self._register_input(row, actor=actor, request_key=request_key, text=text,
                                        replaces=replaces, locked=locked)

    def _register_input(self, row, *, actor, request_key, text, replaces, locked):
        if row["status"] == "registered":
            requirement = self._row("requirements", row["requirement_id"])
            if requirement["request_key"] == request_key:
                return requirement
            raise Conflict("The input was registered under another request key.")
        if row["status"] != "received":
            raise Conflict("The input is no longer awaiting registration.")
        requirement = self._add_requirement(row["task_id"], actor=actor, text=text,
                                            source="input:" + row["id"], request_key=request_key,
                                            replaces=replaces, locked=locked)
        self.db.execute("UPDATE inputs SET status='registered',requirement_id=?,resolved_by=?,resolved_at=? WHERE id=?",
                        (requirement["id"], actor, _now(), row["id"]))
        self._event(row["task_id"], "input.registered", actor,
                    {"input_id": row["id"], "requirement_id": requirement["id"]})
        return requirement

    def dismiss_input(self, input_id, *, actor, reason):
        with self._transaction():
            row = self._row("inputs", input_id)
            self._owner(row["task_id"], actor)
            reason = _text(reason, "reason", 20000)
            if row["status"] == "dismissed":
                return row
            if row["status"] != "received":
                raise Conflict("A registered input cannot be dismissed.")
            self.db.execute("UPDATE inputs SET status='dismissed',resolved_by=?,note=?,resolved_at=? WHERE id=?",
                            (actor, reason, _now(), input_id))
            self._event(row["task_id"], "input.dismissed", actor, {"input_id": input_id, "reason": reason})
            return self._row("inputs", input_id)

    def unlock_requirement(self, requirement_id: str, *, actor: str):
        with self._transaction():
            req = self._row("requirements", requirement_id)
            self._owner(req["task_id"], actor)
            if req["status"] != "locked":
                raise Conflict("The requirement is not locked.")
            self.db.execute("UPDATE requirements SET status='active' WHERE id=?", (requirement_id,))
            self._event(req["task_id"], "requirement.unlocked", actor, {"id": requirement_id})

    def queue_run(self, task_id: str, *, actor: str, request_key: str, resource: str = "") -> dict:
        if not request_key.strip():
            raise ValueError("A stable execution request key is required.")
        with self._transaction():
            task = self._owner(task_id, actor)
            old = self.db.execute("SELECT * FROM runs WHERE request_key=?", (request_key,)).fetchone()
            if old:
                if old["task_id"] != task_id or old["resource"] != resource:
                    raise Conflict("An execution key was reused for another request.")
                return dict(old)
            if task["status"] not in ("ready", "review"):
                raise Conflict("The task is not ready for another run.")
            live = self.db.execute("SELECT 1 FROM runs WHERE task_id=? AND status IN ('queued','running')", (task_id,)).fetchone()
            count = self.db.execute("SELECT COUNT(*) FROM runs WHERE task_id=?", (task_id,)).fetchone()[0]
            if live or count >= task["max_runs"]:
                raise Conflict("A run is already active or the authorized run limit has been reached.")
            run_id = _id("run")
            self.db.execute("INSERT INTO runs(id,task_id,revision,status,resource,request_key) VALUES(?,?,?,?,?,?)",
                            (run_id, task_id, task["revision"], "queued", resource, request_key))
            self._event(task_id, "run.queued", actor, {"id": run_id, "revision": task["revision"]})
        return self._row("runs", run_id)

    def claim_run(self, run_id: str, *, worker: str, lease_seconds: float = 300, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        if not worker.strip() or lease_seconds <= 0:
            raise ValueError("A worker identity and positive lease duration are required.")
        with self._transaction():
            run = self._row("runs", run_id)
            task = self.task(run["task_id"])
            if run["status"] != "queued" or task["status"] not in ("ready", "review") or run["revision"] != task["revision"]:
                raise Conflict("The run is not claimable for the current task state.")
            if run["resource"]:
                occupied = self.db.execute("SELECT 1 FROM resources WHERE id=?", (run["resource"],)).fetchone()
                if occupied:
                    raise Conflict("The resource is reserved; inspect the prior run before releasing it.")
                self.db.execute("INSERT INTO resources VALUES(?,?,?)", (run["resource"], run_id, now + lease_seconds))
            token = uuid.uuid4().hex
            self.db.execute("UPDATE runs SET status='running',worker=?,token=?,lease_until=? WHERE id=?",
                            (worker, token, now + lease_seconds, run_id))
            self._status(run["task_id"], "running", "Worker saves outputs and a continuation note.")
            self._event(run["task_id"], "run.claimed", worker, {"id": run_id})
        return self._row("runs", run_id)

    def heartbeat(self, run_id: str, *, token: str, now: float | None = None, lease_seconds: float = 300):
        now = time.time() if now is None else now
        if lease_seconds <= 0:
            raise ValueError("Lease duration must be positive.")
        with self._transaction():
            run = self._live_run(run_id, token, now)
            self.db.execute("UPDATE runs SET lease_until=? WHERE id=?", (now + lease_seconds, run_id))
            if run["resource"]:
                self.db.execute("UPDATE resources SET lease_until=? WHERE run_id=?", (now + lease_seconds, run_id))

    def _live_run(self, run_id: str, token: str, now: float) -> dict:
        run = self._row("runs", run_id)
        if run["status"] != "running" or not token or run["token"] != token or run["lease_until"] <= now:
            raise Conflict("The worker does not hold a live execution lease.")
        if self.task(run["task_id"])["status"] != "running":
            raise Conflict("The task is no longer authorized to execute.")
        return run

    def complete_run(self, run_id: str, *, token: str, filename: str, content: str,
                     handoff: str, now: float | None = None) -> dict:
        if not filename or filename in (".", "..") or "/" in filename or "\\" in filename:
            raise ValueError("Use a plain output filename.")
        if not handoff.strip():
            raise ValueError("A continuation note is required.")
        now = time.time() if now is None else now
        with self._transaction():
            run = self._live_run(run_id, token, now)
            folder = self.root / "workspace" / run["task_id"] / "outputs" / run_id
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / filename
            # Exclusive creation preserves earlier output even after a partial failure.
            with path.open("xb") as output:
                output.write(content.encode("utf-8"))
                output.flush()
                os.fsync(output.fileno())
            artifact_id = _id("artifact")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.db.execute("INSERT INTO artifacts VALUES(?,?,?,?,?)",
                            (artifact_id, run["task_id"], run_id, str(path.relative_to(self.root)), digest))
            self.db.execute("UPDATE runs SET status='completed',handoff=? WHERE id=?", (handoff, run_id))
            self.db.execute("DELETE FROM resources WHERE run_id=?", (run_id,))
            self._status(run["task_id"], "review", "Owner checks the actual output against current requirements.")
            self._event(run["task_id"], "run.completed", run["worker"], {"run_id": run_id, "artifact_id": artifact_id})
        return self._row("artifacts", artifact_id)

    def recover_expired(self, run_id: str, *, actor: str, evidence: str,
                        confirmed_stopped: bool, now: float | None = None):
        now = time.time() if now is None else now
        with self._transaction():
            run = self._row("runs", run_id)
            self._owner(run["task_id"], actor)
            if run["status"] != "running" or run["lease_until"] > now:
                raise Conflict("This run is not expired.")
            self._record_stopped(run, actor, evidence, confirmed_stopped, "run.recovered")

    def confirm_run_stopped(self, run_id: str, *, actor: str, evidence: str, confirmed_stopped: bool):
        """Record an externally verified stop; this method does not stop a process."""
        with self._transaction():
            run = self._row("runs", run_id)
            self._owner(run["task_id"], actor)
            if run["status"] != "running":
                raise Conflict("This run is not running.")
            self._record_stopped(run, actor, evidence, confirmed_stopped, "run.stopped")

    def _record_stopped(self, run: dict, actor: str, evidence: str, confirmed_stopped: bool, kind: str):
        if not confirmed_stopped or not evidence.strip():
            raise Conflict("Confirm the external worker stopped before releasing an exclusive resource.")
        self.db.execute("UPDATE runs SET status='interrupted' WHERE id=?", (run["id"],))
        self.db.execute("DELETE FROM resources WHERE run_id=?", (run["id"],))
        self._status(run["task_id"], "ready", "Owner reads saved work before deciding the next run.")
        self._event(run["task_id"], kind, actor, {"id": run["id"], "evidence": evidence})

    def set_control(self, task_id: str, *, actor: str, status: str, reason: str):
        if status not in ("paused", "waiting_input", "ready", "cancelled") or not reason.strip():
            raise ValueError("Choose paused, waiting_input, ready, or cancelled and provide a reason.")
        with self._transaction():
            task = self._owner(task_id, actor)
            live = self.db.execute("SELECT 1 FROM runs WHERE task_id=? AND status='running'", (task_id,)).fetchone()
            if live:
                raise Conflict("Stop and inspect the external worker before changing task control.")
            if task["status"] in ("cancelled", "delivered"):
                raise Conflict("A terminal task requires a new requirement or a new task identity.")
            self._invalidate_pending(task_id)
            self._status(task_id, status, reason)
            if status == "cancelled":
                self.db.execute("UPDATE questions SET state='superseded' WHERE task_id=? AND state='open'", (task_id,))
            self._event(task_id, "task.control", actor, {"status": status, "reason": reason})

    def _invalidate_pending(self, task_id):
        self.db.execute("UPDATE runs SET status='cancelled' WHERE task_id=? AND status='queued'", (task_id,))
        self.db.execute("UPDATE approvals SET status='superseded' WHERE task_id=? AND status='valid'", (task_id,))
        self.db.execute("UPDATE deliveries SET status='superseded' WHERE status IN ('queued','not_sent') "
                        "AND approval_id IN (SELECT id FROM approvals WHERE task_id=?)", (task_id,))

    def reassign_owner(self, task_id, *, actor, new_owner, reason):
        _human(actor)
        with self._transaction():
            task = self.task(task_id)
            new_owner = _text(new_owner, "new_owner")
            reason = _text(reason, "reason", 20000)
            if new_owner == task["owner"]:
                return task
            if task["status"] == "cancelled":
                raise Conflict("Cannot reassign a cancelled task.")
            self.db.execute("UPDATE tasks SET owner=?,next_action=?,updated_at=? WHERE id=?",
                            (new_owner, f"{new_owner} reviews current facts and decides the next step.", _now(), task_id))
            self._event(task_id, "task.owner_changed", actor,
                        {"from": task["owner"], "to": new_owner, "reason": reason})
            return self.task(task_id)

    def _resume_status(self, task):
        previous = next((e["payload"] for e in reversed(self.history(task["id"]))
                         if e["kind"] == "task.control" and e["payload"].get("status") == "paused"), {})
        status = previous.get("from", "ready")
        if status == "approved" and not self.db.execute(
                "SELECT 1 FROM approvals WHERE task_id=? AND revision=? AND status='valid'",
                (task["id"], task["revision"])).fetchone():
            status = "review"
        if status == "review" and not self.db.execute(
                "SELECT 1 FROM artifacts a JOIN runs r ON r.id=a.run_id "
                "WHERE a.task_id=? AND r.revision=? AND r.status='completed'",
                (task["id"], task["revision"])).fetchone():
            status = "ready"
        return status

    def human_control(self, task_id, *, actor, status, reason):
        _human(actor)
        with self._transaction():
            task = self.task(task_id)
            if status not in ("paused", "ready", "cancelled"):
                raise ValueError("Choose paused, ready, or cancelled.")
            reason = _text(reason, "reason", 20000)
            if status in ("paused", "cancelled") and self.db.execute(
                    "SELECT 1 FROM deliveries d JOIN approvals a ON a.id=d.approval_id "
                    "WHERE a.task_id=? AND d.status IN ('sending','uncertain')", (task_id,)).fetchone():
                raise Conflict("A send is unresolved; reconcile it or confirm it was not sent first.")
            if status == "ready" and task["status"] != "paused":
                # A non-owner may restore paused -> waiting_input. Only that actor's
                # immediately preceding resume permits this retry; later facts do not.
                history = self.history(task_id)
                latest = history[-1] if history else None
                if (latest and latest["kind"] == "task.control" and latest["actor"] == actor
                        and latest["payload"].get("from") == "paused"
                        and latest["payload"].get("status") == task["status"]):
                    return task
            if status == "ready" and task["status"] == "waiting_input":
                self._owner(task_id, actor)
            if task["status"] == status:
                return task
            payload = {"status": status, "reason": reason}
            if status in ("paused", "cancelled"):
                if task["status"] in ("cancelled", "delivered"):
                    raise Conflict("A terminal task cannot be paused or cancelled.")
                if self.db.execute("SELECT 1 FROM runs WHERE task_id=? AND status='running'", (task_id,)).fetchone():
                    raise Conflict("Stop and inspect the external worker before changing task control.")
                if status == "paused":
                    payload["from"] = task["status"]
                else:
                    self._invalidate_pending(task_id)
                    self.db.execute("UPDATE questions SET state='superseded' WHERE task_id=? AND state='open'", (task_id,))
                next_action = reason
            else:
                if task["status"] not in ("paused", "waiting_input"):
                    raise Conflict("Only paused or waiting-input tasks can resume.")
                status = self._resume_status(task) if task["status"] == "paused" else "ready"
                if status == "waiting_input" and actor == task["owner"]:
                    status = "ready"
                payload["from"] = task["status"]
                payload["status"] = status
                next_action = {
                    "ready": "Owner arranges work for the current requirements.",
                    "review": "Owner checks the actual output against current requirements.",
                    "approved": "Human authorizes delivery of this exact version.",
                }.get(status)
                if next_action is None:
                    next_action = next((e["payload"]["reason"] for e in reversed(self.history(task_id))
                                        if e["kind"] == "task.control" and e["payload"].get("status") == status), reason)
            self._status(task_id, status, next_action)
            self._event(task_id, "task.control", actor, payload)
            return self.task(task_id)

    def confirm_not_sent(self, delivery_id, *, actor, evidence):
        _human(actor)
        with self._transaction():
            delivery = self._row("deliveries", delivery_id)
            # Studio appends bounded candidate observations to a <= 20000-char reason.
            evidence = _text(evidence, "evidence", 20200)
            if delivery["status"] == "not_sent":
                return delivery
            if delivery["status"] not in ("sending", "uncertain"):
                raise Conflict("Only an unresolved send can be confirmed not sent.")
            approval = self._row("approvals", delivery["approval_id"])
            evidence_id = actor + ":" + evidence
            self.db.execute("UPDATE deliveries SET status='not_sent',evidence_id=? WHERE id=?", (evidence_id, delivery_id))
            self._event(approval["task_id"], "delivery.result", actor,
                        {"id": delivery_id, "outcome": "not_sent", "evidence_id": evidence_id, "confirmed_by": actor})
            return self._row("deliveries", delivery_id)

    def _check_artifact(self, artifact: dict):
        path = (self.root / artifact["path"]).resolve()
        if not path.is_relative_to(self.root / "workspace") or not path.is_file():
            raise Conflict("Output is missing or outside the workspace.")
        if hashlib.sha256(path.read_bytes()).hexdigest() != artifact["sha256"]:
            raise Conflict("Output content changed after it was recorded.")

    def approve(self, task_id: str, artifact_id: str, *, actor: str) -> dict:
        with self._transaction():
            task = self._owner(task_id, actor)
            artifact = self._row("artifacts", artifact_id)
            run = self._row("runs", artifact["run_id"])
            if artifact["task_id"] != task_id or run["revision"] != task["revision"] or task["status"] not in ("review", "approved"):
                raise Conflict("Approval requires current output from this task and requirements revision.")
            self._check_artifact(artifact)
            old = self.db.execute("SELECT * FROM approvals WHERE task_id=? AND artifact_id=? AND status='valid'",
                                  (task_id, artifact_id)).fetchone()
            if old:
                return dict(old)
            self.db.execute("UPDATE approvals SET status='superseded' WHERE task_id=? AND status='valid'", (task_id,))
            approval_id = _id("approval")
            self.db.execute("INSERT INTO approvals VALUES(?,?,?,?,?,?,?)",
                            (approval_id, task_id, artifact_id, task["revision"], task["destination"], "valid", _now()))
            self._status(task_id, "approved", "Human authorizes delivery of this exact version.")
            self._event(task_id, "output.approved", actor, {"id": approval_id, "artifact_id": artifact_id})
        return self._row("approvals", approval_id)

    def prepare_delivery(self, approval_id: str, *, authorized_by: str) -> dict:
        if not authorized_by.strip():
            raise ValueError("An explicit delivery authorization is required.")
        with self._transaction():
            approval = self._row("approvals", approval_id)
            task = self.task(approval["task_id"])
            if approval["status"] != "valid" or approval["revision"] != task["revision"] or task["status"] != "approved":
                raise Conflict("Delivery needs a current approval.")
            self._check_artifact(self._row("artifacts", approval["artifact_id"]))
            old = self.db.execute("SELECT * FROM deliveries WHERE approval_id=?", (approval_id,)).fetchone()
            if old:
                return dict(old)
            delivery_id = _id("delivery")
            self.db.execute("INSERT INTO deliveries(id,approval_id,status,authorized_by) VALUES(?,?,?,?)",
                            (delivery_id, approval_id, "queued", authorized_by))
            self._event(task["id"], "delivery.queued", authorized_by, {"id": delivery_id})
        return self._row("deliveries", delivery_id)

    def begin_send(self, delivery_id: str) -> dict:
        with self._transaction():
            delivery = self._row("deliveries", delivery_id)
            approval = self._row("approvals", delivery["approval_id"])
            task = self.task(approval["task_id"])
            if delivery["status"] not in ("queued", "not_sent") or approval["status"] != "valid" or task["status"] != "approved":
                raise Conflict("Do not send an outdated, in-flight, or unconfirmed delivery again.")
            self._check_artifact(self._row("artifacts", approval["artifact_id"]))
            # A crash after this commit is an unresolved send, never permission to retry.
            self.db.execute("UPDATE deliveries SET status='sending' WHERE id=?", (delivery_id,))
            self._event(task["id"], "delivery.started", "channel", {"id": delivery_id})
        return self._row("deliveries", delivery_id)

    def record_send_result(self, delivery_id: str, *, outcome: str, evidence_id: str):
        if outcome not in ("not_sent", "uncertain") or not evidence_id.strip():
            raise ValueError("Send outcomes are not_sent or uncertain, with evidence.")
        with self._transaction():
            delivery = self._row("deliveries", delivery_id)
            if delivery["status"] != "sending":
                raise Conflict("No send attempt is awaiting this result.")
            approval = self._row("approvals", delivery["approval_id"])
            self.db.execute("UPDATE deliveries SET status=?,evidence_id=? WHERE id=?", (outcome, evidence_id, delivery_id))
            self._event(approval["task_id"], "delivery.result", "channel", {"id": delivery_id, "outcome": outcome, "evidence_id": evidence_id})

    def record_receipt(self, delivery_id: str, *, sha256: str, destination: str, evidence_id: str) -> dict:
        if not evidence_id.strip():
            raise ValueError("Independent receiver evidence is required.")
        with self._transaction():
            delivery = self._row("deliveries", delivery_id)
            approval = self._row("approvals", delivery["approval_id"])
            artifact = self._row("artifacts", approval["artifact_id"])
            if (sha256, destination) != (artifact["sha256"], approval["destination"]):
                raise Conflict("The receipt does not match the approved content and destination.")
            if delivery["status"] == "confirmed":
                return delivery
            if delivery["status"] not in ("sending", "uncertain"):
                raise Conflict("There is no unresolved send to reconcile.")
            self.db.execute("UPDATE deliveries SET status='confirmed',evidence_id=?,received_sha256=?,received_destination=? WHERE id=?",
                            (evidence_id, sha256, destination, delivery_id))
            task = self.task(approval["task_id"])
            if approval["status"] == "valid" and approval["revision"] == task["revision"] and task["status"] == "approved":
                self._status(task["id"], "delivered", "Delivery is confirmed; new feedback returns to the same owner.")
            self._event(task["id"], "delivery.confirmed", "receiver", {"id": delivery_id, "evidence_id": evidence_id})
        return self._row("deliveries", delivery_id)
