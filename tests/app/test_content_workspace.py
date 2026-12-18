"""The content lane inside the workspace and the server: two files, two agents, one shared state.
Both models are scripted test doubles; the pricing verifier and the content check are the real ones."""
import json
import sys
import threading
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from helpers import ScriptedModel, call, investigate_steps, last_tool, make_project, repair_steps
from app.content_agent import CONTENT_FILE, ContentLane
from app.llm import LLMError
from app.project import ActionError
from app.server import create_app
from app.workspace import Conflict, Workspace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "content"))

REQUEST = "Let customers spend their remaining loyalty balance at checkout."
WORDING = "Please make the free delivery banner sound friendlier."
BANNER = "Enjoy free delivery when you spend {threshold} or more."
ORIGINAL = "Free delivery on orders of {threshold} or more."
MAYA, JONAS, CLARA = {"X-Demo-User": "maya"}, {"X-Demo-User": "jonas"}, {"X-Demo-User": "clara"}


def content_steps(text=BANNER, submit=True):
    steps = [
        lambda m: call("read_content"),
        lambda m: call("write_content", entries={"free_delivery_banner": text}, rationale="Warmer wording."),
        lambda m: call("validate_content", candidate_hash=last_tool(m, "candidate_hash")),
    ]
    if submit:
        steps.append(lambda m: call("submit_for_review", candidate_hash=last_tool(m, "candidate_hash")))
    return steps


class Blocking(ScriptedModel):
    """Holds its first call open until the test releases it, like a slow provider."""

    def __init__(self, steps):
        super().__init__(steps)
        self.entered, self.release = threading.Event(), threading.Event()

    def complete(self, messages, tools):
        if not self.entered.is_set():
            self.entered.set()
            if not self.release.wait(10):
                raise LLMError("test never released the model call")
        return super().complete(messages, tools)


def build(pricing_steps=None, steps=None, model=None, background=False):
    project = make_project(pricing_steps if pricing_steps is not None else investigate_steps() + repair_steps())
    if model is None and steps is not None:
        model = ScriptedModel(steps)
    lane = ContentLane(model, project.workspace.parent, project.lock, background=background)
    app = create_app(project, lane)
    return project, lane, app.state.workspace, TestClient(app)


def wording(ws, title="Friendlier banner", owner="lena"):
    return ws.create("maya", title, "", owner, "content", WORDING)


def coding(ws, title="Enable loyalty credit"):
    return ws.create("maya", title, "", "jonas", "agent", REQUEST, {"threshold": 6000, "balance": 1, "fee": 600})


def task(ws, task_id):
    return next(t for t in ws.state()["tasks"] if t["id"] == task_id)


def accept(http, t, headers=MAYA, **override):
    body = {"run_id": t["review"]["run_id"], "candidate_hash": t["review"]["candidate_hash"], **override}
    return http.post(f"/api/workspace/tasks/{t['id']}/accept", json=body, headers=headers)


def banner(http):
    return http.get("/api/state").json()["delivery"]["texts"]["free_delivery_banner"]


class ContentTask(unittest.TestCase):
    def test_content_task_runs_to_review_and_claims_only_its_file(self):
        project, lane, ws, http = build(steps=content_steps())
        tid = wording(ws)
        t = task(ws, tid)
        self.assertEqual((t["kind"], t["lane"], t["target_files"], t["settings"]), ("content", "content", [CONTENT_FILE], None))
        ws.start("maya", tid)
        t = task(ws, tid)
        self.assertEqual((t["status"], t["waiting_on"], t["run_status"]), ("needs_input", "pm", "verified"))
        self.assertEqual(ws.writers, {CONTENT_FILE: tid})
        review = t["review"]
        self.assertEqual(review["validation"], {"passed": True, "failures": []})
        self.assertEqual(review["changes"], [{"key": "free_delivery_banner", "before": ORIGINAL, "after": BANNER}])
        self.assertIn("+", review["diff"])
        self.assertEqual(review["candidate_hash"], lane.run["candidate"]["hash"])
        self.assertEqual(lane.run["brief"]["request"], WORDING)  # the whole task reached the model's tool
        self.assertEqual(t["trace"]["files_changed"], [CONTENT_FILE])
        self.assertEqual(t["trace"]["waiting_client_seconds"], 0.0)
        self.assertFalse(t["trace"]["agent_declared_no_change"])
        self.assertIsNone(project.run)  # the pricing lane was never touched

    def test_state_lists_both_agents_runs_and_separate_revisions(self):
        project, lane, ws, http = build(steps=content_steps())
        tid = wording(ws)
        ws.start("maya", tid)
        s = ws.state()
        self.assertEqual([a["kind"] for a in s["agents"]], ["pricing", "content"])
        self.assertEqual([(r["lane"], r["task_id"], r["status"]) for r in s["runs"]], [("content", tid, "verified")])
        self.assertEqual((s["project"]["revision"], s["content"]["revision"]), (1, 1))
        self.assertIn("content", s["kinds"])

    def test_without_a_lane_nothing_about_content_is_offered(self):
        project = make_project([])
        ws = Workspace(project)
        s = ws.state()
        self.assertNotIn("content", s["kinds"])
        self.assertIsNone(s["content"])
        self.assertEqual([a["kind"] for a in s["agents"]], ["pricing"])
        self.assertIsNone(ws.delivery())
        with self.assertRaises(ActionError):
            wording(ws)
        http = TestClient(create_app(project))
        self.assertIsNone(http.get("/api/state").json()["delivery"])

    def test_failed_check_is_not_reviewable_and_releases_the_file(self):
        project, lane, ws, http = build(steps=content_steps(text="Free delivery from 60 euros.", submit=False))
        tid = wording(ws)
        ws.start("maya", tid)
        t = task(ws, tid)
        self.assertEqual((t["status"], t["waiting_on"]), ("needs_input", "retry"))
        self.assertFalse(t["review"]["validation"]["passed"])
        self.assertTrue(t["review"]["validation"]["failures"])
        self.assertEqual(ws.writers, {})
        self.assertEqual(accept(http, t).status_code, 409)
        self.assertEqual(banner(http), "Free delivery on orders of €60.00 or more.")


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.project, self.lane, self.ws, self.http = build(steps=content_steps())
        self.tid = wording(self.ws)
        self.ws.start("maya", self.tid)
        self.t = task(self.ws, self.tid)

    def test_customer_sees_the_original_until_the_pm_accepts(self):
        self.assertEqual(banner(self.http), "Free delivery on orders of €60.00 or more.")  # staged text is not shown
        self.assertEqual(self.http.get("/api/state").json()["delivery"]["revision"], 1)
        r = accept(self.http, self.t)
        self.assertEqual((r.status_code, r.json()["content_revision"]), (200, 2))
        delivery = self.http.get("/api/state").json()["delivery"]
        self.assertEqual(delivery["texts"]["free_delivery_banner"], "Enjoy free delivery when you spend €60.00 or more.")
        self.assertEqual(delivery["revision"], 2)
        self.assertEqual(self.project.revision, 1)  # pricing revision is counted separately
        t = task(self.ws, self.tid)
        self.assertEqual((t["status"], t["outcome"]), ("done", "Accepted as delivery wording revision 2"))
        self.assertEqual(self.ws.writers, {})
        self.assertEqual(t["review"]["changes"][0]["after"], BANNER)  # the reviewed change stays on the task

    def test_only_the_project_manager_can_accept(self):
        for headers in (JONAS, CLARA, {}, {"X-Demo-Role": "pm"}):
            self.assertEqual(accept(self.http, self.t, headers).status_code, 403)
        self.assertEqual(self.lane.content_revision, 1)
        self.assertEqual(banner(self.http), "Free delivery on orders of €60.00 or more.")

    def test_stale_hash_wrong_run_and_wrong_task_change_nothing(self):
        other = coding(self.ws)
        self.assertEqual(accept(self.http, self.t, candidate_hash="0" * 64).status_code, 409)
        self.assertEqual(accept(self.http, self.t, run_id="crun_other").status_code, 409)
        self.assertEqual(accept(self.http, self.t, candidate_hash=None).status_code, 409)
        self.assertEqual(self.http.post(f"/api/workspace/tasks/{other}/accept", json={
            "run_id": self.t["review"]["run_id"], "candidate_hash": self.t["review"]["candidate_hash"]},
            headers=MAYA).status_code, 409)
        self.assertEqual((self.lane.content_revision, self.lane.run["status"]), (1, "verified"))

    def test_second_acceptance_is_refused(self):
        self.assertEqual(accept(self.http, self.t).status_code, 200)
        self.assertEqual(accept(self.http, self.t).status_code, 409)
        self.assertEqual(self.lane.content_revision, 2)

    def test_staged_file_changed_after_review_is_refused(self):
        self.lane.staged_path.write_text(self.lane.staged_path.read_text(encoding="utf-8").replace("Enjoy", "Get"),
                                         encoding="utf-8", newline="\n")
        self.assertEqual(accept(self.http, self.t).status_code, 409)
        self.assertEqual(banner(self.http), "Free delivery on orders of €60.00 or more.")

    def test_placeholders_are_filled_from_the_checkout_settings_and_text_stays_text(self):
        accept(self.http, self.t)
        self.http.post("/api/client/request", json={"request": REQUEST, "threshold": "75.37", "balance": "2.43",
                                                    "fee": "4.50"}, headers={"X-Demo-Role": "client"})
        texts = self.http.get("/api/state").json()["delivery"]["texts"]
        self.assertEqual(texts["free_delivery_banner"], "Enjoy free delivery when you spend €75.37 or more.")
        self.assertEqual(texts["delivery_fee_note"], "A delivery fee of €4.50 applies to orders below €75.37.")
        self.assertEqual(self.http.get("/api/quote", params={"subtotal": 7537}).json()["threshold"], 7537)
        js = (Path(__file__).resolve().parents[2] / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('typeof tx[k] === "string" ? esc(tx[k])', js)  # wording is escaped, never inserted as markup


class TwoLanes(unittest.TestCase):
    def test_both_agents_work_at_once_and_a_third_task_is_blocked(self):
        slow = Blocking(content_steps())
        project, lane, ws, http = build(investigate_steps() + repair_steps(), model=slow, background=True)
        self.addCleanup(lambda: (slow.release.set(), lane.wait(10)))
        c1, p1 = wording(ws), coding(ws)
        ws.start("maya", c1)
        self.assertTrue(slow.entered.wait(10))       # the content model call is open
        ws.start("maya", p1)                         # the pricing agent runs meanwhile, to the client decision
        s = ws.state()
        self.assertEqual(s["writers"], {CONTENT_FILE: c1, "shop/pricing.py": p1})
        self.assertEqual({r["lane"]: r["status"] for r in s["runs"]}, {"content": "testing", "pricing": "awaiting_decision"})
        self.assertEqual(task(ws, c1)["status"], "in_progress")
        c2 = wording(ws, "Shorter fee note")
        with self.assertRaises(Conflict) as ctx:     # a third task on a file already in work
            ws.start("jonas", c2)
        d = ctx.exception.detail
        self.assertEqual((d["file"], d["existing_task"], d["revision"]), (CONTENT_FILE, c1, 1))
        r = http.post(f"/api/workspace/tasks/{coding(ws, 'Second pricing change')}/start", json={}, headers=JONAS)
        self.assertEqual((r.status_code, r.json()["conflict"]["file"]), (409, "shop/pricing.py"))
        slow.release.set()
        lane.wait(10)
        self.assertEqual(task(ws, c1)["waiting_on"], "pm")

    def test_both_accepted_changes_show_in_the_same_checkout(self):
        project, lane, ws, http = build(investigate_steps() + repair_steps(), steps=content_steps())
        c1, p1 = wording(ws), coding(ws)
        ws.start("maya", c1)
        ws.start("maya", p1)
        before = http.get("/api/quote", params={"subtotal": 6000}).json()["with_credit"]
        self.assertEqual((before["credit"], banner(http)), (0, "Free delivery on orders of €60.00 or more."))
        run = project.run
        project.decide(run["id"], run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
        self.assertEqual(project.run["status"], "verified")
        v = project.run["verification"]
        self.assertEqual(http.post("/api/pm/accept", json={"run_id": run["id"], "candidate_hash": v["hash"],
                                                           "verification_id": v["id"]},
                                   headers={"X-Demo-Role": "pm"}).status_code, 200)
        self.assertEqual(banner(http), "Free delivery on orders of €60.00 or more.")  # pricing acceptance moved no wording
        self.assertEqual(accept(http, task(ws, c1)).status_code, 200)
        state = http.get("/api/state").json()
        after = http.get("/api/quote", params={"subtotal": 6000}).json()["with_credit"]
        self.assertEqual((after["credit"], after["shipping"], after["total"]), (1, 0, 5999))
        self.assertEqual(state["delivery"]["texts"]["free_delivery_banner"], "Enjoy free delivery when you spend €60.00 or more.")
        self.assertEqual((state["revision"], state["delivery"]["revision"]), (2, 2))
        self.assertEqual([task(ws, i)["status"] for i in (c1, p1)], ["done", "done"])

    def test_queue_is_per_file(self):
        project, lane, ws, http = build(investigate_steps() + repair_steps(),
                                        steps=content_steps() + content_steps("Free delivery starts at {threshold}."))
        c1, c2, p1 = wording(ws), wording(ws, "Second wording"), coding(ws)
        ws.start("maya", c1)
        with self.assertRaises(Conflict):
            ws.start("maya", c2)
        ws.enqueue("maya", c2)
        self.assertEqual(task(ws, c2)["queued"]["file"], CONTENT_FILE)
        ws.start("maya", p1)                         # the pricing file is free although a content task is queued
        self.assertEqual(task(ws, p1)["run_status"], "awaiting_decision")
        accept(http, task(ws, c1))                   # frees delivery.json; the queued wording task starts by itself
        t2 = task(ws, c2)
        self.assertEqual((t2["run_status"], t2["base_revision"], t2["queued"]), ("verified", 2, None))
        self.assertEqual(ws.writers, {CONTENT_FILE: c2, "shop/pricing.py": p1})

    def test_client_request_is_not_held_back_by_content_work(self):
        project, lane, ws, http = build([], steps=content_steps())
        c1 = wording(ws)
        ws.start("maya", c1)
        r = http.post("/api/client/request", json={"request": REQUEST, "threshold": "60.00", "balance": "0.01",
                                                   "fee": "6.00"}, headers={"X-Demo-Role": "client"}).json()
        self.assertFalse(r["pending"])
        self.assertEqual(lane.run["status"], "verified")


class ResetAndCancel(unittest.TestCase):
    def test_reset_is_refused_while_content_work_is_protected_then_rebuilds_both(self):
        project, lane, ws, http = build(steps=content_steps())
        tid = wording(ws)
        ws.start("maya", tid)
        r = http.post("/api/reset", json={}, headers={"X-Demo-Role": "pm"})
        self.assertEqual(r.status_code, 409)
        self.assertIn(tid, r.json()["error"])
        accept(http, task(ws, tid))
        self.assertEqual(http.post("/api/reset", json={}, headers={"X-Demo-Role": "pm"}).status_code, 200)
        self.assertEqual((lane.content_revision, lane.run, ws.state()["tasks"]), (1, None, []))
        self.assertTrue(lane.accepted_path.exists())  # the pricing reset deleted the folder; the lane rebuilt it
        self.assertEqual(banner(http), "Free delivery on orders of €60.00 or more.")
        tid = wording(ws)                             # and it is usable again
        lane.llm.steps = content_steps()
        ws.start("maya", tid)
        self.assertEqual(task(ws, tid)["run_status"], "verified")

    def test_reset_is_refused_for_a_content_run_without_a_task(self):
        project, lane, ws, http = build(steps=content_steps())
        lane.start({"id": None, "title": "Direct run", "description": "", "request": WORDING, "notes": ""})
        r = http.post("/api/reset", json={}, headers={"X-Demo-Role": "pm"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(lane.run["status"], "verified")

    def test_cancel_discards_a_late_model_reply_and_frees_the_file(self):
        slow = Blocking(content_steps())
        project, lane, ws, http = build([], model=slow, background=True)
        self.addCleanup(lambda: (slow.release.set(), lane.wait(10)))
        tid = wording(ws)
        ws.start("maya", tid)
        self.assertTrue(slow.entered.wait(10))
        self.assertEqual(http.post(f"/api/workspace/tasks/{tid}/cancel", json={}, headers=JONAS).status_code, 200)
        slow.release.set()
        lane.wait(10)
        self.assertEqual((lane.run["status"], lane.run["candidate"]), ("stopped", None))  # the late reply did nothing
        t = task(ws, tid)
        self.assertEqual((t["status"], ws.writers), ("done", {}))
        self.assertEqual(banner(http), "Free delivery on orders of €60.00 or more.")
        self.assertEqual(json.loads(lane.accepted_path.read_text(encoding="utf-8"))["entries"]["free_delivery_banner"], ORIGINAL)

    def test_model_failure_releases_the_file_and_allows_retry(self):
        project, lane, ws, http = build(steps=[LLMError("timed out after 1s")] + content_steps())
        tid = wording(ws)
        ws.start("maya", tid)
        t = task(ws, tid)
        self.assertEqual((t["waiting_on"], ws.writers), ("retry", {}))
        ws.start("maya", tid)
        t = task(ws, tid)
        self.assertEqual((t["run_status"], len(t["run_ids"])), ("verified", 2))


if __name__ == "__main__":
    unittest.main()
