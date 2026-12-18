"""Content lane flow tests. The model is a scripted double; the validator is the real one."""
import json
import threading
import unittest
from pathlib import Path
from unittest import mock

from content_helpers import (BANNER, BASELINE, BRIEF, BlockingModel, ScriptedModel, call, edit_steps, last_tool,
                             make_lane, timeout_error)

from app import content_agent
from app.content_agent import ContentLane
from app.project import ActionError

STATUSES = {"assigned", "testing", "verified", "accepted", "failed", "stopped"}
RUN_KEYS = {"id", "task_id", "status", "events", "error", "message", "declined", "waiting_since", "candidate",
            "validation", "metrics"}


def accepted_text(lane):
    return lane.accepted_path.read_text(encoding="utf-8")


class GoodEditTest(unittest.TestCase):
    def setUp(self):
        self.lane = make_lane(edit_steps())
        self.run_id = self.lane.start(BRIEF)
        self.run = self.lane.run

    def test_a_good_edit_is_verified_then_accepted(self):
        run = self.run
        self.assertEqual("verified", run["status"])
        self.assertEqual(self.run_id, run["id"])
        self.assertEqual(BRIEF["id"], run["task_id"])
        self.assertLessEqual(RUN_KEYS, set(run))
        self.assertEqual({"hash", "text", "diff"}, set(run["candidate"]))
        self.assertIn(BANNER, run["candidate"]["text"])
        self.assertIn("+", run["candidate"]["diff"])
        self.assertIn("shop/delivery.json", run["candidate"]["diff"])
        self.assertTrue(run["validation"]["passed"])
        self.assertEqual(run["candidate"]["hash"], run["validation"]["hash"])
        self.assertEqual(BASELINE, accepted_text(self.lane))  # nothing is applied before acceptance
        self.assertEqual(1, self.lane.content_revision)

        revision = self.lane.accept(self.run_id, run["candidate"]["hash"], "Priya")
        self.assertEqual(2, revision)
        self.assertEqual(2, self.lane.content_revision)
        self.assertEqual("accepted", run["status"])
        self.assertEqual(run["candidate"]["text"], accepted_text(self.lane))
        self.assertEqual(BANNER, json.loads(accepted_text(self.lane))["entries"]["free_delivery_banner"])

    def test_the_whole_brief_reaches_the_model_unchanged(self):
        messages = self.lane.llm.seen_messages[-1]
        self.assertEqual(BRIEF, last_tool(messages, "task"))
        self.assertEqual(BRIEF, self.lane.trace(self.run)["model_input"]["task"])
        self.assertEqual(json.loads(BASELINE), json.loads(last_tool(messages, "content")["text"]))

    def test_events_have_the_agreed_shape(self):
        events = self.run["events"]
        self.assertEqual(list(range(1, len(events) + 1)), [e["n"] for e in events])
        for event in events:
            self.assertEqual({"n", "at", "actor", "name", "args", "result", "ok"}, set(event))
        names = [e["name"] for e in events if e["actor"] == "agent"]
        self.assertEqual(["read_content", "write_content", "validate_content", "submit_for_review"], names)
        json.dumps(self.run)  # the run is plain data

    def test_tools_are_offered_only_when_usable(self):
        seen = self.lane.llm.seen_tools
        self.assertEqual(["read_content"], seen[0])
        self.assertNotIn("validate_content", seen[1])
        self.assertNotIn("submit_for_review", seen[2])
        self.assertIn("submit_for_review", seen[3])

    def test_trace_reports_the_run(self):
        trace = self.lane.trace(self.run)
        for key in ("model", "live", "model_calls", "tool_calls", "model_seconds", "active_seconds",
                    "waiting_pm_seconds", "tokens_in", "tokens_out", "cost_status", "cost_ticks", "cost_usd",
                    "cost_calls", "uncertain_requests", "billing_reconciled", "model_input", "declined",
                    "estimate_usd", "no_change", "files_changed", "rationale", "verification", "verified_hash"):
            self.assertIn(key, trace)
        self.assertEqual(["shop/delivery.json"], trace["files_changed"])
        self.assertEqual("passed", trace["verification"])
        self.assertEqual(self.run["candidate"]["hash"], trace["verified_hash"])
        self.assertEqual((4, 4), (trace["model_calls"], trace["tool_calls"]))
        self.assertFalse(trace["live"])
        self.assertIsNone(trace["tokens_in"])  # the double reports no usage; nothing is invented
        self.assertEqual("unavailable", trace["cost_status"])
        self.lane.accept(self.run_id, self.run["candidate"]["hash"], "Priya")
        self.assertEqual(["shop/delivery.json"], self.lane.trace(self.run)["files_changed"])

    def test_stale_hash_changes_nothing(self):
        with self.assertRaises(ActionError) as caught:
            self.lane.accept(self.run_id, "0" * 64, "Priya")
        self.assertEqual(409, caught.exception.status)
        self.assertEqual((1, BASELINE, "verified"), (self.lane.content_revision, accepted_text(self.lane), self.run["status"]))

    def test_staged_file_changed_after_verification_is_not_accepted(self):
        good = self.run["candidate"]["hash"]
        tampered = self.run["candidate"]["text"].replace("spend", "spend at least €60 or")
        self.lane.staged_path.write_text(tampered, encoding="utf-8", newline="\n")
        for claimed in (good, content_agent.content_hash(tampered)):
            with self.assertRaises(ActionError) as caught:
                self.lane.accept(self.run_id, claimed, "Priya")
            self.assertEqual(409, caught.exception.status)
        self.assertEqual((1, BASELINE), (self.lane.content_revision, accepted_text(self.lane)))

    def test_accepted_copy_changed_under_the_run_is_stale(self):
        self.lane.accepted_path.write_text(BASELINE.replace("Delivery", "Shipping"), encoding="utf-8", newline="\n")
        with self.assertRaises(ActionError):
            self.lane.accept(self.run_id, self.run["candidate"]["hash"], "Priya")
        self.assertEqual(1, self.lane.content_revision)

    def test_accept_reruns_the_validator_and_a_failure_blocks_it(self):
        failing = {"passed": False, "failures": ["free_delivery_banner: contains a digit"], "hash": self.run["candidate"]["hash"]}
        with mock.patch.object(content_agent, "validate", return_value=failing) as validator:
            with self.assertRaises(ActionError):
                self.lane.accept(self.run_id, self.run["candidate"]["hash"], "Priya")
            self.assertEqual(1, validator.call_count)
        self.assertEqual(("failed", 1, BASELINE), (self.run["status"], self.lane.content_revision, accepted_text(self.lane)))

    def test_validator_crash_at_accept_is_not_a_pass(self):
        with mock.patch.object(content_agent, "validate", side_effect=RuntimeError("boom")):
            with self.assertRaises(ActionError):
                self.lane.accept(self.run_id, self.run["candidate"]["hash"], "Priya")
        self.assertEqual(("failed", 1, BASELINE), (self.run["status"], self.lane.content_revision, accepted_text(self.lane)))

    def test_repeat_accept_changes_nothing(self):
        candidate = self.run["candidate"]
        self.lane.accept(self.run_id, candidate["hash"], "Priya")
        before = (self.lane.content_revision, accepted_text(self.lane), len(self.run["events"]))
        with self.assertRaises(ActionError) as caught:
            self.lane.accept(self.run_id, candidate["hash"], "Priya")
        self.assertEqual(409, caught.exception.status)
        self.assertEqual(before, (self.lane.content_revision, accepted_text(self.lane), len(self.run["events"])))
        self.assertEqual((2, "accepted"), (self.lane.content_revision, self.run["status"]))

    def test_accept_for_another_run_is_stale(self):
        with self.assertRaises(ActionError) as caught:
            self.lane.accept("run_other", self.run["candidate"]["hash"], "Priya")
        self.assertEqual(409, caught.exception.status)
        self.assertEqual(1, self.lane.content_revision)

    def test_a_verified_run_is_protected_from_a_new_brief(self):
        with self.assertRaises(ActionError) as caught:
            self.lane.start({**BRIEF, "id": "task_copy_2"})
        self.assertEqual(409, caught.exception.status)
        self.assertIs(self.run, self.lane.run)
        self.assertEqual("verified", self.run["status"])

    def test_cancel_stops_the_run_and_blocks_acceptance(self):
        self.lane.cancel(self.run_id, "Priya")
        self.assertEqual("stopped", self.run["status"])
        self.assertIn("Priya", self.run["message"])
        with self.assertRaises(ActionError):
            self.lane.accept(self.run_id, self.run["candidate"]["hash"], "Priya")
        with self.assertRaises(ActionError):
            self.lane.cancel(self.run_id, "Priya")
        self.assertEqual((1, BASELINE), (self.lane.content_revision, accepted_text(self.lane)))

    def test_next_run_builds_on_the_accepted_revision(self):
        self.lane.accept(self.run_id, self.run["candidate"]["hash"], "Priya")
        self.lane.llm.steps = edit_steps({"free_delivery_reached": "Lovely, your delivery is free."})
        second = self.lane.start({**BRIEF, "id": "task_copy_2"})
        self.assertNotEqual(self.run_id, second)
        self.assertEqual(3, self.lane.accept(second, self.lane.run["candidate"]["hash"], "Priya"))
        entries = json.loads(accepted_text(self.lane))["entries"]
        self.assertEqual(BANNER, entries["free_delivery_banner"])
        self.assertEqual("Lovely, your delivery is free.", entries["free_delivery_reached"])

    def test_reset_returns_to_the_shop_baseline(self):
        self.lane.accept(self.run_id, self.run["candidate"]["hash"], "Priya")
        self.lane.reset()
        self.assertIsNone(self.lane.run)
        self.assertEqual((1, BASELINE), (self.lane.content_revision, accepted_text(self.lane)))
        self.assertFalse(self.lane.staged_path.exists())


class RefusalTest(unittest.TestCase):
    def assertNeverVerified(self, lane):
        run = lane.run
        self.assertNotIn(run["status"], ("verified", "accepted"))
        self.assertIn(run["status"], STATUSES)
        if run["candidate"]:
            with self.assertRaises(ActionError):
                lane.accept(run["id"], run["candidate"]["hash"], "Priya")
        self.assertEqual((1, BASELINE), (lane.content_revision, accepted_text(lane)))

    def test_validator_failure_cannot_be_submitted(self):
        steps = edit_steps({"free_delivery_banner": "Free delivery from €60, or {threshold}."})
        lane = make_lane(steps)
        lane.start(BRIEF)
        run = lane.run
        self.assertFalse(run["validation"]["passed"])
        self.assertTrue(any("digit" in f for f in run["validation"]["failures"]))
        submit = [e for e in run["events"] if e["name"] == "submit_for_review"]
        self.assertEqual([False], [e["ok"] for e in submit])
        self.assertEqual("failed", lane.trace(run)["verification"])
        self.assertNeverVerified(lane)

    def test_each_kind_of_bad_edit_is_caught_in_the_lane(self):
        bad = {
            "digit": {"free_delivery_banner": "Free delivery over 60 or {threshold}."},
            "currency": {"free_delivery_banner": "Free delivery from £{threshold}."},
            "unknown placeholder": {"free_delivery_banner": "Free delivery from {threshold} with {code}."},
            "dropped placeholder": {"free_delivery_banner": "Free delivery on large orders."},
            "markup": {"free_delivery_banner": "<b>Free</b> delivery from {threshold}."},
            "empty": {"free_delivery_reached": " "},
            "longer than 200": {"free_delivery_reached": "Free delivery. " * 20},
            "unexpected entry": {"promo_banner": "Everything is free."},
            "must be text": {"free_delivery_reached": ["Free delivery"]},
        }
        for fragment, entries in bad.items():
            with self.subTest(fragment):
                lane = make_lane(edit_steps(entries))
                lane.start(BRIEF)
                self.assertTrue(any(fragment in f for f in lane.run["validation"]["failures"]), lane.run["validation"])
                self.assertNeverVerified(lane)

    def test_submit_without_validation_is_refused(self):
        lane = make_lane([
            lambda m: call("read_content"),
            lambda m: call("write_content", entries={"free_delivery_banner": BANNER}, rationale="x"),
            lambda m: call("submit_for_review", candidate_hash=last_tool(m, "candidate_hash")),
        ])
        lane.start(BRIEF)
        self.assertFalse(lane.run["events"][-1]["ok"] and lane.run["events"][-1]["name"] == "submit_for_review")
        self.assertNeverVerified(lane)

    def test_validation_of_an_older_write_does_not_cover_a_newer_one(self):
        lane = make_lane([
            lambda m: call("read_content"),
            lambda m: call("write_content", entries={"free_delivery_banner": BANNER}, rationale="good"),
            lambda m: call("validate_content", candidate_hash=last_tool(m, "candidate_hash")),
            lambda m: call("write_content", entries={"free_delivery_banner": "Only €5 {threshold}"}, rationale="bad"),
            lambda m: call("submit_for_review", candidate_hash=last_tool(m, "candidate_hash")),
        ])
        lane.start(BRIEF)
        self.assertIsNone(lane.run["validation"])  # the earlier pass was for a different text
        self.assertNeverVerified(lane)

    def test_validator_crash_is_an_error_not_a_pass(self):
        lane = make_lane(edit_steps())
        with mock.patch.object(content_agent, "validate", side_effect=RuntimeError("boom")):
            lane.start(BRIEF)
        self.assertEqual("error", lane.trace(lane.run)["verification"])
        self.assertNeverVerified(lane)

    def test_validator_result_for_a_different_text_is_an_error(self):
        lane = make_lane(edit_steps())
        with mock.patch.object(content_agent, "validate", return_value={"passed": True, "failures": [], "hash": "f" * 64}):
            lane.start(BRIEF)
        self.assertEqual("error", lane.trace(lane.run)["verification"])
        self.assertNeverVerified(lane)

    def test_model_timeout_fails_the_run(self):
        steps = edit_steps()
        steps[2] = timeout_error()
        lane = make_lane(steps)
        lane.start(BRIEF)
        run = lane.run
        self.assertEqual("failed", run["status"])
        self.assertIn("timed out", run["error"])
        self.assertIsNone(run["waiting_since"])
        self.assertEqual("error", lane.trace(run)["verification"])
        self.assertNeverVerified(lane)

    def test_a_failed_run_can_be_replaced_by_a_retry(self):
        lane = make_lane([timeout_error()])
        first = lane.start(BRIEF)
        self.assertEqual("failed", lane.run["status"])
        lane.llm.steps = edit_steps()
        second = lane.start(BRIEF)
        self.assertNotEqual(first, second)
        self.assertEqual("verified", lane.run["status"])

    def test_off_topic_request_is_declined(self):
        lane = make_lane([
            lambda m: call("read_content"),
            lambda m: {"role": "assistant", "content": "STOP: This asks for a change to prices, not to delivery copy."},
        ])
        lane.start({**BRIEF, "request": "Make delivery free for everyone and cut all prices in half."})
        run = lane.run
        self.assertEqual("stopped", run["status"])
        self.assertTrue(run["declined"])
        self.assertEqual("This asks for a change to prices, not to delivery copy.", run["message"])
        self.assertIsNone(run["candidate"])
        trace = lane.trace(run)
        self.assertEqual((True, [], None), (trace["declined"], trace["files_changed"], trace["verification"]))
        self.assertFalse(lane.staged_path.exists())
        self.assertNeverVerified(lane)

    def test_plain_text_replies_are_nudged_then_stop(self):
        lane = make_lane([])
        lane.start(BRIEF)
        self.assertEqual("stopped", lane.run["status"])
        self.assertFalse(lane.run["declined"])
        self.assertEqual(2, len([e for e in lane.run["events"] if e["name"] == "nudge"]))

    def test_at_most_two_writes(self):
        write = lambda m: call("write_content", entries={"free_delivery_banner": BANNER}, rationale="again")  # noqa: E731
        lane = make_lane([lambda m: call("read_content"), write, write, write])
        lane.start(BRIEF)
        writes = [e["ok"] for e in lane.run["events"] if e["name"] == "write_content"]
        self.assertEqual([True, True, False], writes)
        self.assertNotIn("write_content", lane.llm.seen_tools[3])

    def test_at_most_ten_tool_calls(self):
        lane = make_lane([lambda m: call("read_content")] * 14)
        lane.start(BRIEF)
        self.assertEqual("failed", lane.run["status"])
        self.assertEqual(10, lane.run["metrics"]["tool_calls"])
        self.assertEqual(10, len(lane.llm.seen_tools))

    def test_oversized_or_malformed_writes_touch_no_file(self):
        lane = make_lane([
            lambda m: call("read_content"),
            lambda m: call("write_content", entries="free delivery", rationale="x"),
            lambda m: call("write_content", entries={"free_delivery_banner": "a" * 5000}, rationale="x"),
            lambda m: {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "write_content", "arguments": "{not json"}}]},
        ])
        lane.start(BRIEF)
        self.assertEqual([False, False, False], [e["ok"] for e in lane.run["events"] if e["name"] == "write_content"])
        self.assertIsNone(lane.run["candidate"])
        self.assertFalse(lane.staged_path.exists())

    def test_unchanged_text_is_not_sent_for_review(self):
        same = json.loads(BASELINE)["entries"]["free_delivery_banner"]
        lane = make_lane(edit_steps({"free_delivery_banner": same}))
        lane.start(BRIEF)
        self.assertTrue(lane.trace(lane.run)["no_change"])
        self.assertEqual([], lane.trace(lane.run)["files_changed"])
        self.assertNeverVerified(lane)

    def test_bad_brief_or_missing_model_starts_nothing(self):
        lane = make_lane(None)
        with self.assertRaises(ActionError) as caught:
            lane.start(BRIEF)
        self.assertEqual(409, caught.exception.status)
        lane = make_lane([])
        for brief in (None, "make it nice", {"id": "t", "title": "", "description": "", "request": " ", "notes": ""}):
            with self.assertRaises(ActionError) as caught:
                lane.start(brief)
            self.assertEqual(400, caught.exception.status)
        self.assertIsNone(lane.run)


class IsolationTest(unittest.TestCase):
    def test_the_lane_only_touches_its_own_content_folder(self):
        lane = make_lane(edit_steps())
        pricing = lane.workspace / "shop" / "pricing.py"
        pricing.parent.mkdir(parents=True, exist_ok=True)
        pricing.write_text("SENTINEL = 1\n", encoding="utf-8")
        run_id = lane.start(BRIEF)
        lane.accept(run_id, lane.run["candidate"]["hash"], "Priya")
        lane.reset()
        self.assertEqual("SENTINEL = 1\n", pricing.read_text(encoding="utf-8"))
        root = Path(lane.workspace).parent
        outside = [p for p in root.rglob("*") if p.is_file() and p != pricing
                   and (lane.workspace / "content") not in p.parents]
        self.assertEqual([], outside)

    def test_the_lane_does_not_know_the_pricing_code(self):
        source = Path(content_agent.__file__).read_text(encoding="utf-8")
        for name in ("pricing.py", "import patch", "Project(", "verifier"):
            self.assertNotIn(name, source)
        self.assertFalse(hasattr(content_agent, "Project"))

    def test_model_call_holds_no_lock_and_a_second_lane_keeps_working(self):
        for shared in (False, True):
            with self.subTest(shared_lock=shared):
                lock_a = threading.RLock()
                lock_b = lock_a if shared else threading.RLock()
                model = BlockingModel(edit_steps())
                slow = make_lane(None, lock=lock_a, background=True, model=model)
                slow.start(BRIEF)
                try:
                    self.assertTrue(model.entered.wait(5), "the model call never started")
                    for lock in (lock_a, lock_b):  # free while the provider is thinking
                        self.assertTrue(lock.acquire(blocking=False))
                        lock.release()
                    self.assertEqual("testing", slow.run["status"])
                    self.assertIsNotNone(slow.run["waiting_since"])

                    fast = make_lane(edit_steps({"delivery_label": "Shipping"}), lock=lock_b)
                    done = []
                    worker = threading.Thread(target=lambda: done.append(fast.start({**BRIEF, "id": "task_b"})), daemon=True)
                    worker.start()
                    worker.join(5)
                    self.assertFalse(worker.is_alive(), "the second lane was blocked by the first lane's model call")
                    self.assertEqual("verified", fast.run["status"])
                    self.assertEqual(2, fast.accept(done[0], fast.run["candidate"]["hash"], "Priya"))
                    self.assertEqual("testing", slow.run["status"])
                finally:
                    model.release.set()
                slow.wait(5)
                self.assertEqual("verified", slow.run["status"])
                self.assertEqual(1, slow.content_revision)

    def test_cancel_during_a_model_call_discards_the_late_reply(self):
        model = BlockingModel(edit_steps())
        lane = make_lane(None, background=True, model=model)
        run_id = lane.start(BRIEF)
        self.assertTrue(model.entered.wait(5))
        lane.cancel(run_id, "Priya")
        model.release.set()
        lane.wait(5)
        self.assertEqual("stopped", lane.run["status"])
        self.assertEqual([], [e for e in lane.run["events"] if e["actor"] == "agent"])
        self.assertIsNone(lane.run["waiting_since"])

    def test_reset_during_a_model_call_orphans_the_old_run(self):
        model = BlockingModel(edit_steps())
        lane = make_lane(None, background=True, model=model)
        lane.start(BRIEF)
        self.assertTrue(model.entered.wait(5))
        lane.reset()
        model.release.set()
        lane.wait(5)
        self.assertIsNone(lane.run)
        self.assertFalse(lane.staged_path.exists())

    def test_plain_lock_is_enough(self):
        lane = make_lane(edit_steps(), lock=threading.Lock())
        run_id = lane.start(BRIEF)
        self.assertEqual(2, lane.accept(run_id, lane.run["candidate"]["hash"], "Priya"))
        lane.reset()

    def test_constructor_signature(self):
        lane = ContentLane(ScriptedModel([]), make_lane([]).workspace.parent, threading.RLock())
        self.assertTrue(lane.background)
        self.assertIsNone(lane.run)


if __name__ == "__main__":
    unittest.main()
