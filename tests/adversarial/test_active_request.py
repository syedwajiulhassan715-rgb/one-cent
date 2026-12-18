"""Claim 9: a new client request must not destroy active work.

Grok Build wrote this file against c2617cf, where both tests recorded the loss of the active run
(see docs/engineering/VALIDATION_WORKSPACE_c2617cf.md). The application was changed in 5ad5b0b.
The lead rewrote the assertions to the conditions that note set for recording the claim: the
unaccepted run, its open question and its file reservation stay in place, the response does not
point at a replaced run, and a queued task does not start inside the same call.
"""
import unittest

from fastapi.testclient import TestClient

from harness import PRICING, REQUEST, app_for, coding, holding_steps, task_of
from app.project import ActionError


def _client_request(client, text):
    return client.post("/api/client/request", json={
        "request": text, "threshold": "60.00", "balance": "0.01", "fee": "6.00",
    }, headers={"X-Demo-Role": "client"})


class ActiveWork(unittest.TestCase):
    def test_new_client_request_leaves_the_active_run_in_place(self):
        project, app, ws = app_for(holding_steps("Ship this?"))
        client = TestClient(app)
        task_id = coding(ws, notes="Ask the team before editing.")
        ws.start("jonas", task_id)
        run = project.run
        old_id, question_id = run["id"], run["question"]["id"]
        accepted_hash = project.public_state()["accepted_hash"]
        self.assertEqual(ws.state()["writers"], {PRICING: task_id})

        response = _client_request(client, "Price a different basket and keep the current coding work.")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIsNone(body["run_id"])
        self.assertIs(body["pending"], True)
        self.assertIs(project.run, run)
        self.assertEqual(project.run["id"], old_id)
        self.assertEqual(project.run["status"], "awaiting_answer")
        self.assertEqual(project.run["request"], REQUEST)
        current = task_of(ws, task_id)
        self.assertEqual((current["status"], current["waiting_on"], current["run_status"]),
                         ("needs_input", "team", "awaiting_answer"))
        self.assertEqual(current["question"]["id"], question_id)
        self.assertEqual(ws.state()["writers"], {PRICING: task_id})
        self.assertEqual(project.revision, 1)
        self.assertEqual(project.public_state()["accepted_hash"], accepted_hash)
        saved = task_of(ws, body["task_id"])
        self.assertEqual((saved["origin"], saved["status"], saved["run_id"]), ("client", "up_next", None))
        self.assertTrue(any("was not touched" in entry["text"] for entry in saved["log"]))
        # The old question is still answerable on its own task and only there.
        with self.assertRaises(ActionError):
            ws.answer("lena", body["task_id"], question_id, "Yes")
        ws.answer("lena", task_id, question_id, "Yes")
        self.assertEqual(run["answers"][0]["answer"], "Yes")

    def test_queued_task_does_not_start_inside_the_client_call(self):
        project, app, ws = app_for(holding_steps("First question?") + holding_steps("Second question?"))
        client = TestClient(app)
        holder = coding(ws, notes="Ask the team before editing.")
        queued = coding(ws, owner="lena", title="Queued follow-up", notes="Ask the team before editing.")
        ws.start("jonas", holder)
        ws.enqueue("lena", queued)
        run = project.run

        response = _client_request(client, "Please change the basket and do not drop this request.")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["run_id"])
        self.assertIs(project.run, run)
        self.assertEqual(project.run["task_id"], holder)
        self.assertEqual(project.run["question"]["question"], "First question?")
        self.assertEqual(ws.state()["writers"], {PRICING: holder})
        follower = task_of(ws, queued)
        self.assertEqual(follower["status"], "up_next")
        self.assertEqual(follower["queued"]["behind"], holder)
        self.assertIsNone(follower["run_id"])
        client_task = task_of(ws, response.json()["task_id"])
        self.assertEqual(client_task["origin"], "client")
        self.assertIsNone(client_task["run_status"])
        self.assertEqual(project.revision, 1)


if __name__ == "__main__":
    unittest.main()
