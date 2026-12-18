"""Agent questions to the team: any time the agent is blocked, addressed to a person, capped per run.
Scripted model double from helpers, real protected verifier."""
import unittest
from unittest.mock import patch

from helpers import call, investigate_steps, make_project, repair_steps
from app.project import MAX_QUESTIONS, tool_schema
from app.workspace import Workspace

REQUEST = "Let customers spend their remaining loyalty balance at checkout."
SETTINGS = {"threshold": 6000, "balance": 1, "fee": 600}


def ask(question="May credit also pay for delivery?", options=("Goods only", "Delivery too"), **extra):
    return lambda m: call("ask_team", question=question, options=list(options), **extra)


def setup(steps, owner="jonas"):
    project = make_project(steps)
    ws = Workspace(project)
    tid = ws.create("maya", "Enable loyalty credit", "", owner, "agent", REQUEST, SETTINGS)
    return project, ws, tid


def task(ws, task_id):
    return next(t for t in ws.state()["tasks"] if t["id"] == task_id)


def ask_events(project):
    return [e for e in project.run["events"] if e["name"] == "ask_team"]


class Questions(unittest.TestCase):
    def test_schema_offers_an_optional_addressee(self):
        params = tool_schema("ask_team")["function"]["parameters"]
        self.assertIn("for", params["properties"])
        self.assertNotIn("for", params["required"])

    def test_question_during_repairing_resumes_the_same_loop(self):
        project, ws, tid = setup(investigate_steps() + [ask("Should the repair also cover zero balances?",
                                                            ("Yes", "No"))] + repair_steps())
        ws.start("jonas", tid)
        run = project.run
        self.assertEqual(run["status"], "awaiting_decision")
        project.decide(run["id"], run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
        self.assertEqual((run["status"], run["phase"], run["question"]["for"]), ("awaiting_answer", "repair", "jonas"))
        self.assertIn("ask_team", project.llm.seen_tools[5])  # offered in the repairing phase
        t = task(ws, tid)
        self.assertEqual((t["status"], t["waiting_on"], t["waiting_for"]), ("needs_input", "team", "jonas"))
        self.assertTrue(any("the agent asked Jonas: “Should the repair also cover zero balances?”" in e["text"]
                            for e in t["log"]))
        ws.answer("jonas", tid, run["question"]["id"], "Yes")
        self.assertEqual(project.run["id"], run["id"])
        self.assertEqual(run["status"], "verified")  # same run, same phase, continued to a passing verification
        self.assertIn("Answer from the team (Jonas Weber): Yes", [m.get("content") for m in run["messages"]])
        self.assertIsNone(task(ws, tid)["waiting_for"])
        project.accept(run["id"], run["verification"]["hash"], run["verification"]["id"])
        self.assertEqual((project.revision, task(ws, tid)["status"]), (2, "done"))

    def test_three_question_cap_refuses_the_fourth_and_the_run_continues(self):
        steps = ([investigate_steps()[0]] + [ask(f"Question {n}?", ("A", "B")) for n in range(1, 5)]
                 + investigate_steps()[1:])
        project, ws, tid = setup(steps)
        ws.start("jonas", tid)
        for n in range(1, MAX_QUESTIONS + 1):
            run = project.run
            self.assertEqual((run["status"], run["question"]["question"]), ("awaiting_answer", f"Question {n}?"))
            ws.answer("lena", tid, run["question"]["id"], "A")
        run = project.run
        self.assertEqual(MAX_QUESTIONS, 3)
        self.assertEqual((run["status"], run["questions_asked"], len(run["answers"])), ("awaiting_decision", 3, 3))
        fourth = ask_events(project)[-1]
        self.assertFalse(fourth["ok"])
        self.assertIn("question limit", fourth["result"]["error"])
        self.assertNotIn("ask_team", project.llm.seen_tools[4])  # no longer offered after the third question
        logged = [e["text"] for e in task(ws, tid)["log"] if "the agent asked" in e["text"]]
        self.assertEqual(len(logged), 3)  # each question is logged, also one asked right after an answer

    def test_addressee_is_validated_against_the_team(self):
        steps = [investigate_steps()[0], ask(**{"for": "ghost"}), ask(**{"for": "clara"}),
                 ask(options=("Only one",)), ask(**{"for": "lena"})]
        project, ws, tid = setup(steps)
        ws.start("jonas", tid)
        events = ask_events(project)
        self.assertEqual([e["ok"] for e in events], [False, False, False, True])
        self.assertIn("Unknown team member", events[0]["result"]["error"])
        self.assertIn("request_decision", events[1]["result"]["error"])
        self.assertIn("two to four", events[2]["result"]["error"])
        run = project.run
        self.assertEqual((run["status"], run["question"]["for"], run["questions_asked"]), ("awaiting_answer", "lena", 1))
        self.assertEqual(task(ws, tid)["waiting_for"], "lena")
        team = [m["id"] for m in run["model_input"]["team"]]
        self.assertIn("sara", team)
        self.assertNotIn("clara", team)

    def test_any_teammate_may_answer_and_is_recorded(self):
        project, ws, tid = setup([investigate_steps()[0], ask(**{"for": "lena"})] + investigate_steps()[1:])
        ws.start("jonas", tid)
        question = project.run["question"]
        ws.answer("sara", tid, question["id"], "Goods only")
        answer = project.run["answers"][0]
        self.assertEqual((answer["for"], answer["answered_by"], answer["answered_by_id"], answer["answer"]),
                         ("lena", "Sara Ilic", "sara", "Goods only"))
        self.assertEqual(project.run["status"], "awaiting_decision")
        self.assertTrue(any(e["actor"] == "Sara Ilic" and "(asked Lena Hofer)" in e["text"]
                            for e in task(ws, tid)["log"]))

    def test_not_offered_while_the_client_decision_is_pending(self):
        steps = investigate_steps()
        steps.insert(4, ask("Should we keep free delivery?", ("Keep", "Drop")))  # in place of the client's decision
        project, ws, tid = setup(steps)
        ws.start("jonas", tid)
        run = project.run
        refused = ask_events(project)[-1]
        self.assertFalse(refused["ok"])
        self.assertNotIn("ask_team", project.llm.seen_tools[4])
        self.assertIn("request_decision", project.llm.seen_tools[4])
        self.assertEqual((run["status"], run["questions_asked"]), ("awaiting_decision", 0))
        self.assertNotIn("ask_team", project._available(run))
        out = project._dispatch(run, call("ask_team", question="Keep?", options=["Yes", "No"])["tool_calls"][0])
        self.assertIn("error", out)
        self.assertIsNone(run["question"])

    def test_waiting_team_time_accumulates_over_two_questions(self):
        class Clock:
            now = 7_000_000.0

            def __call__(self):
                return self.now

        clock = Clock()
        steps = [investigate_steps()[0], ask("First?"), ask("Second?")] + investigate_steps()[1:]
        with patch("app.project.time.time", clock):
            project, ws, tid = setup(steps)
            ws.start("jonas", tid)
            clock.now += 30
            ws.answer("lena", tid, project.run["question"]["id"], "Goods only")
            self.assertEqual(project.run["question"]["question"], "Second?")
            clock.now += 20
            ws.answer("maya", tid, project.run["question"]["id"], "Goods only")
            trace = task(ws, tid)["trace"]
        self.assertEqual(project.run["status"], "awaiting_decision")
        self.assertEqual(trace["waiting_team_seconds"], 50.0)
        self.assertEqual(trace["active_seconds"], 0.0)


class Sara(unittest.TestCase):
    def test_sara_is_a_developer_and_owns_client_requests(self):
        project = make_project(investigate_steps())
        ws = Workspace(project)
        self.assertEqual(ws.members["sara"], {"id": "sara", "name": "Sara Ilic", "role": "developer",
                                              "title": "Developer"})
        body = ws.client_request("Let shoppers use store credit.", 6000, 1, 600)
        self.assertEqual(task(ws, body["task_id"])["assignee"], "sara")
        self.assertEqual(project.run["task"]["assignee"], "sara")

    def test_falls_back_to_the_pm_when_the_owner_is_not_on_the_team(self):
        ws = Workspace(make_project(investigate_steps()))
        ws.checkout_owner = "nobody"
        body = ws.client_request("Let shoppers use store credit.", 6000, 1, 600)
        self.assertEqual(task(ws, body["task_id"])["assignee"], "maya")

    def test_question_defaults_to_the_client_request_owner(self):
        project = make_project([investigate_steps()[0], ask()])
        ws = Workspace(project)
        body = ws.client_request("Let shoppers use store credit.", 6000, 1, 600)
        ws.start("maya", body["task_id"])
        t = task(ws, body["task_id"])
        self.assertEqual((t["waiting_on"], t["waiting_for"]), ("team", "sara"))
        self.assertTrue(any("the agent asked Sara: “May credit also pay for delivery?”" in e["text"] for e in t["log"]))


if __name__ == "__main__":
    unittest.main()
