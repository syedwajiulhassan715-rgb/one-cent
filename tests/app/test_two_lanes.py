"""Two agents in one workspace: checkout pricing and delivery wording, each on its own file.

Both lanes run their real loops in real background threads here. The models are scripted test doubles
(no live model is called); the pricing verifier and the content check are the real ones.
"""
import json
import tempfile
import threading
import time
import unittest

from fastapi.testclient import TestClient

from helpers import VERIFIER_LABEL, VERIFY, ScriptedModel, call, investigate_steps, last_tool
from app.content_agent import CONTENT_FILE, ContentLane
from app.llm import LLMError
from app.project import ActionError, Project
from app.server import create_app
from app.workspace import PRICING_FILE, Conflict, Workspace

REQUEST = "Let customers spend their remaining loyalty balance at checkout."
BANNER = "Enjoy free delivery when you spend {threshold} or more."
NOTE = "Orders under {threshold} have a delivery fee of {fee}."


class GatedModel(ScriptedModel):
    """Holds every call open until the test opens the gate, like a slow provider."""

    def __init__(self, steps):
        super().__init__(steps)
        self.entered, self.gate, self.inside = threading.Event(), threading.Event(), False

    def complete(self, messages, tools):
        self.inside = True
        self.entered.set()
        try:
            if not self.gate.wait(15):
                raise LLMError("test never released the model call")
            return super().complete(messages, tools)
        finally:
            self.inside = False


def content_steps(entries=None):
    return [
        lambda m: call("read_content"),
        lambda m: call("write_content", entries=entries or {"free_delivery_banner": BANNER},
                       rationale="Warmer wording, same promise."),
        lambda m: call("validate_content", candidate_hash=last_tool(m, "candidate_hash")),
        lambda m: call("submit_for_review", candidate_hash=last_tool(m, "candidate_hash")),
    ]


def build(pricing_steps, lane_steps, gated=False, background=None):
    """A workspace with both lanes. Each lane has its own model double, as each has its own client in the server."""
    kind = GatedModel if gated else ScriptedModel
    background = gated if background is None else background
    tmp = tempfile.mkdtemp(prefix="one_cent_lanes_")
    pricing = kind(pricing_steps)
    project = Project(verify=VERIFY, verifier_label=VERIFIER_LABEL, llm=pricing, runtime_dir=tmp,
                      background=background, recording_path=None)
    wording = kind(lane_steps) if lane_steps is not None else None
    lane = ContentLane(wording, tmp, project.lock, background=background)
    return project, lane, Workspace(project, content=lane), pricing, wording


def coding(ws, title="Enable loyalty credit"):
    return ws.create("maya", title, "", "jonas", "agent", REQUEST, {"threshold": 6000, "balance": 1, "fee": 600})


def wording(ws, title="Friendlier free-delivery banner"):
    return ws.create("maya", title, "", "lena", "content", "Make the free delivery banner sound friendlier.")


def task(ws, task_id):
    return next(t for t in ws.state()["tasks"] if t["id"] == task_id)


def until(condition, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


class ConcurrentExecution(unittest.TestCase):
    def test_both_agents_are_inside_a_model_call_at_the_same_time(self):
        project, lane, ws, pm, cm = build(investigate_steps(), content_steps(), gated=True)
        a, b = coding(ws), wording(ws)
        ws.start("maya", a)
        self.assertTrue(pm.entered.wait(10))
        ws.start("maya", b)  # a different file: no conflict, no queue
        self.assertTrue(cm.entered.wait(10))

        state = ws.state()
        self.assertEqual(state["writers"], {PRICING_FILE: a, CONTENT_FILE: b})
        self.assertEqual(state["queue"], [])
        self.assertEqual({r["lane"]: r["task_id"] for r in state["runs"]}, {"pricing": a, "content": b})
        self.assertTrue(all(r["waiting_since"] is not None for r in state["runs"]))  # both models are working now
        self.assertEqual([task(ws, i)["status"] for i in (a, b)], ["in_progress", "in_progress"])
        self.assertNotEqual(project.run["id"], lane.run["id"])
        self.assertTrue(pm.inside and cm.inside)  # both model calls are open at this moment, in two threads

        pm.gate.set()
        cm.gate.set()
        self.assertTrue(until(lambda: task(ws, a)["run_status"] == "awaiting_decision"), task(ws, a)["run_status"])
        self.assertTrue(until(lambda: task(ws, b)["run_status"] == "verified"), task(ws, b)["run_status"])

        # Each task carries the facts of its own run only.
        ta, tb = task(ws, a), task(ws, b)
        self.assertEqual((ta["trace"]["model_calls"], tb["trace"]["model_calls"]), (5, 4))
        self.assertEqual((ta["lane"], tb["lane"]), ("pricing", "content"))
        self.assertEqual((ta["waiting_on"], tb["waiting_on"]), ("client", "pm"))
        self.assertEqual(tb["trace"]["files_changed"], [CONTENT_FILE])

    def test_accepting_wording_does_not_touch_the_pricing_run(self):
        project, lane, ws, pm, cm = build(investigate_steps(), content_steps(), gated=True)
        a, b = coding(ws), wording(ws)
        ws.start("maya", a)
        ws.start("maya", b)
        pm.gate.set()
        cm.gate.set()
        self.assertTrue(until(lambda: task(ws, a)["run_status"] == "awaiting_decision"
                              and task(ws, b)["run_status"] == "verified"))
        review = task(ws, b)["review"]
        pricing_run, source = project.run["id"], project.accepted_path.read_text(encoding="utf-8")

        self.assertEqual(ws.accept_content("maya", b, review["run_id"], review["candidate_hash"]), 2)

        tb, state = task(ws, b), ws.state()
        self.assertEqual((tb["status"], tb["outcome"]), ("done", "Accepted as delivery wording revision 2"))
        self.assertEqual(state["writers"], {PRICING_FILE: a})  # only the wording file was released
        self.assertEqual((state["content"]["revision"], state["project"]["revision"]), (2, 1))
        self.assertEqual(state["content"]["accepted_hash"], review["candidate_hash"])
        self.assertEqual((project.run["id"], project.run["status"]), (pricing_run, "awaiting_decision"))
        self.assertEqual(project.accepted_path.read_text(encoding="utf-8"), source)
        self.assertEqual(json.loads(lane.accepted_path.read_text(encoding="utf-8"))["entries"]["free_delivery_banner"],
                         BANNER)


class WordingTasks(unittest.TestCase):
    def ready(self, extra=()):
        project, lane, ws, _, _ = build([], content_steps() + list(extra))
        tid = wording(ws)
        ws.start("lena", tid)
        return project, lane, ws, tid

    def test_review_shows_the_candidate_its_check_and_the_changed_entries(self):
        _, lane, ws, tid = self.ready()
        t = task(ws, tid)
        review = t["review"]
        self.assertEqual((t["status"], t["waiting_on"], t["agent"]), ("needs_input", "pm", "Delivery content agent"))
        self.assertEqual(review["validation"], {"passed": True, "failures": []})
        self.assertEqual(review["candidate_hash"], lane.run["candidate"]["hash"])
        self.assertEqual([c["key"] for c in review["changes"]], ["free_delivery_banner"])
        self.assertEqual(review["changes"][0]["after"], BANNER)
        self.assertIn("+", review["diff"])
        self.assertIsNone(t["settings"])  # no amounts belong to a wording task

    def test_only_the_project_manager_accepts_and_only_this_run_and_candidate(self):
        _, lane, ws, tid = self.ready()
        review, before = task(ws, tid)["review"], lane.accepted_path.read_text(encoding="utf-8")
        refused = [
            (lambda: ws.accept_content("lena", tid, review["run_id"], review["candidate_hash"]), 403),
            (lambda: ws.accept_content("clara", tid, review["run_id"], review["candidate_hash"]), 403),
            (lambda: ws.accept_content("maya", tid, "crun_other", review["candidate_hash"]), 409),
            (lambda: ws.accept_content("maya", tid, None, review["candidate_hash"]), 409),
            (lambda: ws.accept_content("maya", tid, review["run_id"], "0" * 64), 409),
            (lambda: ws.accept_content("maya", tid, review["run_id"], None), 409),
        ]
        for action, status in refused:
            with self.assertRaises(ActionError) as ctx:
                action()
            self.assertEqual(ctx.exception.status, status)
            self.assertEqual(lane.accepted_path.read_text(encoding="utf-8"), before)
        self.assertEqual((lane.content_revision, task(ws, tid)["waiting_on"]), (1, "pm"))

    def test_a_staged_file_changed_after_the_check_is_refused(self):
        _, lane, ws, tid = self.ready()
        review, before = task(ws, tid)["review"], lane.accepted_path.read_text(encoding="utf-8")
        lane.staged_path.write_text(lane.staged_path.read_text(encoding="utf-8").replace("Enjoy", "Get 50% off and"),
                                    encoding="utf-8", newline="\n")
        with self.assertRaises(ActionError) as ctx:
            ws.accept_content("maya", tid, review["run_id"], review["candidate_hash"])
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(lane.accepted_path.read_text(encoding="utf-8"), before)

    def test_a_pricing_task_cannot_be_accepted_as_wording(self):
        project, lane, ws, _, _ = build(investigate_steps(), content_steps())
        a = coding(ws)
        ws.start("maya", a)
        with self.assertRaises(ActionError) as ctx:
            ws.accept_content("maya", a, project.run["id"], "0" * 64)
        self.assertEqual(ctx.exception.status, 409)

    def test_two_wording_tasks_conflict_on_the_file_and_the_second_starts_from_the_new_wording(self):
        _, lane, ws, first = self.ready(extra=content_steps({"delivery_fee_note": NOTE}))
        second = wording(ws, "Shorter fee note")
        with self.assertRaises(Conflict) as ctx:
            ws.start("lena", second)
        self.assertEqual((ctx.exception.detail["file"], ctx.exception.detail["existing_task"]), (CONTENT_FILE, first))
        ws.enqueue("lena", second)
        self.assertEqual(task(ws, second)["queued"]["file"], CONTENT_FILE)

        review = task(ws, first)["review"]
        ws.accept_content("maya", first, review["run_id"], review["candidate_hash"])

        t = task(ws, second)  # started by the queue as soon as the file was free
        self.assertEqual((t["run_status"], t["base_revision"], t["queued"]), ("verified", 2, None))
        self.assertTrue(any("revalidated" in e["text"] and "was 1 when queued" in e["text"] for e in t["log"]))
        entries = json.loads(t["review"]["diff"] and lane.staged_path.read_text(encoding="utf-8"))["entries"]
        self.assertEqual((entries["free_delivery_banner"], entries["delivery_fee_note"]), (BANNER, NOTE))

    def test_a_wording_run_never_holds_back_a_client_pricing_request(self):
        project, lane, ws, tid = self.ready()
        result = ws.client_request(REQUEST, 6000, 1, 600)
        self.assertFalse(result["pending"])
        self.assertEqual(task(ws, tid)["run_status"], "verified")  # untouched
        self.assertEqual(ws.state()["writers"].get(CONTENT_FILE), tid)

    def test_a_queued_pricing_task_does_not_wait_for_the_wording_file(self):
        project, lane, ws, _, _ = build(investigate_steps() + investigate_steps(), content_steps())
        a, b, c = coding(ws), coding(ws, "Second pricing change"), wording(ws)
        ws.start("maya", a)
        ws.enqueue("maya", b)
        ws.start("maya", c)  # the queue for pricing.py does not block delivery.json
        self.assertEqual(task(ws, c)["run_status"], "verified")
        self.assertEqual(ws.state()["queue"], [b])

    def test_cancel_releases_the_wording_file_and_applies_nothing(self):
        _, lane, ws, tid = self.ready()
        before = lane.accepted_path.read_text(encoding="utf-8")
        ws.cancel("lena", tid)
        self.assertEqual(ws.state()["writers"], {})
        self.assertEqual((lane.run["status"], lane.content_revision), ("stopped", 1))
        self.assertEqual(lane.accepted_path.read_text(encoding="utf-8"), before)

    def test_a_declined_request_ends_without_a_change(self):
        project, lane, ws, _, _ = build([], [lambda m: call("read_content"), lambda m: {
            "role": "assistant", "content": "STOP: this asks for a new delivery fee, which is not wording."}])
        tid = ws.create("maya", "Raise the delivery fee", "", "lena", "content", "Set the delivery fee to 8 euros.")
        ws.start("lena", tid)
        t = task(ws, tid)
        self.assertEqual((t["status"], t["waiting_on"], t["review"]), ("needs_input", "retry", None))
        self.assertTrue(t["trace"]["declined"])
        self.assertEqual((ws.state()["writers"], lane.content_revision), ({}, 1))

    def test_without_a_content_lane_the_kind_is_not_offered(self):
        tmp = tempfile.mkdtemp(prefix="one_cent_lanes_")
        project = Project(verify=VERIFY, verifier_label=VERIFIER_LABEL, llm=ScriptedModel([]), runtime_dir=tmp,
                          background=False, recording_path=None)
        ws = Workspace(project)
        state = ws.state()
        self.assertNotIn("content", state["kinds"])
        self.assertEqual(([a["kind"] for a in state["agents"]], state["content"]), (["pricing"], None))
        with self.assertRaises(ActionError):
            ws.create("maya", "Banner", "", "lena", "content", "Friendlier banner.")

    def test_no_model_for_the_content_agent_claims_no_file(self):
        project, lane, ws, _, _ = build([], None)
        tid = wording(ws)
        with self.assertRaises(ActionError) as ctx:
            ws.start("lena", tid)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ws.state()["writers"], {})


class Http(unittest.TestCase):
    def setUp(self):
        self.project, self.lane, _, _, _ = build([], content_steps())
        app = create_app(self.project, self.lane)
        self.ws, self.http = app.state.workspace, TestClient(app)

    def post(self, path, user, **body):
        return self.http.post(path, json=body, headers={"X-Demo-User": user})

    def test_create_start_review_and_accept_over_http(self):
        made = self.post("/api/workspace/tasks", "maya", title="Friendlier banner", kind="content", assignee="lena",
                         request="Make the free delivery banner sound friendlier.")
        self.assertEqual(made.status_code, 200, made.text)
        tid = made.json()["task_id"]
        self.assertEqual(self.post(f"/api/workspace/tasks/{tid}/start", "lena").status_code, 200)
        state = self.http.get("/api/workspace/state").json()
        review = next(t for t in state["tasks"] if t["id"] == tid)["review"]
        self.assertEqual([a["kind"] for a in state["agents"]], ["pricing", "content"])
        self.assertEqual(state["kinds"]["content"], "Content agent")

        body = {"run_id": review["run_id"], "candidate_hash": review["candidate_hash"]}
        self.assertEqual(self.post(f"/api/workspace/tasks/{tid}/accept", "lena", **body).status_code, 403)
        self.assertEqual(self.post(f"/api/workspace/tasks/{tid}/accept", "maya", run_id=review["run_id"],
                                   candidate_hash="f" * 64).status_code, 409)
        self.assertEqual(self.post(f"/api/workspace/tasks/{tid}/accept", "maya", **body).status_code, 200)
        self.assertEqual(self.post(f"/api/workspace/tasks/{tid}/accept", "maya", **body).status_code, 409)  # once
        state = self.http.get("/api/workspace/state").json()
        self.assertEqual((state["content"]["revision"], state["writers"]), (2, {}))

    def test_reset_is_refused_while_wording_is_in_work_and_restores_the_shop_text_after(self):
        tid = self.ws.create("maya", "Friendlier banner", "", "lena", "content", "Friendlier banner.")
        self.ws.start("lena", tid)
        reset = lambda: self.http.post("/api/reset", headers={"X-Demo-Role": "pm"})  # noqa: E731
        self.assertEqual(reset().status_code, 409)
        review = next(t for t in self.ws.state()["tasks"] if t["id"] == tid)["review"]
        self.ws.accept_content("maya", tid, review["run_id"], review["candidate_hash"])
        self.assertEqual(self.lane.content_revision, 2)
        self.assertEqual(reset().status_code, 200)
        self.assertEqual(self.lane.content_revision, 1)
        self.assertNotIn(BANNER, self.lane.accepted_path.read_text(encoding="utf-8"))
        self.assertEqual(self.ws.state()["tasks"], [])


if __name__ == "__main__":
    unittest.main()
