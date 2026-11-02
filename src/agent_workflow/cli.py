"""Deterministic role stand-ins illustrate the architecture without calling a model."""

import argparse
import json
from pathlib import Path
import sys

from .store import Conflict, Store
from .viewer import serve
from .migrations import migrate


MESSAGES = {
    "en": [
        "Manager: created a comparison task and assigned one owner.",
        "Task owner: recorded the requirements and requested a first version.",
        "Worker: saved the first version and a continuation note.",
        "Task owner: received new feedback; requested a revised version.",
        "Restart: reopened persisted state; the same task owner continues.",
        "Task owner: reviewed the revised file and approved its exact content.",
        "Local sender: simulated sending; delivery is not confirmed yet.",
        "Local receiver: checked the destination and content; delivery confirmed.",
    ],
    "zh-CN": [
        "总管：建立产品对比任务，交给固定负责人。",
        "任务负责人：保存有效要求，安排第一版。",
        "执行者：保存第一版成果和接续记录。",
        "任务负责人：收到追加意见，安排修订。",
        "重启：重新打开持久记录，由同一负责人继续。",
        "任务负责人：检查修订文件，批准这一份成果。",
        "本地发送器：模拟发送完成，尚未核对送达。",
        "本地接收器：核对目标位置和文件内容，确认送达。",
    ],
}


def demo(root: Path, language: str) -> int:
    owner, task_id = "owner:comparison", "TASK-DEMO"
    lines = MESSAGES[language]
    with Store(root) as store:
        existing = store.db.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
        if existing:
            print(json.dumps(store.snapshot(task_id)["task"], ensure_ascii=False, indent=2))
            print("Use a fresh --root to repeat the complete demo. / 换一个新的 --root 可重跑完整演示。")
            return 0 if existing[0] == "delivered" else 1
        store.create_task(task_id, objective="Compare three fictional products", owner=owner,
                          destination="local:demo-inbox", event_id="local:event-001")
        print(lines[0])
        store.add_requirement(task_id, actor=owner, text="Compare price and battery life.",
                              source="local:event-001", request_key="req:initial")
        first = store.queue_run(task_id, actor=owner, request_key="run:first")
        print(lines[1])
        claimed = store.claim_run(first["id"], worker="worker:local")
        store.complete_run(first["id"], token=claimed["token"], filename="comparison.md",
                           content="# Fictional products\n\n| Product | Price | Battery |\n|---|---:|---:|\n| Cedar | 100 | 8 h |\n| Birch | 120 | 10 h |\n| Maple | 90 | 6 h |\n",
                           handoff="First comparison saved. Owner should read the table before deciding the next step.")
        print(lines[2])
        store.add_requirement(task_id, actor=owner, text="Include weight and recommend the lightest product.",
                              source="local:event-002", request_key="req:feedback")
        store.queue_run(task_id, actor=owner, request_key="run:revision")
        print(lines[3])
    # An actual database connection is closed and reopened, rather than relying on chat memory.
    with Store(root) as store:
        print(lines[4])
        run = next(r for r in store.snapshot(task_id)["runs"] if r["status"] == "queued")
        claimed = store.claim_run(run["id"], worker="worker:local")
        content = "# Fictional products\n\n| Product | Price | Battery | Weight |\n|---|---:|---:|---:|\n| Cedar | 100 | 8 h | 1.2 kg |\n| Birch | 120 | 10 h | 1.5 kg |\n| Maple | 90 | 6 h | 1.0 kg |\n\nMaple is the lightest in this fictional dataset.\n"
        artifact = store.complete_run(run["id"], token=claimed["token"], filename="comparison.md",
                                      content=content, handoff="Added weight; Maple is the lightest. Both versions remain saved.")
        actual = (root / artifact["path"]).read_text(encoding="utf-8")
        if "Weight" not in actual or "Maple" not in actual:
            raise Conflict("The local role stand-in did not find the expected content.")
        approval = store.approve(task_id, artifact["id"], actor=owner)
        print(lines[5])
        delivery = store.prepare_delivery(approval["id"], authorized_by="human:local-demo")
        store.begin_send(delivery["id"])
        store.record_send_result(delivery["id"], outcome="uncertain", evidence_id="local:simulated-send")
        print(lines[6])
        inbox = root / "workspace" / task_id / "receiver"
        inbox.mkdir(parents=True, exist_ok=True)
        received = inbox / "comparison.md"
        received.write_bytes((root / artifact["path"]).read_bytes())
        import hashlib
        store.record_receipt(delivery["id"], sha256=hashlib.sha256(received.read_bytes()).hexdigest(),
                             destination="local:demo-inbox", evidence_id="local:receiver-file")
        print(lines[7])
        print(json.dumps({"task_id": task_id, "status": store.task(task_id)["status"],
                          "workspace": str(root / "workspace" / task_id)}, ensure_ascii=False, indent=2))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Three-layer workflow local reference / 三层协作本地参考")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("demo", help="Run fictional local work; no external calls")
    run.add_argument("--root", type=Path, default=Path("."))
    run.add_argument("--language", choices=MESSAGES, default="en")
    for name, help_text in (("init", "Initialize empty version 2 state"),
                            ("migrate", "Back up and explicitly upgrade existing state")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--root", type=Path, default=Path("."))
    show = commands.add_parser("show", help="Show durable task facts")
    show.add_argument("task_id")
    show.add_argument("--root", type=Path, default=Path("."))
    viewer = commands.add_parser("serve", help="Serve the read-only local viewer")
    viewer.add_argument("--root", type=Path, default=Path("."))
    viewer.add_argument("--host", default="127.0.0.1")
    viewer.add_argument("--port", type=int, default=8765)
    workbench = commands.add_parser("studio", help="Serve the authenticated local decision API")
    workbench.add_argument("--root", type=Path, action="append")
    workbench.add_argument("--me", default="human:local")
    workbench.add_argument("--host", default="127.0.0.1")
    workbench.add_argument("--port", type=int, default=8766)
    workbench.add_argument("--handshake", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "studio":
            from .studio import studio
            return studio(args.root or [Path.cwd()], me=args.me, host=args.host, port=args.port,
                          handshake=args.handshake)
        root = args.root.resolve()
        if args.command == "init":
            if (root / "state" / "workflow.sqlite3").exists():
                raise Conflict("State database already exists.")
            with Store(root):
                pass
            print(root / "state" / "workflow.sqlite3")
            return 0
        if args.command == "migrate":
            print(json.dumps(migrate(root)))
            return 0
        if args.command == "demo":
            return demo(root, args.language)
        if args.command == "serve":
            return serve(root, args.host, args.port)
        with Store(root) as store:
            print(json.dumps(store.snapshot(args.task_id), ensure_ascii=False, indent=2))
        return 0
    except (Conflict, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
