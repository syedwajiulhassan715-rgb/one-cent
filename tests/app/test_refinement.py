"""Task intent reaching the model, verified figures for the client, no-change completion, cost honesty.
Scripted model double, real protected verifier."""
import json
import unittest

from fastapi.testclient import TestClient

from helpers import call, investigate_steps, last_tool, make_project, repair_steps
from app.llm import LLMError
from app.project import ActionError, SUPPORTED_SCOPE
from app.server import create_app
from app.workspace import Workspace

DEFAULT_TEXT = "Let customers spend their remaining loyalty balance at checkout"
SETTINGS = {"threshold": 6000, "balance": 1, "fee": 600}
NO_CHANGE = investigate_steps()[:2] + [
    lambda m: call("write_candidate", base_revision=2, rationale="Already in place.",
                   replacements=[{"target": "credit", "expression": "min(balance, subtotal)"}]),
    investigate_steps()[3], repair_steps()[2]]
STOP = [lambda m: call("read_project"), lambda m: {"role": "assistant", "content": "STOP: not supported here."}]


def setup(steps):
    project = make_project(steps)
    return project, Workspace(project)


def task(ws, task_id):
    return next(t for t in ws.state()["tasks"] if t["id"] == task_id)


def handed_to_model(project):
    """The read_project tool result exactly as it sits in the conversation sent to the model."""
    return next(json.loads(m["content"]) for m in project.run["messages"] if m["role"] == "tool")


def finish(project, ws):
    run = project.run
    project.decide(run["id"], run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
    project.accept(run["id"], run["verification"]["hash"], run["verification"]["id"])
    ws.state()


class TaskIntent(unittest.TestCase):
    def test_each_task_hands_its_own_fields_to_the_model(self):
        project, ws = setup(investigate_steps() + repair_steps() + NO_CHANGE)
        a = ws.create("maya", "Redeem remaining credit", "First description", "jonas", "agent",
                      "Allow customers to redeem remaining loyalty credit.", SETTINGS, "Instruction A")
        b = ws.create("maya", "Keep free delivery", "Second description", "lena", "agent",
                      "Qualifying customers keep free delivery after redeeming.", SETTINGS, "Instruction B")
        ws.start("jonas", a)
        first = handed_to_model(project)
        self.assertEqual(first["task"], {
            "id": a, "title": "Redeem remaining credit", "description": "First description",
            "client_request": "Allow customers to redeem remaining loyalty credit.",
            "team_instructions": "Instruction A", "created_from": "team task"})
        self.assertEqual(first["supported_scope"], SUPPORTED_SCOPE)
        self.assertEqual(first["accepted_revision"]["number"], 1)
        self.assertEqual(first["previous_decisions"], [])
        self.assertEqual(task(ws, a)["trace"]["model_input"]["task"], first["task"])  # the audit copy is the same data
        ws.enqueue("lena", b)
        finish(project, ws)  # accepting A releases the file and starts B from the queue
        second = handed_to_model(project)
        self.assertEqual((second["task"]["id"], second["task"]["title"], second["task"]["description"],
                          second["task"]["client_request"], second["task"]["team_instructions"]),
                         (b, "Keep free delivery", "Second description",
                          "Qualifying customers keep free delivery after redeeming.", "Instruction B"))
        for foreign in ("Redeem remaining credit", "First description", "Instruction A"):
            self.assertNotIn(foreign, json.dumps(second["task"]))

    def test_no_default_request_can_stand_in_for_a_task(self):
        project, ws = setup(investigate_steps())
        with self.assertRaises(ActionError) as ctx:  # a coding task without its own request is refused outright
            ws.create("maya", "Round loyalty credit to 5 cents", "", "lena", "agent", "", SETTINGS)
        self.assertEqual(ctx.exception.status, 400)
        tid = ws.create("maya", "Round loyalty credit to 5 cents", "", "lena", "agent",
                        "Round the redeemed credit down to a multiple of 5 cents.", SETTINGS,
                        "Do not enable full redemption.")
        ws.start("lena", tid)
        text = json.dumps(handed_to_model(project))
        self.assertIn("Round the redeemed credit down to a multiple of 5 cents.", text)
        self.assertIn("Do not enable full redemption.", text)
        self.assertNotIn(DEFAULT_TEXT, text)
        self.assertNotIn(DEFAULT_TEXT, json.dumps(project.run["messages"]))

    def test_workspace_form_ships_no_prefilled_request(self):
        html = (make_project([]) and open("app/static/workspace.html", encoding="utf-8").read())
        self.assertNotIn(DEFAULT_TEXT + ", even a single cent. Keep our existing delivery rules unless I approve a change.</textarea>", html)

    def test_declined_task_is_not_resolved_and_cannot_be_closed(self):
        for title, request in (("Round loyalty credit to 5 cents", "Round redeemed credit to 5 cents."),
                               ("Translate confirmation emails", "Translate our order emails into French.")):
            with self.subTest(title):
                project, ws = setup(STOP)
                tid = ws.create("maya", title, "", "jonas", "agent", request, SETTINGS)
                ws.start("jonas", tid)
                t = task(ws, tid)
                self.assertEqual((t["status"], t["waiting_on"], t["declined"], t["no_change"]),
                                 ("needs_input", "retry", True, False))
                self.assertEqual(t["blocker"], "not supported here.")
                self.assertEqual(t["trace"]["files_changed"], [])
                with self.assertRaises(ActionError):
                    ws.close_no_change("maya", tid)  # unchanged source alone never counts as resolved
                self.assertEqual((task(ws, tid)["status"], project.revision), ("needs_input", 1))
                self.assertEqual(ws.state()["writers"], {})

    def test_queued_task_is_told_its_assumptions_changed(self):
        project, ws = setup(investigate_steps() + repair_steps() + NO_CHANGE)
        a = ws.create("maya", "A", "", "jonas", "agent", "Allow redeeming credit.", SETTINGS)
        b = ws.create("maya", "B", "", "lena", "agent", "Keep free delivery after redeeming.", SETTINGS)
        ws.start("jonas", a)
        ws.enqueue("lena", b)
        finish(project, ws)
        given = handed_to_model(project)
        self.assertEqual(given["task"]["id"], b)
        self.assertEqual({k: given["accepted_revision"][k] for k in ("number", "number_when_task_was_queued",
                                                                     "changed_while_task_was_queued")},
                         {"number": 2, "number_when_task_was_queued": 1, "changed_while_task_was_queued": True})
        self.assertEqual([(d["revision"], d["client_request"], d["client_decision"]) for d in given["previous_decisions"]],
                         [(2, "Allow redeeming credit.", "Keep free delivery")])
        self.assertIn("delivery_basis = subtotal\n", given["pricing_source"]["text"])  # it reads the new accepted code

    def test_client_view_request_also_carries_its_task(self):
        project = make_project(investigate_steps())
        http = TestClient(create_app(project))
        r = http.post("/api/client/request", json={"request": "Let shoppers use store credit.", "threshold": "60.00",
                                                  "balance": "0.01", "fee": "6.00"}, headers={"X-Demo-Role": "client"}).json()
        http.post("/api/pm/assign", json={"run_id": r["run_id"]}, headers={"X-Demo-Role": "pm"})
        given = handed_to_model(project)
        self.assertEqual((given["task"]["id"], given["task"]["client_request"], given["task"]["created_from"]),
                         (r["task_id"], "Let shoppers use store credit.", "client view"))


class VerifiedFiguresForTheClient(unittest.TestCase):
    WRONG = "On a €45.00 order, €0.01 of credit adds the fee, so the customer pays €49.94 instead of €44.99."

    def run_with(self, proposal, unchanged="Everything else stays as it is."):
        steps = investigate_steps()
        steps[4] = lambda m: call("request_decision", evidence_id=last_tool(m, "evidence_id"),
                                  proposed_policy_change=proposal, unchanged=unchanged)
        steps.append(lambda m: call("request_decision", evidence_id=last_tool(m, "evidence_id"),
                                    proposed_policy_change="Decide free delivery on the goods total before credit.",
                                    unchanged="Credit still comes off the goods price."))
        project = make_project(steps)
        run_id = project.submit_request("Use loyalty points", 4500, 1250, 495)
        project.assign(run_id)
        return project

    def test_wrong_figures_from_the_model_never_reach_the_client(self):
        project = self.run_with(self.WRONG)
        run = project.public_state()["run"]
        refused = [e for e in run["events"] if e["name"] == "request_decision" and not e["ok"]]
        self.assertEqual(len(refused), 1)
        self.assertIn("contains figures", refused[0]["result"]["error"])
        self.assertEqual(refused[0]["args"]["proposed_policy_change"], self.WRONG)  # kept in the technical audit trail
        d = run["decision_request"]
        self.assertEqual(run["status"], "awaiting_decision")
        self.assertEqual(d["proposed_policy_change"], "Decide free delivery on the goods total before credit.")
        self.assertNotRegex(d["proposed_policy_change"] + d["unchanged"], r"\d|€")

    def test_the_client_evidence_is_the_verifier_output(self):
        project = self.run_with("Decide free delivery on the goods total before credit.")
        run = project.public_state()["run"]
        summary, result = run["decision_request"]["evidence_summary"], run["evidence"][run["first_failure_id"]]["result"]
        self.assertEqual(summary["example"], result["first_increase"] or result["first_policy_failure"])
        self.assertEqual(summary["example"]["after"], {"subtotal": 4500, "credit": 1250, "shipping": 495, "total": 3745})
        self.assertEqual(summary["example"]["before"]["total"], 4500)
        self.assertEqual((summary["increases"], summary["delivery_failures"], summary["scanned"]), (0, 1250, 10000))
        self.assertEqual(summary["settings"]["balance"], 1250)

    def test_spelled_out_money_is_refused_too(self):
        for text in ("Using one cent of credit costs six euros more.", "About 5% of orders are affected.",
                     "Customers pay EUR more."):
            with self.subTest(text):
                run = self.run_with(text).public_state()["run"]
                self.assertEqual(len([e for e in run["events"] if e["name"] == "request_decision" and not e["ok"]]), 1)
        run = self.run_with("Fine in words.", unchanged="The threshold stays 60.").public_state()["run"]
        self.assertEqual(len([e for e in run["events"] if e["name"] == "request_decision" and not e["ok"]]), 1)

    def test_page_renders_figures_from_the_summary_only(self):
        js = open("app/static/app.js", encoding="utf-8").read()
        box = js[js.index("function decisionBox"):js.index("function renderHero")]
        self.assertIn("verifiedLine(d.evidence_summary)", box)
        self.assertIn("written by the AI model", box)


class NoChangeCompletion(unittest.TestCase):
    def setUp(self):
        self.project, self.ws = setup(investigate_steps() + repair_steps() + NO_CHANGE + investigate_steps())
        self.a = self.ws.create("maya", "A", "", "jonas", "agent", "Allow redeeming credit.", SETTINGS)
        self.b = self.ws.create("maya", "B", "", "lena", "agent", "Keep free delivery after redeeming.", SETTINGS)
        self.c = self.ws.create("maya", "C", "", "lena", "agent", "A third change.", SETTINGS)
        self.ws.start("jonas", self.a)
        self.ws.enqueue("lena", self.b)
        finish(self.project, self.ws)
        self.accepted = self.project.public_state()["accepted_hash"]

    def test_close_keeps_the_revision_and_everything_recorded(self):
        project, ws = self.project, self.ws
        t = task(ws, self.b)
        self.assertEqual((t["status"], t["waiting_on"], t["no_change"]), ("needs_input", "pm", True))
        run = project.run
        with self.assertRaises(ActionError) as ctx:  # accepting would mint a pointless revision, so it is refused
            project.accept(run["id"], run["verification"]["hash"], run["verification"]["id"])
        self.assertEqual((ctx.exception.status, project.revision), (409, 2))
        for who in ("jonas", "clara"):
            with self.assertRaises(ActionError) as ctx:
                ws.close_no_change(who, self.b)
            self.assertEqual(ctx.exception.status, 403)
        ws.enqueue("lena", self.c)
        history = len(project.history)
        ws.close_no_change("maya", self.b)
        state = project.public_state()
        self.assertEqual((state["revision"], state["accepted_hash"], len(project.history)), (2, self.accepted, history))
        t = task(ws, self.b)
        self.assertEqual((t["status"], t["no_change"]), ("done", True))
        self.assertIn("no source change", t["outcome"])
        self.assertEqual((t["trace"]["verification"], t["trace"]["files_changed"], t["trace"]["model_calls"]),
                         ("passed", [], 5))
        self.assertTrue(t["run_id"] and t["log"])
        # the reservation was released and the next queued task was revalidated and started
        self.assertEqual(ws.state()["writers"].get("shop/pricing.py"), self.c if task(ws, self.c)["run_status"] in
                         ("testing", "awaiting_decision", "verified") else None)
        self.assertTrue(any("revalidated T-3 against accepted revision 2" in e["text"] for e in task(ws, self.c)["log"]))
        self.assertEqual(task(ws, self.c)["base_revision"], 2)

    def test_agent_can_declare_no_change_and_the_claim_is_recorded_separately(self):
        t = task(self.ws, self.b)  # this double restaged the same expression: that is not a declaration
        self.assertEqual((t["no_change"], t["trace"]["agent_declared_no_change"]), (True, False))
        declared = list(NO_CHANGE)
        declared[2] = lambda m: call("write_candidate", base_revision=2, replacements=[],
                                     rationale="The accepted code already keeps free delivery.")
        project, ws = setup(investigate_steps() + repair_steps() + declared)
        a = ws.create("maya", "A", "", "jonas", "agent", "Allow redeeming credit.", SETTINGS)
        b = ws.create("maya", "B", "", "lena", "agent", "Keep free delivery after redeeming.", SETTINGS)
        ws.start("jonas", a)
        ws.enqueue("lena", b)
        finish(project, ws)
        t = task(ws, b)
        self.assertEqual((t["waiting_on"], t["no_change"], t["trace"]["agent_declared_no_change"],
                          t["trace"]["verification"]), ("pm", True, True, "passed"))
        self.assertEqual(t["trace"]["rationale"], "The accepted code already keeps free delivery.")
        ws.close_no_change("maya", b)
        self.assertEqual((project.revision, task(ws, b)["status"]), (2, "done"))

    def test_a_run_that_changes_the_source_cannot_be_closed(self):
        project = make_project(investigate_steps() + repair_steps())
        ws = Workspace(project)
        tid = ws.create("maya", "A", "", "jonas", "agent", "Allow redeeming credit.", SETTINGS)
        ws.start("jonas", tid)
        run = project.run
        with self.assertRaises(ActionError):
            ws.close_no_change("maya", tid)  # still waiting for the client
        project.decide(run["id"], run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
        with self.assertRaises(ActionError) as ctx:
            ws.close_no_change("maya", tid)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual((project.run["status"], project.revision), ("verified", 1))

    def test_http_close_is_for_the_project_manager_only(self):
        http = TestClient(create_app(self.project))
        run_id = self.project.run["id"]
        self.assertEqual(http.post("/api/pm/close", json={"run_id": run_id}, headers={"X-Demo-Role": "client"}).status_code, 403)
        self.assertEqual(http.post("/api/pm/close", json={"run_id": run_id}, headers={"X-Demo-Role": "pm"}).status_code, 200)
        self.assertEqual((self.project.run["status"], self.project.revision), ("closed", 2))


class CheckSelfTest(unittest.TestCase):
    def test_over_strict_check_is_rejected_before_it_can_be_frozen(self):
        """Seen live: a check demanding the bill fall by the whole balance fails wherever the basket is smaller."""
        for comparison in ("before.total - after.total == balance", "after.total + balance == before.total"):
            with self.subTest(comparison):
                steps = investigate_steps(comparison=comparison)
                project = make_project(steps[:2])
                project.assign(project.submit_request("Use loyalty points", 4500, 1250, 495))
                event = [e for e in project.run["events"] if e["name"] == "propose_check"][0]
                self.assertFalse(event["ok"])
                self.assertIn("basket is smaller", event["result"]["error"])
                self.assertIsNone(project.run["check"])
        for comparison in ("after.total <= before.total", "before.total - after.total == after.credit"):
            with self.subTest(comparison):
                project = make_project(investigate_steps(comparison=comparison)[:2])
                project.assign(project.submit_request("Use loyalty points", 4500, 1250, 495))
                self.assertEqual(project.run["check"]["comparison"], comparison)


class CostHonesty(unittest.TestCase):
    def test_requests_without_a_response_are_reported_as_unknown_billing(self):
        steps = investigate_steps()

        def dropped(messages):
            project.llm.uncertain_attempts = getattr(project.llm, "uncertain_attempts", 0) + 4
            raise LLMError("network error after 4 attempts: ConnectError")
        steps[2] = dropped
        project = make_project(steps)
        real, n = project.llm.complete, [0]

        def complete(messages, tools):
            n[0] += 1
            project.llm.last_usage = {"input": 10, "output": 1, "id": f"r{n[0]}", "cost_ticks": 1000}
            return real(messages, tools)
        project.llm.complete = complete
        ws = Workspace(project)
        tid = ws.create("maya", "A", "", "jonas", "agent", "Allow redeeming credit.", SETTINGS)
        ws.start("jonas", tid)
        trace = task(ws, tid)["trace"]
        self.assertEqual((trace["cost_ticks"], trace["cost_calls"], trace["uncertain_requests"]), (2000, 2, 4))
        self.assertFalse(trace["billing_reconciled"])
        self.assertEqual(task(ws, tid)["waiting_on"], "retry")

    def test_cost_is_never_called_reconciled(self):
        project, ws = setup(investigate_steps())
        tid = ws.create("maya", "A", "", "jonas", "agent", "Allow redeeming credit.", SETTINGS)
        ws.start("jonas", tid)
        self.assertFalse(task(ws, tid)["trace"]["billing_reconciled"])
        self.assertEqual(task(ws, tid)["trace"]["uncertain_requests"], 0)


if __name__ == "__main__":
    unittest.main()
