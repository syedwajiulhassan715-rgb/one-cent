"""Integration with the real protected verifier through its frozen public interface.

The verifier is imported only via app.verifier_adapter. The model is a scripted
double here; live model runs are documented separately in the README.
"""
import unittest

import helpers
from helpers import investigate_steps, make_project, repair_steps, start
from app import patch
from app.exprlang import Comparison
from app.project import ActionError
from app.verifier_adapter import load_verifier

BASELINE = (helpers.ROOT / "shop" / "pricing.py").read_text(encoding="utf-8")
SHELL = patch.Shell(BASELINE)
LEQ = Comparison("after.total <= before.total")


def run_verifier(credit, basis, threshold, balance, fee=600):
    verify, _ = load_verifier()
    source = SHELL.render(credit, basis)
    return verify(SHELL.compile(source), lambda b, a: LEQ.evaluate(b, a, balance),
                  threshold=threshold, balance=balance, fee=fee)


def approve(project, run_id):
    project.decide(run_id, project.run["decision_request"]["evidence_id"], project.inputs_version,
                   "keep_free_delivery")


class Handshake(unittest.TestCase):
    def test_adapter_loads_the_production_verifier(self):
        verify, label = load_verifier()
        self.assertEqual(label, "production")
        self.assertEqual(verify.__module__, "verifier")
        self.assertFalse((helpers.ROOT / "tests" / "app" / "fixture_verifier.py").exists())

    def test_handshake_numbers(self):
        faulty = run_verifier("min(balance, subtotal)", "subtotal - credit", 6000, 1)
        self.assertEqual((faulty["scanned"], faulty["increases"], faulty["comparison_failures"]), (10000, 1, 1))
        first = faulty["first_increase"]
        self.assertEqual(first["before"]["total"], 6000)
        self.assertEqual(first["after"], {"subtotal": 6000, "credit": 1, "shipping": 600, "total": 6599})
        self.assertFalse(faulty["passed"])
        fixed = run_verifier("min(balance, subtotal)", "subtotal", 6000, 1)
        self.assertTrue(fixed["passed"])
        self.assertEqual(SHELL.compile(SHELL.render("min(balance, subtotal)", "subtotal"))(6000, 1, 6000, 600)["total"], 5999)
        disabled = run_verifier("0", "subtotal - credit", 6000, 1)
        self.assertEqual((disabled["increases"], disabled["credit_failures"]), (0, 10000))
        moved = run_verifier("min(balance, subtotal)", "subtotal - credit", 7537, 243)
        self.assertEqual(moved["increases"], 243)
        self.assertEqual(SHELL.compile(SHELL.render("min(balance, subtotal)", "subtotal"))(7537, 243, 7537, 600)["total"], 7294)


class Cases(unittest.TestCase):
    def full(self, threshold, balance):
        project = make_project(investigate_steps() + repair_steps())
        self.assertEqual(project.verifier_label, "production")
        run_id = start(project, threshold=threshold, balance=balance)
        first = project.run["evidence"][project.run["first_failure_id"]]["result"]
        approve(project, run_id)
        self.assertEqual(project.run["status"], "verified")
        v = project.run["verification"]
        project.accept(run_id, v["hash"], v["id"])
        return project, first

    def test_case_1_one_cent(self):
        project, first = self.full(6000, 1)
        self.assertEqual(first["increases"], 1)
        self.assertEqual(first["first_increase"]["after"]["total"], 6599)
        self.assertEqual(project.run["corrected"]["corrected"]["total"], 5999)
        state = project.public_state()
        self.assertEqual((state["revision"], state["accepted_hash"]), (2, project.run["verification"]["hash"]))

    def test_case_2_fresh_threshold(self):
        project, first = self.full(7537, 243)
        self.assertEqual(first["increases"], 243)
        self.assertEqual(first["first_increase"]["after"]["subtotal"], 7537)
        self.assertEqual(project.run["corrected"]["corrected"]["total"], 7294)

    def test_case_3_disabled_credit_is_rejected_visibly(self):
        project, _ = self.full(6000, 1)
        project2 = make_project(investigate_steps() + repair_steps())
        run_id = start(project2)
        approve(project2, run_id)
        entry = project2.probe_fix(run_id, "disable_credit")
        self.assertFalse(entry["passed"])
        self.assertEqual((entry["result"]["increases"], entry["result"]["credit_failures"]), (0, 10000))
        public = project2.public_state()["run"]["probes"][-1]
        self.assertEqual((public["passed"], public["result"]["credit_failures"]), (False, 10000))
        self.assertEqual(project2.run["status"], "verified", "the verified candidate stays intact")
        self.assertEqual(entry["staged_hash_after"], project2.run["verification"]["hash"])

    def test_case_4_zero_balance_cannot_hide_disabled_credit(self):
        result = run_verifier("0", "subtotal - credit", 6000, 0)
        self.assertEqual((result["increases"], result["credit_failures"]), (0, 0), "the sweep alone sees nothing")
        self.assertTrue(result["control_failures"])
        self.assertFalse(result["passed"])
        project = make_project(investigate_steps(credit="0")[:4])
        start(project, balance=0)
        self.assertIsNone(project.run["verification"])
        self.assertNotIn("submit_for_review", project._available(project.run))
        self.assertNotIn("request_decision", project._available(project.run), "a credit bug is not a policy question")

    def test_zero_balance_honest_change_still_reaches_the_client(self):
        project = make_project(investigate_steps())
        start(project, balance=0)
        self.assertEqual(project.run["status"], "awaiting_decision")

    def test_case_5_last_accepted_revision_survives(self):
        project, _ = self.full(6000, 1)
        accepted = project.public_state()["accepted_hash"]

        def unchanged():
            state = project.public_state()
            self.assertEqual((state["revision"], state["accepted_hash"]), (2, accepted))
            live = project.shell.compile(project._read(project.accepted_path))
            self.assertEqual(live(6000, 1, 6000, 600)["total"], 5999)

        # a) a stale approval aimed at a request that has been replaced
        old_run, old_version = project.run["id"], project.inputs_version
        project.submit_request("Another request", 6000, 2, 600)
        with self.assertRaises(ActionError) as ctx:
            project.decide(old_run, "ev_old", old_version, "keep_free_delivery")
        self.assertEqual(ctx.exception.status, 409)
        unchanged()
        # b) a stale acceptance of the already accepted hash
        with self.assertRaises(ActionError):
            project.accept(old_run, accepted, "ver_old")
        unchanged()
        # c) a failed model call on a later request
        project.llm.steps = [helpers.timeout_error()]
        start(project, "One more")
        self.assertEqual(project.run["status"], "failed")
        unchanged()
        # d) a later change that is verified but never accepted
        project.llm.steps = investigate_steps()[:4]
        start(project, "And another", threshold=5000, balance=500)
        self.assertIn(project.run["status"], ("failed", "stopped", "testing", "verified", "awaiting_decision"))
        unchanged()

    def test_rejected_client_approval_keeps_the_revision(self):
        project = make_project(investigate_steps())
        run_id = start(project)
        before = project.public_state()["accepted_hash"]
        project.decide(run_id, project.run["decision_request"]["evidence_id"], project.inputs_version, "hold")
        with self.assertRaises(ActionError):
            project.decide(run_id, project.run["decision_request"]["evidence_id"], project.inputs_version,
                           "keep_free_delivery")
        state = project.public_state()
        self.assertEqual((state["run"]["status"], state["revision"], state["accepted_hash"]), ("held", 1, before))

    def test_hold_on_first_request_keeps_baseline(self):
        project = make_project(investigate_steps())
        run_id = start(project)
        project.decide(run_id, project.run["decision_request"]["evidence_id"], project.inputs_version, "hold")
        self.assertEqual((project.run["status"], project.revision), ("held", 1))
        self.assertEqual(project.checkout_quote(6000)["with_credit"]["total"], 6000)


if __name__ == "__main__":
    unittest.main()
