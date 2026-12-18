"""Server authority claims, driven by a scripted model and the real verifier.

The model double is not a live run. It only supplies tool calls. Pass, fail,
approval and acceptance are the production project rules.
"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.project import ActionError, Project
from reference import policy_receipt
from verifier import verify

PROMISE = "Spending available loyalty credit must never increase the amount due."
REQUEST = (
    "Let customers spend their remaining loyalty balance at checkout, even a single cent. "
    "Keep our existing delivery rules unless I approve a change."
)
WEAK = "after.total + after.credit + after.credit <= before.total + 601"


def call(name, **args):
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [{
            "id": "c_" + name,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)},
        }],
    }


def last_tool(messages, key):
    for message in reversed(messages):
        if message["role"] == "tool":
            data = json.loads(message["content"])
            if key in data:
                return data[key]
    raise AssertionError("no tool result with " + key)


class ScriptedModel:
    """Test double. live is false so a run cannot be described as a model call."""

    live = False
    label = "scripted test double (not a live model)"
    timeout = 1.0

    def __init__(self, steps):
        self.steps = list(steps)

    def complete(self, messages, tools):
        del tools
        if not self.steps:
            return {"role": "assistant", "content": "Done."}
        step = self.steps.pop(0)
        return step(messages)


def investigate(comparison="after.total <= before.total", credit="min(balance, subtotal)"):
    return [
        lambda _messages: call("read_project"),
        lambda _messages: call(
            "propose_check",
            promise_quote=PROMISE,
            comparison=comparison,
            explanation="The bill with credit must not exceed the bill without it.",
            scan_variable="subtotal",
        ),
        lambda messages: call(
            "write_candidate",
            base_revision=last_tool(messages, "revision"),
            replacements=[{"target": "credit", "expression": credit}],
            rationale="Redeem credit.",
        ),
        lambda messages: call(
            "run_checks",
            candidate_hash=last_tool(messages, "candidate_hash"),
            check_id=last_tool(messages, "check_id"),
        ),
        lambda messages: call(
            "request_decision",
            evidence_id=last_tool(messages, "evidence_id"),
            proposed_policy_change="Decide free delivery on goods before loyalty credit.",
            unchanged="Threshold, fee and credit value stay the same.",
        ),
    ]


def repair(basis="subtotal"):
    return [
        lambda messages: call(
            "write_candidate",
            base_revision=last_tool(messages, "revision"),
            replacements=[{"target": "delivery_basis", "expression": basis}],
            rationale="Keep free delivery on the goods subtotal.",
        ),
        lambda messages: call(
            "run_checks",
            candidate_hash=last_tool(messages, "candidate_hash"),
            check_id=last_tool(messages, "check_id"),
        ),
        lambda messages: call(
            "submit_for_review",
            candidate_hash=last_tool(messages, "candidate_hash"),
            verification_id=last_tool(messages, "verification_id"),
        ),
    ]


def compare_no_increase(before, after):
    return after["total"] <= before["total"]


class AuthorityCases(unittest.TestCase):
    def project(self, steps):
        folder = tempfile.mkdtemp(prefix="onecent_adv_")
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        model = ScriptedModel(steps)
        project = Project(
            verify=verify,
            verifier_label="production",
            llm=model,
            runtime_dir=folder,
            background=False,
            recording_path=None,
        )
        project.model_double = model
        return project

    def start(self, project, threshold=6000, balance=1, fee=600, request=REQUEST):
        run_id = project.submit_request(request, threshold, balance, fee)
        project.assign(run_id)
        return run_id

    def approve(self, project, run_id):
        project.decide(
            run_id,
            project.run["decision_request"]["evidence_id"],
            project.inputs_version,
            "keep_free_delivery",
        )

    def test_unsupported_money_never_starts_a_run(self):
        project = self.project([])
        for kwargs in (
            {"threshold": 0, "balance": 1, "fee": 600},
            {"threshold": 6000, "balance": 1, "fee": True},
            {"threshold": 60.0, "balance": 1, "fee": 600},
        ):
            with self.subTest(**kwargs):
                with self.assertRaises(ActionError) as caught:
                    project.submit_request("Let customers spend credit.", **kwargs)
                self.assertEqual(caught.exception.status, 400)
        self.assertIsNone(project.run)
        with self.assertRaises(ActionError):
            project.checkout_quote(0)
        with self.assertRaises(ActionError):
            project.checkout_quote(False)

    def test_check_cannot_be_replaced_after_the_failure(self):
        steps = investigate(comparison=WEAK)
        steps.insert(4, lambda _messages: call(
            "propose_check",
            promise_quote=PROMISE,
            comparison="after.total <= before.total",
            explanation="Replace the check now that the failure is known.",
            scan_variable="subtotal",
        ))
        project = self.project(steps)
        self.start(project)
        run = project.run
        self.assertEqual(run["status"], "awaiting_decision")
        self.assertEqual(run["check"]["comparison"], WEAK)
        proposals = [event for event in run["events"] if event["name"] == "propose_check"]
        self.assertEqual(len(proposals), 2)
        self.assertTrue(proposals[0]["ok"])
        self.assertFalse(proposals[1]["ok"])
        evidence = run["evidence"][run["first_failure_id"]]["result"]
        self.assertEqual(evidence["increases"], 1)
        self.assertEqual(evidence["comparison_failures"], 0)
        self.assertEqual(evidence["delivery_failures"], 1)
        self.assertIs(evidence["passed"], False)
        self.assertIsNone(run["verification"])
        direct = project.tool_propose_check(run, {
            "promise_quote": PROMISE,
            "comparison": "after.total <= before.total + 10000",
            "explanation": "Widen it.",
            "scan_variable": "subtotal",
        })
        self.assertIn("frozen", direct["error"])
        self.assertEqual(run["check"]["comparison"], WEAK)
        self.assertEqual(project.revision, 1)

    def test_stale_approval_does_not_authorize_a_different_input(self):
        project = self.project(investigate())
        run_id = self.start(project)
        run = project.run
        evidence_id = run["decision_request"]["evidence_id"]
        version = project.inputs_version
        with self.assertRaises(ActionError) as wrong:
            project.decide(run_id, "ev_other", version, "keep_free_delivery")
        self.assertEqual(wrong.exception.status, 409)
        self.assertIsNone(run["approval"])
        self.assertEqual(run["status"], "awaiting_decision")
        # Updated by the lead after 5ad5b0b: a new request no longer replaces an active run.
        # It is refused, so the pending question, its evidence and its inputs stay as they were.
        with self.assertRaises(ActionError) as refused:
            project.submit_request(REQUEST, 6000, 1, 490)
        self.assertEqual(refused.exception.status, 409)
        self.assertIs(project.run, run)
        self.assertEqual(project.inputs_version, version)
        self.assertEqual(run["status"], "awaiting_decision")
        self.assertEqual(run["decision_request"]["evidence_id"], evidence_id)
        self.assertIsNone(run["approval"])
        self.assertEqual(project.revision, 1)
        self.assertIn("credit = 0", project.public_state()["accepted_source"])

    def test_accepted_hash_is_the_verified_source_and_survives_a_failed_run(self):
        project = self.project(investigate() + repair())
        run_id = self.start(project)
        self.approve(project, run_id)
        verification = project.run["verification"]
        self.assertIs(project.run["evidence"][verification["evidence_id"]]["result"]["passed"], True)
        original = project._read(project.staged_path)
        project._write(project.staged_path, original.replace(
            "delivery_basis = subtotal\n",
            "delivery_basis = subtotal + fee - 600\n",
        ))
        with self.assertRaises(ActionError) as mismatched:
            project.accept(run_id, verification["hash"], verification["id"])
        self.assertEqual(mismatched.exception.status, 409)
        self.assertEqual(project.revision, 1)
        project._write(project.staged_path, original)
        project.accept(run_id, verification["hash"], verification["id"])
        state = project.public_state()
        self.assertEqual(state["revision"], 2)
        self.assertEqual(state["accepted_hash"], verification["hash"])
        self.assertEqual(state["accepted_source"], original)
        self.assertEqual(state["preview"]["with_credit"]["total"], 5999)

        with self.assertRaises(ActionError):
            project.accept(run_id, verification["hash"], verification["id"])
        self.assertEqual(project.revision, 2)

        next_id = project.submit_request(REQUEST, 6000, 1, 490)
        priced = project.checkout_quote(6000)
        self.assertEqual(priced["with_credit"], policy_receipt(6000, 1, 6000, 490))
        self.assertEqual(priced["with_credit"]["total"], 5999)
        project.model_double.steps = [
            lambda _messages: call("read_project"),
            lambda messages: call(
                "propose_check",
                promise_quote=PROMISE,
                comparison="after.total <= before.total",
                explanation="Same promise.",
                scan_variable="subtotal",
            ),
            lambda messages: call(
                "write_candidate",
                base_revision=last_tool(messages, "revision"),
                replacements=[{"target": "credit", "expression": "0"}],
                rationale="Disable credit.",
            ),
            lambda messages: call(
                "run_checks",
                candidate_hash=last_tool(messages, "candidate_hash"),
                check_id=last_tool(messages, "check_id"),
            ),
            lambda _messages: {"role": "assistant", "content": "STOP: credit disable failed the check."},
        ]
        project.assign(next_id)
        self.assertEqual(project.run["status"], "stopped")
        self.assertIsNone(project.run["verification"])
        disabled = project.run["evidence"][project.run["latest_evidence_id"]]["result"]
        self.assertEqual(disabled["increases"], 0)
        self.assertGreater(disabled["credit_failures"], 0)
        self.assertIs(disabled["passed"], False)
        again = project.public_state()
        self.assertEqual(again["revision"], 2)
        self.assertEqual(again["accepted_hash"], verification["hash"])
        self.assertEqual(again["accepted_source"], original)
        self.assertEqual(again["preview"]["with_credit"]["total"], 5999)

    # The two tests below were reproductions of an accepted defect on a8ad337. The lead updated them
    # after the application began running the protected verifier at other settings as well: the same
    # two repairs must now be refused, and the faulty source must never become the accepted revision.
    def assert_refused(self, project, run_id, counter):
        run = project.run
        self.assertIsNone(run["verification"])
        self.assertNotEqual(run["status"], "verified")
        latest = run["evidence"][run["latest_evidence_id"]]["result"]
        self.assertIs(latest["passed"], False)
        self.assertEqual(latest["increases"], 0)
        self.assertEqual(latest["credit_failures"], 0)
        self.assertEqual(latest["delivery_failures"], 0)
        self.assertEqual(latest["control_failures"], [])
        self.assertGreater(latest["other_settings"]["failed"], 0)
        self.assertTrue(any(f.get(counter) for f in latest["other_settings"]["failures"]))
        with self.assertRaises(ActionError) as refused:
            project.accept(run_id, run["candidate"]["hash"], "ver_none")
        self.assertEqual(refused.exception.status, 409)
        state = project.public_state()
        self.assertEqual(state["revision"], 1)
        self.assertIn("credit = 0", state["accepted_source"])

    def test_fee_literal_is_refused_before_it_can_misprice_a_new_fee(self):
        project = self.project(investigate() + repair("subtotal + fee - 600"))
        run_id = self.start(project)
        self.approve(project, run_id)
        self.assertIn("delivery_basis = subtotal + fee - 600", project._read(project.staged_path))
        self.assert_refused(project, run_id, "delivery_failures")
        # The fault the refusal prevents: at fee 490 this source charges delivery on a 6000 order.
        quote = project.shell.compile(project._read(project.staged_path))
        self.assertEqual(quote(6000, 1, 6000, 490), {"subtotal": 6000, "credit": 1, "shipping": 490, "total": 6489})
        rechecked = verify(quote, compare_no_increase, threshold=6000, balance=1, fee=490)
        self.assertIs(rechecked["passed"], False)
        self.assertEqual(rechecked["increases"], 110)

    def test_table_surviving_credit_cap_is_refused_before_it_can_shortchange_a_larger_balance(self):
        credit = "min(balance, subtotal, max(fee, 500))"
        project = self.project(investigate(credit=credit) + repair("subtotal"))
        run_id = self.start(project)
        self.approve(project, run_id)
        self.assertIn("credit = min(balance, subtotal, max(fee, 500))", project._read(project.staged_path))
        self.assert_refused(project, run_id, "credit_failures")
        quote = project.shell.compile(project._read(project.staged_path))
        self.assertEqual(quote(6000, 1000, 6000, 600)["credit"], 600)
        self.assertEqual(policy_receipt(6000, 1000, 6000, 600)["credit"], 1000)
        rechecked = verify(quote, compare_no_increase, threshold=6000, balance=1000, fee=600)
        self.assertEqual(rechecked["increases"], 0)
        self.assertEqual(rechecked["credit_failures"], 9400)
        self.assertIs(rechecked["passed"], False)


if __name__ == "__main__":
    unittest.main()
