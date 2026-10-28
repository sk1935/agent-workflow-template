from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
import sqlite3
from pathlib import Path
import tempfile
import unittest

from agent_workflow import Conflict, Store
from agent_workflow.cli import demo


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root)
        self.owner = "owner:alpha"
        self.store.create_task("TASK-A", objective="Compare fictional products", owner=self.owner,
                               destination="local:inbox", event_id="source:001")

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def requirement(self, **kwargs):
        return self.store.add_requirement("TASK-A", actor=self.owner, text="Include weight",
                                           source="source:002", request_key="requirement:001", **kwargs)

    def output(self, task="TASK-A", key="run:001"):
        run = self.store.queue_run(task, actor=self.owner, request_key=key)
        lease = self.store.claim_run(run["id"], worker="worker:local")
        return self.store.complete_run(run["id"], token=lease["token"], filename="comparison.md",
                                        content="Maple weighs 1.0 kg.", handoff="Read the saved comparison before review.")

    def approved_delivery(self):
        artifact = self.output()
        approval = self.store.approve("TASK-A", artifact["id"], actor=self.owner)
        delivery = self.store.prepare_delivery(approval["id"], authorized_by="human:demo")
        return artifact, approval, delivery

    def test_duplicate_intake_is_one_task(self):
        self.store.create_task("TASK-A", objective="Compare fictional products", owner=self.owner,
                               destination="local:inbox", event_id="source:001")
        self.assertEqual(1, len(self.store.history("TASK-A")))
        with self.assertRaises(Conflict):
            self.store.create_task("TASK-B", objective="Different", owner=self.owner,
                                   destination="local:inbox", event_id="source:001")

    def test_requirement_retry_does_not_add_revision(self):
        first, second = self.requirement(), self.requirement()
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(1, self.store.task("TASK-A")["revision"])

    def test_requirement_identity_cannot_change_lock_intent(self):
        self.requirement()
        with self.assertRaises(Conflict):
            self.requirement(locked=True)

    def test_existing_task_is_not_recreated_by_new_intake_identity(self):
        with self.assertRaises(Conflict):
            self.store.create_task("TASK-A", objective="Compare fictional products", owner=self.owner,
                                   destination="local:inbox", event_id="another-event")

    def test_other_role_cannot_change_requirements_or_approve(self):
        with self.assertRaises(Conflict):
            self.store.add_requirement("TASK-A", actor="manager", text="Change", source="s", request_key="x")
        artifact = self.output()
        with self.assertRaises(Conflict):
            self.store.approve("TASK-A", artifact["id"], actor="manager")

    def test_locked_requirement_needs_explicit_unlock(self):
        first = self.requirement(locked=True)
        with self.assertRaises(Conflict):
            self.store.add_requirement("TASK-A", actor=self.owner, text="Use another measure", source="s",
                                       request_key="req:replace", replaces=first["id"])
        self.store.unlock_requirement(first["id"], actor=self.owner)
        self.store.add_requirement("TASK-A", actor=self.owner, text="Use another measure", source="s",
                                   request_key="req:replace", replaces=first["id"])
        self.assertEqual("replaced", self.store.snapshot("TASK-A")["requirements"][0]["status"])

    def test_duplicate_execution_request_is_one_run(self):
        first = self.store.queue_run("TASK-A", actor=self.owner, request_key="same")
        second = self.store.queue_run("TASK-A", actor=self.owner, request_key="same")
        self.assertEqual(first["id"], second["id"])
        with self.assertRaises(Conflict):
            self.store.queue_run("TASK-A", actor=self.owner, request_key="different")

    def test_concurrent_claim_has_one_winner(self):
        run = self.store.queue_run("TASK-A", actor=self.owner, request_key="claim")
        def claim(number):
            with Store(self.root) as store:
                try:
                    store.claim_run(run["id"], worker=f"worker:{number}")
                    return True
                except Conflict:
                    return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(1, sum(pool.map(claim, [1, 2])))

    def test_new_input_preserves_running_snapshot_but_blocks_old_approval(self):
        run = self.store.queue_run("TASK-A", actor=self.owner, request_key="old")
        lease = self.store.claim_run(run["id"], worker="w")
        self.requirement()
        artifact = self.store.complete_run(run["id"], token=lease["token"], filename="first.txt",
                                            content="first version", handoff="New input needs owner review.")
        self.assertTrue((self.root / artifact["path"]).is_file())
        with self.assertRaises(Conflict):
            self.store.approve("TASK-A", artifact["id"], actor=self.owner)

    def test_queued_stale_work_is_cancelled(self):
        run = self.store.queue_run("TASK-A", actor=self.owner, request_key="queued")
        self.requirement()
        with self.assertRaises(Conflict):
            self.store.claim_run(run["id"], worker="w")

    def test_output_tampering_is_detected_before_send(self):
        artifact, _, delivery = self.approved_delivery()
        (self.root / artifact["path"]).write_text("different", encoding="utf-8")
        with self.assertRaises(Conflict):
            self.store.begin_send(delivery["id"])

    def test_new_requirements_supersede_queued_delivery(self):
        _, _, delivery = self.approved_delivery()
        self.requirement()
        with self.assertRaises(Conflict):
            self.store.begin_send(delivery["id"])
        self.assertEqual("superseded", self.store.snapshot("TASK-A")["deliveries"][0]["status"])

    def test_uncertain_send_cannot_be_sent_again(self):
        _, approval, delivery = self.approved_delivery()
        self.store.begin_send(delivery["id"])
        self.store.record_send_result(delivery["id"], outcome="uncertain", evidence_id="click:001")
        with self.assertRaises(Conflict):
            self.store.begin_send(delivery["id"])
        repeated = self.store.prepare_delivery(approval["id"], authorized_by="human:demo")
        self.assertEqual(delivery["id"], repeated["id"])
        self.assertEqual("approved", self.store.task("TASK-A")["status"])

    def test_crash_after_start_preserves_unresolved_send(self):
        _, _, delivery = self.approved_delivery()
        self.store.begin_send(delivery["id"])
        with Store(self.root) as restarted:
            with self.assertRaises(Conflict):
                restarted.begin_send(delivery["id"])
            self.assertEqual("sending", restarted.snapshot("TASK-A")["deliveries"][0]["status"])

    def test_matching_receipt_confirms_exact_content_and_destination(self):
        artifact, _, delivery = self.approved_delivery()
        self.store.begin_send(delivery["id"])
        with self.assertRaises(Conflict):
            self.store.record_receipt(delivery["id"], sha256=artifact["sha256"], destination="other", evidence_id="r")
        self.store.record_receipt(delivery["id"], sha256=artifact["sha256"], destination="local:inbox", evidence_id="r")
        self.assertEqual("delivered", self.store.task("TASK-A")["status"])

    def test_old_receipt_does_not_complete_new_requirements(self):
        artifact, _, delivery = self.approved_delivery()
        self.store.begin_send(delivery["id"])
        self.store.record_send_result(delivery["id"], outcome="uncertain", evidence_id="click")
        self.requirement()
        self.store.record_receipt(delivery["id"], sha256=artifact["sha256"], destination="local:inbox", evidence_id="receipt")
        self.assertEqual("ready", self.store.task("TASK-A")["status"])

    def test_definitely_not_sent_may_retry_same_identity(self):
        _, _, delivery = self.approved_delivery()
        self.store.begin_send(delivery["id"])
        self.store.record_send_result(delivery["id"], outcome="not_sent", evidence_id="no-send-confirmed")
        self.assertEqual(delivery["id"], self.store.begin_send(delivery["id"])["id"])

    def test_expiry_needs_stop_evidence_before_resource_release(self):
        first = self.store.queue_run("TASK-A", actor=self.owner, request_key="first", resource="desktop:primary")
        lease = self.store.claim_run(first["id"], worker="w1", now=100, lease_seconds=10)
        self.store.create_task("TASK-B", objective="Another task", owner=self.owner, destination="local:inbox", event_id="source:b")
        second = self.store.queue_run("TASK-B", actor=self.owner, request_key="second", resource="desktop:primary")
        with self.assertRaises(Conflict):
            self.store.claim_run(second["id"], worker="w2", now=111)
        with self.assertRaises(Conflict):
            self.store.recover_expired(first["id"], actor=self.owner, evidence="unknown", confirmed_stopped=False, now=111)
        self.store.recover_expired(first["id"], actor=self.owner, evidence="worker exit observed", confirmed_stopped=True, now=111)
        self.store.claim_run(second["id"], worker="w2", now=111)
        with self.assertRaises(Conflict):
            self.store.complete_run(first["id"], token=lease["token"], filename="stale.txt", content="stale", handoff="stale", now=112)

    def test_heartbeat_cannot_revive_expired_lease(self):
        run = self.store.queue_run("TASK-A", actor=self.owner, request_key="heartbeat")
        lease = self.store.claim_run(run["id"], worker="w", now=100, lease_seconds=10)
        with self.assertRaises(Conflict):
            self.store.heartbeat(run["id"], token=lease["token"], now=111)

    def test_pause_cancels_waiting_work_and_preserves_task(self):
        run = self.store.queue_run("TASK-A", actor=self.owner, request_key="pause")
        self.store.set_control("TASK-A", actor=self.owner, status="paused", reason="User requested a pause.")
        with self.assertRaises(Conflict):
            self.store.claim_run(run["id"], worker="w")
        self.store.set_control("TASK-A", actor=self.owner, status="ready", reason="User resumed.")
        self.assertEqual("ready", self.store.task("TASK-A")["status"])

    def test_live_worker_cannot_be_silently_cancelled(self):
        run = self.store.queue_run("TASK-A", actor=self.owner, request_key="live")
        self.store.claim_run(run["id"], worker="w")
        with self.assertRaises(Conflict):
            self.store.set_control("TASK-A", actor=self.owner, status="cancelled", reason="Stop")

    def test_verified_stop_allows_immediate_pause_and_fences_old_worker(self):
        run = self.store.queue_run("TASK-A", actor=self.owner, request_key="stop", resource="desktop:primary")
        lease = self.store.claim_run(run["id"], worker="w")
        self.store.confirm_run_stopped(run["id"], actor=self.owner, evidence="Execution adapter observed process exit.", confirmed_stopped=True)
        self.store.set_control("TASK-A", actor=self.owner, status="paused", reason="Human requested pause.")
        with self.assertRaises(Conflict):
            self.store.heartbeat(run["id"], token=lease["token"])
        self.assertEqual("paused", self.store.task("TASK-A")["status"])

    def test_run_budget_is_enforced(self):
        self.store.create_task("TASK-LIMIT", objective="Bounded work", owner=self.owner, destination="local:x", event_id="limit", max_runs=1)
        self.output(task="TASK-LIMIT", key="limit:first")
        with self.assertRaises(Conflict):
            self.store.queue_run("TASK-LIMIT", actor=self.owner, request_key="limit:second")

    def test_plain_filename_cannot_escape_task_directory(self):
        run = self.store.queue_run("TASK-A", actor=self.owner, request_key="path")
        lease = self.store.claim_run(run["id"], worker="w")
        with self.assertRaises(ValueError):
            self.store.complete_run(run["id"], token=lease["token"], filename="../escape.txt", content="x", handoff="done")

    def test_snapshot_omits_worker_token(self):
        run = self.store.queue_run("TASK-A", actor=self.owner, request_key="snapshot")
        self.store.claim_run(run["id"], worker="w")
        self.assertNotIn("token", self.store.snapshot("TASK-A")["runs"][0])

    def test_unknown_schema_version_is_not_reset(self):
        with tempfile.TemporaryDirectory() as root:
            with Store(root):
                pass
            db = sqlite3.connect(Path(root) / "state" / "workflow.sqlite3")
            db.execute("PRAGMA user_version=99")
            db.close()
            with self.assertRaises(Conflict):
                Store(root)

    def test_both_demo_languages_complete_and_preserve_versions(self):
        for language in ("en", "zh-CN"):
            with self.subTest(language=language), tempfile.TemporaryDirectory() as root, redirect_stdout(io.StringIO()):
                self.assertEqual(0, demo(Path(root), language))
                with Store(root) as store:
                    snapshot = store.snapshot("TASK-DEMO")
                    self.assertEqual("delivered", snapshot["task"]["status"])
                    self.assertEqual(2, len(snapshot["artifacts"]))
                    self.assertEqual(2, snapshot["task"]["revision"])
                    self.assertEqual("confirmed", snapshot["deliveries"][0]["status"])


if __name__ == "__main__":
    unittest.main()
