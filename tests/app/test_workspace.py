"""Workspace: tasks, presence, real run synchronisation, file-level coordination and authority.
The model is the scripted test double from helpers; the verifier is the real protected one."""
import threading
import unittest

from fastapi.testclient import TestClient

from helpers import call, investigate_steps, make_project, repair_steps, timeout_error
from app.project import ActionError
from app.server import create_app
from app.workspace import Conflict, Workspace

REQUEST = "Let customers spend their remaining loyalty balance at checkout."


def workspace(steps, **kw):
    project = make_project(steps)
    return project, Workspace(project, **kw)


def coding(ws, by="maya", owner="jonas", title="Enable loyalty credit", notes=""):
    return ws.create(by, title, "", owner, "agent", REQUEST, {"threshold": 6000, "balance": 1, "fee": 600}, notes)


def task(ws, task_id):
    return next(t for t in ws.state()["tasks"] if t["id"] == task_id)


class Tasks(unittest.TestCase):
    def test_create_assign_and_move_a_human_task(self):
        _, ws = workspace([])
        tid = ws.create("maya", "Write release note", "Two lines for the client", "jonas")
        t = task(ws, tid)
        self.assertEqual((t["id"], t["project_id"], t["assignee"], t["kind"], t["status"]),
                         ("T-1", "prj-checkout", "jonas", "human", "up_next"))
        self.assertEqual(t["target_files"], [])
        ws.assign("jonas", tid, "lena")
        ws.move("lena", tid, "in_progress")
        self.assertEqual((task(ws, tid)["assignee"], task(ws, tid)["status"]), ("lena", "in_progress"))
        ws.move("lena", tid, "done")
        self.assertIsNotNone(task(ws, tid)["finished_at"])

    def test_unsupported_work_is_not_pretended(self):
        _, ws = workspace([])
        with self.assertRaises(ActionError):
            ws.create("maya", "Deploy to production", kind="deploy")
        tid = ws.create("maya", "Write release note")
        with self.assertRaises(ActionError) as ctx:
            ws.start("maya", tid)  # a human task never starts an agent
        self.assertEqual(ctx.exception.status, 409)

    def test_client_cannot_create_or_assign_team_tasks(self):
        _, ws = workspace([])
        for action in (lambda: ws.create("clara", "Sneaky"), lambda: ws.create("maya", "x", assignee="clara"),
                       lambda: ws.create("nobody", "x")):
            with self.assertRaises(ActionError):
                action()

    def test_agent_task_status_cannot_be_set_by_hand(self):
        _, ws = workspace([])
        tid = coding(ws)
        with self.assertRaises(ActionError):
            ws.move("maya", tid, "done")


class Presence(unittest.TestCase):
    def test_presence_needs_heartbeats_and_expires(self):
        now = [1000.0]
        _, ws = workspace([], clock=lambda: now[0], presence_ttl=8)
        self.assertEqual(ws.presence(), {})  # nobody is shown online without a session
        ws.heartbeat("s1", "maya", "workspace")
        ws.heartbeat("s2", "jonas", "workspace")
        ws.heartbeat("s3", "jonas", "pm")
        online = ws.presence()
        self.assertEqual(sorted(online), ["jonas", "maya"])
        self.assertEqual(online["jonas"]["sessions"], 2)
        now[0] += 6
        ws.heartbeat("s1", "maya", "workspace")
        now[0] += 6  # jonas has been silent for 12 s, maya for 6 s
        self.assertEqual(sorted(ws.presence()), ["maya"])
        ws.leave("s1")
        self.assertEqual(ws.presence(), {})

    def test_unknown_identity_is_refused(self):
        _, ws = workspace([])
        with self.assertRaises(ActionError):
            ws.heartbeat("s1", "ghost")


class RunSync(unittest.TestCase):
    def test_task_follows_the_real_run_to_acceptance(self):
        project, ws = workspace(investigate_steps() + repair_steps())
        tid = coding(ws)
        self.assertEqual(task(ws, tid)["status"], "up_next")
        ws.start("jonas", tid)
        t = task(ws, tid)
        self.assertEqual((t["status"], t["waiting_on"], t["run_id"]), ("needs_input", "client", project.run["id"]))
        self.assertEqual(ws.state()["writers"], {"shop/pricing.py": tid})
        self.assertEqual(t["trace"]["model_calls"], 5)
        self.assertEqual(t["trace"]["tool_calls"], 5)
        self.assertIsNone(t["trace"]["tokens_in"])  # the double reports no usage, so none is invented
        self.assertIsNone(t["trace"]["cost_usd"])
        run = project.run
        project.decide(run["id"], run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
        t = task(ws, tid)
        self.assertEqual((t["status"], t["waiting_on"], t["trace"]["verification"]), ("needs_input", "pm", "passed"))
        self.assertEqual(t["trace"]["files_changed"], ["shop/pricing.py"])
        project.accept(run["id"], run["verification"]["hash"], run["verification"]["id"])
        t = task(ws, tid)
        self.assertEqual((t["status"], t["outcome"]), ("done", "Accepted as revision 2"))
        self.assertEqual(ws.state()["writers"], {})

    def test_usage_and_cost_only_when_reported_and_priced(self):
        project, ws = workspace(investigate_steps())
        real = project.llm.complete

        def with_usage(messages, tools):
            project.llm.last_usage = {"input": 1000, "output": 200}
            return real(messages, tools)
        project.llm.complete = with_usage
        tid = coding(ws)
        ws.start("jonas", tid)
        trace = task(ws, tid)["trace"]
        self.assertEqual((trace["tokens_in"], trace["tokens_out"], trace["cost_usd"]), (5000, 1000, None))
        project.llm.pricing = (2.0, 10.0)
        self.assertEqual(task(ws, tid)["trace"]["cost_usd"], round((5000 * 2 + 1000 * 10) / 1e6, 4))

    def test_question_pauses_and_the_answer_changes_what_the_agent_does(self):
        seen = {}

        def after_answer(messages):
            seen["answer"] = messages[-1]["content"]
            cap = "min(balance, subtotal)" if "Goods only" in seen["answer"] else "balance"
            return call("write_candidate", base_revision=1, rationale="Per the team's answer.",
                        replacements=[{"target": "credit", "expression": cap}])
        steps = investigate_steps()
        steps[2:3] = [lambda m: call("ask_team", question="May credit also pay for delivery?",
                                     options=["Goods only", "Delivery too"]), after_answer]
        project, ws = workspace(steps)
        tid = coding(ws, notes="Check with the team whether credit may also pay for delivery.")
        ws.start("jonas", tid)
        t = task(ws, tid)
        self.assertEqual((t["status"], t["waiting_on"]), ("needs_input", "team"))
        self.assertEqual(t["question"]["options"], ["Goods only", "Delivery too"])
        self.assertIsNone(project.run["candidate"])  # nothing was written while waiting
        with self.assertRaises(ActionError):
            ws.answer("clara", tid, t["question"]["id"], "Goods only")  # clients do not answer engineering questions
        with self.assertRaises(ActionError):
            ws.answer("lena", tid, "q_wrong", "Goods only")
        ws.answer("lena", tid, t["question"]["id"], "Goods only")
        self.assertIn("Goods only", seen["answer"])
        self.assertIn("Lena Hofer", seen["answer"])
        self.assertEqual(project.run["candidate"]["expressions"]["credit"], "min(balance, subtotal)")
        self.assertEqual(task(ws, tid)["waiting_on"], "client")
        self.assertGreaterEqual(task(ws, tid)["trace"]["waiting_team_seconds"], 0)

    def test_no_question_tool_without_team_notes(self):
        project, ws = workspace(investigate_steps())
        ws.start("jonas", coding(ws))
        self.assertTrue(all("ask_team" not in tools for tools in project.llm.seen_tools))


class Coordination(unittest.TestCase):
    def test_second_writer_is_blocked_with_full_detail(self):
        project, ws = workspace(investigate_steps())
        first, second = coding(ws, owner="jonas"), coding(ws, owner="lena", title="Round credit differently")
        ws.start("jonas", first)
        run_id = project.run["id"]
        with self.assertRaises(Conflict) as ctx:
            ws.start("lena", second)
        d = ctx.exception.detail
        self.assertEqual((d["existing_task"], d["existing_owner"], d["existing_agent"], d["file"], d["revision"]),
                         (first, "Jonas Weber", "Checkout coding agent", "shop/pricing.py", 1))
        self.assertEqual(project.run["id"], run_id)  # the first run was not replaced
        self.assertEqual(task(ws, second)["status"], "up_next")
        human = ws.create("maya", "Review the promises file")  # work that writes nothing stays available
        ws.move("maya", human, "in_progress")

    def test_simultaneous_starts_admit_exactly_one_writer(self):
        project, ws = workspace(investigate_steps())
        ids = [coding(ws, title=f"Change {n}") for n in range(6)]
        barrier, results = threading.Barrier(len(ids)), []

        def go(tid):
            barrier.wait()
            try:
                ws.start("jonas", tid)
                results.append("started")
            except Conflict:
                results.append("conflict")
        threads = [threading.Thread(target=go, args=(tid,)) for tid in ids]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), ["conflict"] * 5 + ["started"])
        self.assertEqual(len(ws.state()["writers"]), 1)

    def test_queue_starts_after_release_and_revalidates_the_revision(self):
        project, ws = workspace(investigate_steps() + repair_steps() + investigate_steps())
        first, second = coding(ws), coding(ws, owner="lena", title="Second change")
        ws.start("jonas", first)
        with self.assertRaises(ActionError):
            ws.enqueue("lena", first)  # nothing blocks the running task itself
        ws.enqueue("lena", second)
        t = task(ws, second)
        self.assertEqual((t["queue_position"], t["queued"]["behind"], t["queued"]["revision"]), (1, first, 1))
        run = project.run
        project.decide(run["id"], run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
        self.assertEqual(project.run["id"], run["id"])  # still queued while the first awaits acceptance
        project.accept(run["id"], run["verification"]["hash"], run["verification"]["id"])
        state = ws.state()  # the next poll releases the file and starts the queued task
        t = next(x for x in state["tasks"] if x["id"] == second)
        self.assertEqual((t["base_revision"], project.run["task_id"]), (2, second))
        self.assertTrue(any("Queue started the coding agent on T-2 (base revision 2)" in f"{e['actor']} {e['text']}"
                            for e in t["log"]))
        self.assertTrue(any("revalidated T-2 against accepted revision 2 (was 1" in e["text"] for e in t["log"]))
        self.assertEqual(project.revision, 2)  # the accepted revision of the first task is untouched

    def test_failure_releases_ownership_and_allows_retry(self):
        project, ws = workspace([timeout_error()] + investigate_steps())
        first, second = coding(ws), coding(ws, owner="lena", title="Second change")
        ws.start("jonas", first)
        t = task(ws, first)
        self.assertEqual((t["status"], t["waiting_on"]), ("needs_input", "retry"))
        self.assertEqual(ws.state()["writers"], {})
        ws.start("lena", second)  # the file is free for someone else
        self.assertEqual(ws.state()["writers"], {"shop/pricing.py": second})
        with self.assertRaises(Conflict):
            ws.start("jonas", first)  # and the retry is checked like any other start

    def test_cancel_releases_ownership_and_applies_nothing(self):
        project, ws = workspace(investigate_steps() + investigate_steps())
        first, second = coding(ws), coding(ws, owner="lena", title="Second change")
        ws.start("jonas", first)
        ws.enqueue("lena", second)
        ws.cancel("maya", first)
        state = ws.state()
        self.assertEqual(task(ws, first)["status"], "done")
        self.assertIn("Cancelled", task(ws, first)["outcome"])
        self.assertEqual(state["writers"], {"shop/pricing.py": second})  # the queued task took over
        self.assertEqual(project.revision, 1)

    def test_new_client_request_detaches_the_old_task(self):
        project, ws = workspace(investigate_steps())
        first = coding(ws)
        ws.start("jonas", first)
        project.submit_request("Another request", 6000, 1, 600)
        t = task(ws, first)
        self.assertEqual((t["status"], t["waiting_on"]), ("needs_input", "retry"))
        self.assertEqual(ws.state()["writers"], {})


class TwoSessions(unittest.TestCase):
    def setUp(self):
        self.project = make_project(investigate_steps() + repair_steps())
        app = create_app(self.project)
        self.a, self.b = TestClient(app), TestClient(app)  # two independent sessions on one server

    def state(self, client, session, member):
        return client.get("/api/workspace/state", params={"session": session, "member": member, "view": "workspace"}).json()

    def test_shared_state_presence_and_protected_authority(self):
        maya, jonas = {"X-Demo-User": "maya"}, {"X-Demo-User": "jonas"}
        self.state(self.a, "sa", "maya")
        seen = self.state(self.b, "sb", "jonas")
        self.assertEqual(sorted(seen["online"]), ["jonas", "maya"])
        body = {"title": "Enable loyalty credit", "assignee": "jonas", "kind": "agent", "request": REQUEST,
                "threshold": "60.00", "balance": "0.01", "fee": "6.00"}
        tid = self.a.post("/api/workspace/tasks", json=body, headers=maya).json()["task_id"]
        self.assertEqual(self.state(self.b, "sb", "jonas")["tasks"][0]["id"], tid)  # B sees A's task without reload
        self.assertEqual(self.b.post("/api/workspace/tasks", json=body, headers={"X-Demo-User": "clara"}).status_code, 403)
        self.assertEqual(self.b.post(f"/api/workspace/tasks/{tid}/start", json={}, headers=jonas).status_code, 200)
        other = self.a.post("/api/workspace/tasks", json=body | {"title": "Overlap"}, headers=maya).json()["task_id"]
        blocked = self.a.post(f"/api/workspace/tasks/{other}/start", json={}, headers=maya)
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["conflict"]["existing_task"], tid)
        # The detailed checkout view shows the same run, and approvals stay with their roles.
        run = self.a.get("/api/state").json()["run"]
        self.assertEqual((run["task_id"], run["status"]), (tid, "awaiting_decision"))
        decision = {"run_id": run["id"], "evidence_id": run["decision_request"]["evidence_id"],
                    "inputs_version": self.project.inputs_version, "decision": "keep_free_delivery"}
        self.assertEqual(self.a.post("/api/client/decision", json=decision, headers={"X-Demo-Role": "pm"}).status_code, 403)
        self.assertEqual(self.a.post("/api/client/decision", json=decision, headers={"X-Demo-Role": "client"}).status_code, 200)
        run = self.a.get("/api/state").json()["run"]
        accept = {"run_id": run["id"], "candidate_hash": run["verification"]["hash"], "verification_id": run["verification"]["id"]}
        self.assertEqual(self.b.post("/api/pm/accept", json=accept, headers={"X-Demo-Role": "client"}).status_code, 403)
        self.assertEqual(self.b.post("/api/pm/accept", json=accept | {"candidate_hash": "0" * 64},
                                     headers={"X-Demo-Role": "pm"}).status_code, 409)
        self.assertEqual(self.b.post("/api/pm/accept", json=accept, headers={"X-Demo-Role": "pm"}).status_code, 200)
        final = self.state(self.a, "sa", "maya")
        self.assertEqual((final["project"]["revision"], final["tasks"][0]["status"]), (2, "done"))

    def test_client_view_request_becomes_a_task_and_pm_assign_starts_it(self):
        r = self.a.post("/api/client/request", json={"request": REQUEST, "threshold": "60.00", "balance": "0.01",
                                                    "fee": "6.00"}, headers={"X-Demo-Role": "client"})
        state = self.state(self.b, "sb", "maya")
        t = state["tasks"][0]
        self.assertEqual((t["origin"], t["assignee"], t["status"], t["run_id"]), ("client", "maya", "up_next", r.json()["run_id"]))
        self.assertEqual(self.b.post("/api/pm/assign", json={"run_id": r.json()["run_id"]}, headers={"X-Demo-Role": "pm"}).status_code, 200)
        state = self.state(self.b, "sb", "maya")
        self.assertEqual((state["tasks"][0]["waiting_on"], state["writers"]), ("client", {"shop/pricing.py": t["id"]}))


if __name__ == "__main__":
    unittest.main()
