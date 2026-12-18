"""Claim 9 at c2617cf: record what a new client request does to active work.

These assertions describe the reviewed commit. They are not the desired end state.
"""
import unittest

from fastapi.testclient import TestClient

from harness import PRICING, REQUEST, app_for, coding, holding_steps, rhs, task_of
from helpers import PROMISE, call, last_tool
from app.project import ActionError


def _paused_with_candidate():
    def propose(_messages):
        return call("propose_check", promise_quote=PROMISE, comparison="after.total <= before.total",
                    explanation="The bill with credit must not exceed the bill without it.",
                    scan_variable="subtotal")

    def write_credit(messages):
        return call("write_candidate", base_revision=last_tool(messages, "revision"), rationale="Apply credit.",
                    replacements=[{"target": "credit", "expression": "min(balance, subtotal)"}])

    def ask(_messages):
        return call("ask_team", question="Ship this candidate?", options=["Yes", "No"])

    return [lambda _messages: call("read_project"), propose, write_credit, ask]


def _client_request(client, text):
    return client.post("/api/client/request", json={
        "request": text, "threshold": "60.00", "balance": "0.01", "fee": "6.00",
    }, headers={"X-Demo-Role": "client"})


class ActiveWork(unittest.TestCase):
    def test_new_client_request_discards_the_active_run(self):
        project, app, ws = app_for(_paused_with_candidate())
        client = TestClient(app)
        task_id = coding(ws, notes="Ask the team before shipping the candidate.")
        ws.start("jonas", task_id)
        run = project.run
        old_id = run["id"]
        question_id = run["question"]["id"]
        self.assertEqual(rhs(run["candidate"]["source"], "credit"), "min(balance, subtotal)")
        accepted_hash = project.public_state()["accepted_hash"]
        self.assertTrue(project.staged_path.exists())
        self.assertEqual(ws.state()["writers"], {PRICING: task_id})

        response = _client_request(client, "Price a different basket and keep the current coding work.")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertNotEqual(body["run_id"], old_id)
        self.assertEqual(project.run["id"], body["run_id"])
        self.assertEqual(project.run["status"], "requested")
        self.assertNotEqual(project.run["task_id"], task_id)
        current = task_of(ws, task_id)
        self.assertEqual((current["status"], current["waiting_on"], current["run_status"]),
                         ("needs_input", "retry", "replaced"))
        self.assertIn("replaced by a newer request", current["blocker"])
        self.assertTrue(any("lost its run to a newer request" in entry["text"] for entry in current["log"]))
        self.assertTrue(any("a new client request replaced the run" in entry["text"] for entry in current["log"]))
        self.assertIsNone(current["question"])
        self.assertEqual(ws.state()["writers"], {})
        self.assertFalse(project.staged_path.exists())
        self.assertEqual(project.revision, 1)
        self.assertEqual(project.public_state()["accepted_hash"], accepted_hash)
        self.assertEqual(rhs(project._read(project.accepted_path), "credit"), "0")
        self.assertTrue(any(old_id in notice["text"] and "approvals are void" in notice["text"]
                            for notice in project.notices))
        replacement = next(item for item in ws.state()["tasks"] if item["id"] != task_id)
        self.assertEqual(replacement["origin"], "client")
        self.assertEqual(replacement["run_id"], body["run_id"])
        self.assertEqual(replacement["status"], "up_next")
        with self.assertRaises(ActionError) as caught:
            ws.answer("lena", task_id, question_id, "Yes")
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(project.run["status"], "requested")

    def test_queued_task_replaces_the_new_client_request_in_the_same_call(self):
        steps = holding_steps("First question?") + holding_steps("Second question?")
        project, app, ws = app_for(steps)
        client = TestClient(app)
        holder = coding(ws, notes="Ask the team before editing.")
        queued = coding(ws, owner="lena", title="Queued follow-up", notes="Ask the team before editing.")
        ws.start("jonas", holder)
        ws.enqueue("lena", queued)
        accepted_hash = project.public_state()["accepted_hash"]
        old_question = project.run["question"]["id"]

        response = _client_request(client, "Please change the basket and do not drop this request.")
        self.assertEqual(response.status_code, 200)
        returned = response.json()["run_id"]
        self.assertNotEqual(project.run["id"], returned)
        self.assertEqual(project.run["task_id"], queued)
        self.assertEqual(project.run["request"], REQUEST)
        self.assertNotEqual(project.run["request"], "Please change the basket and do not drop this request.")
        self.assertEqual(project.run["question"]["question"], "Second question?")
        self.assertEqual(ws.state()["writers"], {PRICING: queued})
        self.assertEqual(project.revision, 1)
        self.assertEqual(project.public_state()["accepted_hash"], accepted_hash)

        state = ws.state()
        by_id = {item["id"]: item for item in state["tasks"]}
        self.assertEqual(by_id[holder]["run_status"], "replaced")
        client_task = next(item for item in state["tasks"] if item["origin"] == "client")
        self.assertEqual(client_task["run_status"], "replaced")
        self.assertEqual(client_task["status"], "needs_input")
        self.assertEqual(client_task["waiting_on"], "retry")
        self.assertNotEqual(client_task["run_id"], project.run["id"])
        self.assertTrue(any("lost its run to a newer request" in entry["text"] for entry in client_task["log"]))
        with self.assertRaises(ActionError):
            ws.answer("lena", holder, old_question, "Yes")
        self.assertEqual(project.run["question"]["question"], "Second question?")
        with self.assertRaises(ActionError):
            ws.answer("lena", client_task["id"], project.run["question"]["id"], "Yes")
        ws.answer("lena", queued, project.run["question"]["id"], "Yes")
        self.assertEqual(project.run["task_id"], queued)
        self.assertEqual(project.run["answers"][0]["question"], "Second question?")


if __name__ == "__main__":
    unittest.main()
