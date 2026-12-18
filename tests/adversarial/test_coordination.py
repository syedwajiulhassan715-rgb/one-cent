"""Claims 1–5: one writer, queued revalidation, single execution, and released reservations."""
import threading
import unittest

from harness import (
    HOLDS, PRICING, coding, holding_steps, investigate_steps, repair_steps, rhs, task_of,
    timeout_error, workspace,
)
from helpers import PROMISE, call, last_tool
from app.project import ActionError
from app.workspace import Conflict


def _candidate_steps():
    """Second task: reject revision 1, then edit the accepted source and submit it."""

    def propose(_messages):
        return call("propose_check", promise_quote=PROMISE, comparison="after.total <= before.total",
                    explanation="The bill with credit must not exceed the bill without it.",
                    scan_variable="subtotal")

    def stale(_messages):
        return call("write_candidate", base_revision=1, rationale="Use the revision from when this was queued.",
                    replacements=[{"target": "credit", "expression": "0"}])

    def current(messages):
        return call("write_candidate", base_revision=last_tool(messages, "revision"), rationale="Use the accepted source.",
                    replacements=[{"target": "credit", "expression": "min(balance, subtotal)"}])

    def checks(messages):
        return call("run_checks", candidate_hash=last_tool(messages, "candidate_hash"),
                    check_id=last_tool(messages, "check_id"))

    def submit(messages):
        return call("submit_for_review", candidate_hash=last_tool(messages, "candidate_hash"),
                    verification_id=last_tool(messages, "verification_id"))

    return [lambda _messages: call("read_project"), propose, stale, current, checks, submit]


class Overlap(unittest.TestCase):
    def test_scripted_runs_do_not_call_a_live_model(self):
        project, _ws = workspace([])
        self.assertFalse(project.llm.live)
        self.assertIsNone(project.recording_path)
        self.assertFalse(project.background)

    def test_two_coding_tasks_cannot_hold_the_same_file(self):
        project, ws = workspace(holding_steps("May I edit pricing?") )
        first = coding(ws, owner="jonas", notes="Ask the team before editing.")
        second = coding(ws, owner="lena", title="Round credit differently", notes="Ask the team before editing.")
        ws.start("jonas", first)
        run_id = project.run["id"]
        with self.assertRaises(Conflict) as caught:
            ws.start("lena", second)
        detail = caught.exception.detail
        self.assertEqual(detail["file"], PRICING)
        self.assertEqual((detail["task"], detail["existing_task"]), (second, first))
        self.assertEqual(project.run["id"], run_id)
        self.assertEqual(project.run["status"], "awaiting_answer")
        state = ws.state()
        self.assertEqual(state["writers"], {PRICING: first})
        self.assertIsNone(task_of(ws, second)["run_id"])
        human = ws.create("maya", "Draft the release note")
        ws.move("maya", human, "in_progress")
        self.assertEqual(ws.state()["writers"], {PRICING: first})
        ws.enqueue("lena", second)
        ws.enqueue("lena", second)
        self.assertEqual(ws.state()["queue"], [second])

    def test_simultaneous_starts_admit_exactly_one_writer(self):
        _project, ws = workspace(holding_steps("May I edit pricing?"))
        ids = [coding(ws, title="Change {0}".format(n), notes="Ask the team before editing.") for n in range(4)]
        barrier, results = threading.Barrier(len(ids)), []

        def go(task_id):
            barrier.wait()
            try:
                ws.start("jonas", task_id)
                results.append("started")
            except Conflict:
                results.append("conflict")
            except Exception as exc:  # noqa: BLE001 - the assertion should show an unexpected failure
                results.append(type(exc).__name__)

        threads = [threading.Thread(target=go, args=(task_id,)) for task_id in ids]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["conflict", "conflict", "conflict", "started"])
        state = ws.state()
        self.assertEqual(len(state["writers"]), 1)
        self.assertIn(list(state["writers"].values())[0], ids)
        started = [item for item in state["tasks"] if item["run_id"]]
        self.assertEqual(len(started), 1)
        self.assertIn(started[0]["run_status"], HOLDS)


class Queue(unittest.TestCase):
    def test_queued_task_revalidates_and_cannot_revert_accepted_source(self):
        project, ws = workspace(investigate_steps() + repair_steps() + _candidate_steps())
        first = coding(ws)
        second = coding(ws, owner="lena", title="Redeem credit on the accepted repair")
        ws.start("jonas", first)
        ws.enqueue("lena", second)
        self.assertEqual(task_of(ws, second)["queued"]["revision"], 1)
        run = project.run
        project.decide(run["id"], run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
        project.accept(run["id"], run["verification"]["hash"], run["verification"]["id"])
        accepted_hash = project.public_state()["accepted_hash"]
        accepted_source = project._read(project.accepted_path)
        self.assertEqual(rhs(accepted_source, "delivery_basis"), "subtotal")
        self.assertEqual(rhs(accepted_source, "credit"), "min(balance, subtotal)")
        self.assertEqual(project.revision, 2)

        state = ws.state()
        follower = next(item for item in state["tasks"] if item["id"] == second)
        self.assertEqual(follower["base_revision"], 2)
        self.assertEqual(project.run["task_id"], second)
        self.assertEqual(project.run["base_revision"], 2)
        self.assertEqual(project.run["base_hash"], accepted_hash)
        self.assertTrue(any("was 1 when queued" in entry["text"] and "starts from the new code" in entry["text"]
                            for entry in follower["log"]))
        writes = [entry for entry in project.run["events"] if entry["name"] == "write_candidate"]
        self.assertEqual(writes[0]["ok"], False)
        self.assertIn("Stale base revision", writes[0]["result"]["error"])
        self.assertIn("current revision is 2", writes[0]["result"]["error"])
        self.assertEqual(writes[1]["ok"], True)
        self.assertEqual(project.public_state()["accepted_hash"], accepted_hash)
        self.assertEqual(project._read(project.accepted_path), accepted_source)
        staged = project.run["candidate"]["source"]
        self.assertEqual(rhs(staged, "delivery_basis"), "subtotal")
        self.assertEqual(rhs(staged, "credit"), "min(balance, subtotal)")

        self.assertEqual(project.run["status"], "verified")
        # Updated by the lead after 0a53284: the follower's verified source is identical to revision 2,
        # so it cannot be accepted as a new revision. It is closed as "no source change" instead.
        with self.assertRaises(ActionError) as identical:
            project.accept(project.run["id"], project.run["verification"]["hash"], project.run["verification"]["id"])
        self.assertEqual(identical.exception.status, 409)
        project.close_no_change(project.run["id"])
        self.assertEqual(project.run["status"], "closed")
        repaired = project._read(project.accepted_path)
        self.assertEqual(project.revision, 2)
        self.assertEqual(repaired, accepted_source)
        self.assertEqual(len(project.history), 1)


class RepeatedActions(unittest.TestCase):
    def test_repeated_start_retry_and_accept_do_not_duplicate(self):
        project, ws = workspace([timeout_error()] + investigate_steps() + repair_steps())
        task_id = coding(ws)
        ws.start("jonas", task_id)
        failed_id = project.run["id"]
        self.assertEqual(task_of(ws, task_id)["waiting_on"], "retry")
        ws.start("jonas", task_id)
        self.assertNotEqual(project.run["id"], failed_id)
        self.assertEqual(project.run["status"], "awaiting_decision")
        self.assertEqual(task_of(ws, task_id)["run_ids"], [failed_id, project.run["id"]])
        run_id = project.run["id"]
        calls = project.run["metrics"]["model_calls"]
        remaining = len(project.llm.steps)
        with self.assertRaises(ActionError) as caught:
            ws.start("jonas", task_id)
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(project.run["id"], run_id)
        self.assertEqual(project.run["metrics"]["model_calls"], calls)
        self.assertEqual(len(project.llm.steps), remaining)
        self.assertEqual(task_of(ws, task_id)["run_ids"], [failed_id, run_id])

        run = project.run
        project.decide(run["id"], run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
        project.accept(run["id"], run["verification"]["hash"], run["verification"]["id"])
        accepted = project.public_state()["accepted_hash"]
        with self.assertRaises(ActionError) as caught:
            project.accept(run["id"], run["verification"]["hash"], run["verification"]["id"])
        self.assertEqual(caught.exception.status, 409)
        self.assertIn("Already accepted", caught.exception.reason)
        self.assertEqual(project.revision, 2)
        self.assertEqual(len(project.history), 1)
        self.assertEqual(project.public_state()["accepted_hash"], accepted)
        with self.assertRaises(ActionError):
            ws.start("jonas", task_id)
        self.assertEqual(project.revision, 2)
        self.assertEqual(len(project.history), 1)


class Reservations(unittest.TestCase):
    def test_cancel_failure_and_retry_release_the_file(self):
        project, ws = workspace([timeout_error(), timeout_error()])
        task_id = coding(ws)
        ws.start("jonas", task_id)
        self.assertEqual(ws.state()["writers"], {})
        self.assertEqual(project.revision, 1)
        ws.start("jonas", task_id)
        self.assertEqual(ws.state()["writers"], {})
        ws.cancel("maya", task_id)
        self.assertEqual(task_of(ws, task_id)["status"], "done")
        self.assertEqual(ws.state()["writers"], {})
        with self.assertRaises(ActionError):
            ws.cancel("maya", task_id)
        self.assertEqual(rhs(project._read(project.accepted_path), "credit"), "0")

        project, ws = workspace(holding_steps("Hold this file?") + holding_steps("Take the file next?"))
        holder = coding(ws, notes="Ask the team before editing.")
        queued = coding(ws, owner="lena", title="Follow-up change", notes="Ask the team before editing.")
        ws.start("jonas", holder)
        self.assertEqual(ws.state()["writers"], {PRICING: holder})
        ws.enqueue("lena", queued)
        baseline = project._read(project.accepted_path)
        ws.cancel("maya", holder)
        state = ws.state()
        follower = next(item for item in state["tasks"] if item["id"] == queued)
        self.assertEqual(state["writers"], {PRICING: queued})
        self.assertIn(follower["run_status"], HOLDS)
        self.assertTrue(any("unchanged since it was queued" in entry["text"] for entry in follower["log"]))
        self.assertEqual(project.revision, 1)
        self.assertEqual(project._read(project.accepted_path), baseline)
        self.assertNotIn(holder, state["writers"].values())
        ws.cancel("maya", queued)
        self.assertEqual(ws.state()["writers"], {})
        self.assertEqual(project.revision, 1)
        self.assertEqual(rhs(project._read(project.accepted_path), "credit"), "0")


if __name__ == "__main__":
    unittest.main()
