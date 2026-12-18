"""Workspace: tasks, presence, real run synchronisation, file-level coordination and authority.
The model is the scripted test double from helpers; the verifier is the real protected one."""
import threading
import unittest

from fastapi.testclient import TestClient

from helpers import call, investigate_steps, last_tool, make_project, repair_steps, timeout_error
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
        self.assertEqual((t["trace"]["cost_usd"], t["trace"]["cost_status"]), (None, "unavailable"))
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
        self.assertEqual((trace["tokens_in"], trace["tokens_out"], trace["estimate_usd"]), (5000, 1000, None))
        self.assertEqual(trace["cost_status"], "unavailable")  # tokens alone are never turned into a billed cost
        project.llm.pricing = (2.0, 10.0)
        trace = task(ws, tid)["trace"]
        self.assertEqual(trace["estimate_usd"], round((5000 * 2 + 1000 * 10) / 1e6, 4))
        self.assertIsNone(trace["cost_usd"])  # an estimate stays an estimate

    def provider(self, project, replies):
        real, replies = project.llm.complete, list(replies)

        def complete(messages, tools):
            project.llm.last_usage = replies.pop(0)
            return real(messages, tools)
        project.llm.complete = complete

    def test_actual_cost_sums_integer_ticks_per_distinct_response(self):
        project, ws = workspace(investigate_steps())
        u = lambda i, ticks: {"input": 100, "output": 10, "id": f"resp_{i}", "cost_ticks": ticks}  # noqa: E731
        self.provider(project, [u(1, 14840000), u(2, 3333333333), u(3, 1), u(4, 6666666667), u(5, 0)])
        tid = coding(ws)
        ws.start("jonas", tid)
        trace = task(ws, tid)["trace"]
        self.assertEqual(trace["cost_ticks"], 14840000 + 3333333333 + 1 + 6666666667)
        self.assertEqual((trace["cost_status"], trace["cost_calls"], trace["model_calls"]), ("reported", 5, 5))
        self.assertEqual(trace["cost_usd"], round(10014840001 / 10_000_000_000, 6))

    def test_repeated_response_is_not_counted_twice(self):
        project, ws = workspace(investigate_steps())
        u = lambda i: {"input": 100, "output": 10, "id": f"resp_{i}", "cost_ticks": 1000}  # noqa: E731
        self.provider(project, [u(1), u(2), u(2), u(3), u(4)])
        tid = coding(ws)
        ws.start("jonas", tid)
        trace = task(ws, tid)["trace"]
        self.assertEqual((trace["cost_ticks"], trace["model_calls"], trace["tokens_in"]), (4000, 4, 400))

    def test_missing_cost_on_some_responses_is_labelled_partial(self):
        project, ws = workspace(investigate_steps())
        u = lambda i, ticks: {"input": 100, "output": 10, "id": f"resp_{i}", "cost_ticks": ticks}  # noqa: E731
        self.provider(project, [u(1, 500), u(2, None), u(3, 500), None, u(5, 500)])
        tid = coding(ws)
        ws.start("jonas", tid)
        trace = task(ws, tid)["trace"]
        self.assertEqual((trace["cost_status"], trace["cost_ticks"], trace["cost_calls"]), ("partial", 1500, 3))
        self.assertIsNone(trace["tokens_in"])  # one response reported no usage at all

    def test_usage_parser_reads_provider_ticks(self):
        from app.llm import ChatClient
        usage = ChatClient._usage({"id": "resp_x", "usage": {"input_tokens": 1258, "output_tokens": 116,
                                                              "cost_in_usd_ticks": 14840000}})
        self.assertEqual(usage, {"input": 1258, "output": 116, "id": "resp_x", "cost_ticks": 14840000})
        self.assertIsNone(ChatClient._usage({"usage": {"input_tokens": 1, "output_tokens": 1,
                                                        "cost_in_usd_ticks": 0.5}})["cost_ticks"])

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

    def test_question_tool_is_offered_but_never_forced(self):
        project, ws = workspace(investigate_steps())
        tid = coding(ws)  # no notes: the model may still ask, and here it chooses not to
        ws.start("jonas", tid)
        self.assertIn("ask_team", project.llm.seen_tools[1])
        self.assertIn("ask_team", project.llm.seen_tools[3])  # still offered after code is written, if blocked
        self.assertNotIn("ask_team", project.llm.seen_tools[4])  # not in place of the client's decision
        self.assertEqual(project.run["answers"], [])
        self.assertEqual(task(ws, tid)["waiting_on"], "client")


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

    def test_queued_task_that_needs_no_change_is_reported_from_evidence(self):
        again = investigate_steps()[:4] + [repair_steps()[2]]
        again[2] = lambda m: call("write_candidate", base_revision=2, rationale="Already in place.", replacements=[
            {"target": "credit", "expression": "min(balance, subtotal)"}])
        project, ws = workspace(investigate_steps() + repair_steps() + again)
        first, second = coding(ws), coding(ws, owner="lena", title="Keep free delivery after redeeming")
        ws.start("jonas", first)
        ws.enqueue("lena", second)
        run = project.run
        project.decide(run["id"], run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
        self.assertFalse(task(ws, first)["trace"]["no_change"])
        project.accept(run["id"], run["verification"]["hash"], run["verification"]["id"])
        t = task(ws, second)
        self.assertEqual((t["status"], t["waiting_on"], t["base_revision"]), ("needs_input", "pm", 2))
        self.assertTrue(t["trace"]["no_change"])
        self.assertEqual(t["trace"]["files_changed"], [])
        self.assertEqual(t["trace"]["verified_hash"], ws.project.public_state()["accepted_hash"])
        self.assertFalse(task(ws, first)["no_change"])  # the first task did change the file


class ClientRequestsNeverReplaceActiveWork(unittest.TestCase):
    """A new request from the client view is kept as its own pending task while other work is active."""

    def setUp(self):
        steps = investigate_steps()
        steps[2:3] = [lambda m: call("ask_team", question="Goods only?", options=["Yes", "No"]), steps[2]]
        self.gate = threading.Event()
        first = steps[0]

        def slow_first(messages):  # lets a test observe the run while the agent is genuinely mid-call
            self.reached.set()
            self.gate.wait(5)
            return first(messages)
        self.reached = threading.Event()
        steps[0] = slow_first
        self.project = make_project(steps + repair_steps())
        app = create_app(self.project)
        self.ws, self.http = app.state.workspace, TestClient(app)
        self.tid = coding(self.ws)

    def snapshot(self):
        run = self.project.run
        return (self.tid, run["id"], run["status"], self.project.revision, self.project.inputs_version,
                run["question"] and run["question"]["id"], sorted(run["evidence"]), run["approval"] and dict(run["approval"]),
                run["verification"] and dict(run["verification"]), dict(self.ws.writers))

    def new_request(self, text="Also show the credit on the receipt"):
        before = self.snapshot()
        r = self.http.post("/api/client/request", json={"request": text, "threshold": "50.00", "balance": "3.00",
                                                       "fee": "4.00"}, headers={"X-Demo-Role": "client"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["pending"])
        self.assertIsNone(body["run_id"])
        self.assertEqual(self.snapshot(), before)  # task, run, revision, question, evidence, approvals: unchanged
        new = task(self.ws, body["task_id"])
        self.assertEqual((new["status"], new["origin"], new["run_id"], new["settings"]["threshold"]),
                         ("up_next", "client", None, 5000))
        with self.assertRaises(ActionError) as ctx:  # and the lower layer refuses a replacement outright
            self.project.submit_request(text, 5000, 300, 400)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.http.post("/api/reset", headers={"X-Demo-Role": "pm"}).status_code, 409)
        self.assertEqual(self.snapshot(), before)
        return body["task_id"]

    def advance_to(self, status):
        self.gate.set()
        self.ws.start("jonas", self.tid)
        if status == "awaiting_answer":
            return
        self.ws.answer("lena", self.tid, self.project.run["question"]["id"], "Yes")
        if status == "awaiting_decision":
            return
        run = self.project.run
        self.project.decide(run["id"], run["decision_request"]["evidence_id"], self.project.inputs_version,
                            "keep_free_delivery")

    def test_during_active_agent_execution(self):
        self.project.background = True
        self.ws.start("jonas", self.tid)
        self.assertTrue(self.reached.wait(5))
        self.assertEqual(self.project.run["status"], "testing")
        self.new_request()
        self.gate.set()

    def test_while_waiting_for_a_developer_answer(self):
        self.advance_to("awaiting_answer")
        self.assertEqual(self.project.run["status"], "awaiting_answer")
        self.new_request()
        self.ws.answer("lena", self.tid, self.project.run["question"]["id"], "Yes")  # the question is still answerable
        self.assertEqual(self.project.run["status"], "awaiting_decision")

    def test_while_waiting_for_client_approval(self):
        self.advance_to("awaiting_decision")
        self.new_request()
        run = self.project.run  # the original approval still works against the original evidence and inputs
        self.project.decide(run["id"], run["decision_request"]["evidence_id"], self.project.inputs_version,
                            "keep_free_delivery")
        self.assertEqual(run["status"], "verified")

    def test_while_verified_and_waiting_for_pm_acceptance(self):
        self.advance_to("verified")
        self.assertEqual(self.project.run["status"], "verified")
        self.new_request()
        run = self.project.run
        self.project.accept(run["id"], run["verification"]["hash"], run["verification"]["id"])
        self.assertEqual(self.project.revision, 2)

    def test_with_a_queued_conflicting_task(self):
        self.advance_to("awaiting_decision")
        queued = coding(self.ws, owner="lena", title="Second change")
        self.ws.enqueue("lena", queued)
        new = self.new_request()
        self.assertEqual(self.ws.queue, [queued])  # the queue order is untouched and the new request is not in it
        with self.assertRaises(Conflict):
            self.ws.start("maya", new)

    def test_client_may_revise_only_their_own_unstarted_request(self):
        send = lambda text: self.http.post("/api/client/request", json={  # noqa: E731
            "request": text, "threshold": "60.00", "balance": "0.01", "fee": "6.00"}, headers={"X-Demo-Role": "client"}).json()
        a = send("First wording")
        b = send("Second wording")
        self.assertEqual((a["pending"], b["pending"], a["task_id"]), (False, False, b["task_id"]))
        self.assertEqual(task(self.ws, b["task_id"])["request"], "Second wording")
        self.assertEqual(len(self.ws.state()["tasks"]), 2)  # the team's own task plus one client task, not three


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
        self.assertEqual((t["origin"], t["assignee"], t["status"], t["run_id"]), ("client", "sara", "up_next", r.json()["run_id"]))
        self.assertEqual(self.b.post("/api/pm/assign", json={"run_id": r.json()["run_id"]}, headers={"X-Demo-Role": "pm"}).status_code, 200)
        state = self.state(self.b, "sb", "maya")
        self.assertEqual((state["tasks"][0]["waiting_on"], state["writers"]), ("client", {"shop/pricing.py": t["id"]}))


if __name__ == "__main__":
    unittest.main()
