"""Claims 6–8: client decisions, PM acceptance, and question binding."""
import unittest

from fastapi.testclient import TestClient

from harness import REQUEST, app_for, coding, investigate_steps, repair_steps, task_of, workspace
from helpers import PROMISE, call, last_tool
from app.project import ActionError


def _decision(project, run):
    return {
        "run_id": run["id"],
        "evidence_id": run["decision_request"]["evidence_id"],
        "inputs_version": project.inputs_version,
        "decision": "keep_free_delivery",
    }


def _accept(run):
    return {
        "run_id": run["id"],
        "candidate_hash": run["verification"]["hash"],
        "verification_id": run["verification"]["id"],
    }


class Roles(unittest.TestCase):
    def test_developer_cannot_approve_and_client_cannot_accept(self):
        project, app, ws = app_for(investigate_steps() + repair_steps())
        client = TestClient(app)
        task_id = coding(ws)
        ws.start("jonas", task_id)
        run = project.run
        self.assertEqual(run["status"], "awaiting_decision")
        decision = _decision(project, run)
        for role in ("developer", "pm", ""):
            headers = {"X-Demo-Role": role} if role else {}
            response = client.post("/api/client/decision", json=decision, headers=headers)
            self.assertEqual(response.status_code, 403, role)
        self.assertEqual(project.run["status"], "awaiting_decision")
        self.assertIsNone(project.run["approval"])
        allowed = client.post("/api/client/decision", json=decision, headers={"X-Demo-Role": "client"})
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(project.run["approval"]["decision"], "Keep free delivery")

        run = project.run
        accept = _accept(run)
        for role in ("client", "developer", ""):
            headers = {"X-Demo-Role": role} if role else {}
            response = client.post("/api/pm/accept", json=accept, headers=headers)
            self.assertEqual(response.status_code, 403, role)
        self.assertEqual(project.revision, 1)
        self.assertEqual(project.run["status"], "verified")
        mismatched = client.post("/api/pm/accept", json=dict(accept, candidate_hash="0" * 64),
                                 headers={"X-Demo-Role": "pm"})
        self.assertEqual(mismatched.status_code, 409)
        self.assertEqual(project.revision, 1)
        accepted = client.post("/api/pm/accept", json=accept, headers={"X-Demo-Role": "pm"})
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(project.revision, 2)
        stored = project.public_state()["accepted_hash"]
        again = client.post("/api/pm/accept", json=accept, headers={"X-Demo-Role": "pm"})
        self.assertEqual(again.status_code, 409)
        self.assertEqual(project.revision, 2)
        self.assertEqual(len(project.history), 1)
        self.assertEqual(project.public_state()["accepted_hash"], stored)
        self.assertEqual(task_of(ws, task_id)["status"], "done")


class Questions(unittest.TestCase):
    def test_answer_stays_on_the_task_and_run_that_asked(self):
        seen = {}

        def after_answer(messages):
            seen["text"] = messages[-1]["content"]
            return call("write_candidate", base_revision=last_tool(messages, "revision"), rationale="Use the answer.",
                        replacements=[{"target": "credit", "expression": "min(balance, subtotal)"}])

        steps = [
            lambda _messages: call("read_project"),
            lambda _messages: call("propose_check", promise_quote=PROMISE, comparison="after.total <= before.total",
                                   explanation="The bill with credit must not exceed the bill without it.",
                                   scan_variable="subtotal"),
            lambda _messages: call("ask_team", question="May credit also pay for delivery?",
                                   options=["Goods only", "Delivery too"]),
            after_answer,
        ]
        project, ws = workspace(steps)
        owner = coding(ws, notes="Ask whether credit may pay for delivery.")
        other = coding(ws, owner="lena", title="A second coding task", notes="Ask the team before editing.")
        ws.start("jonas", owner)
        question = project.run["question"]
        run_id = project.run["id"]
        self.assertEqual(project.run["task_id"], owner)
        self.assertEqual(task_of(ws, owner)["question"]["id"], question["id"])
        self.assertIsNone(task_of(ws, other)["question"])
        self.assertIsNone(project.run["candidate"])
        with self.assertRaises(ActionError) as caught:
            ws.answer("lena", other, question["id"], "Goods only")
        self.assertEqual(caught.exception.status, 409)
        with self.assertRaises(ActionError):
            ws.answer("clara", owner, question["id"], "Goods only")
        with self.assertRaises(ActionError):
            ws.answer("lena", owner, "q_wrong", "Goods only")
        self.assertEqual(project.run["id"], run_id)
        self.assertEqual(project.run["status"], "awaiting_answer")
        self.assertEqual(project.run["answers"], [])

        ws.answer("lena", owner, question["id"], "Goods only")
        self.assertEqual(project.run["id"], run_id)
        self.assertEqual(len(project.run["answers"]), 1)
        self.assertEqual(project.run["answers"][0]["id"], question["id"])
        self.assertEqual(project.run["answers"][0]["question"], "May credit also pay for delivery?")
        self.assertIn("Goods only", seen["text"])
        self.assertIn("Lena Hofer", seen["text"])
        self.assertEqual(project.run["candidate"]["expressions"]["credit"], "min(balance, subtotal)")
        self.assertIsNone(task_of(ws, owner)["question"])
        self.assertIsNone(task_of(ws, other)["question"])
        calls = project.run["metrics"]["model_calls"]
        with self.assertRaises(ActionError):
            ws.answer("lena", owner, question["id"], "Goods only again")
        self.assertEqual(project.run["metrics"]["model_calls"], calls)
        self.assertEqual(len(project.run["answers"]), 1)
        self.assertEqual(project.run["request"], REQUEST)


if __name__ == "__main__":
    unittest.main()
