"""A source that passes at the task's settings must also hold at other legal settings.

One verifier call covers one threshold, one balance and one fee. These expressions are legal, pass that
single call, and misprice another order. They are reproductions from the independent validation notes.
The verifier is the real protected one and is not modified: the application calls it at more settings.
"""
import unittest

from helpers import investigate_steps, make_project, repair_steps, start

from app.project import OTHER_SETTINGS, ActionError


def run_repair(credit, basis, **settings):
    project = make_project(investigate_steps() + [None])
    project.llm.steps = investigate_steps() + repair_steps(basis)
    project.llm.steps[2] = (lambda m, inner=investigate_steps(credit=credit)[2]: inner(m))
    run_id = start(project, **settings)
    run = project.run
    project.decide(run_id, run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
    return project, run_id


class OtherSettings(unittest.TestCase):
    def assert_rejected(self, project, counter):
        run = project.run
        latest = run["evidence"][run["latest_evidence_id"]]["result"]
        self.assertIs(latest["passed"], False)
        # The task's own 10,000 subtotals are clean: only the other settings reveal the fault.
        self.assertEqual([latest[k] for k in ("increases", "credit_failures", "delivery_failures",
                                              "zero_balance_failures", "comparison_failures")], [0] * 5)
        self.assertEqual(latest["control_failures"], [])
        self.assertGreater(latest["other_settings"]["failed"], 0)
        self.assertTrue(any(f.get(counter) for f in latest["other_settings"]["failures"]))
        self.assertIsNone(run["verification"])
        self.assertNotEqual(run["status"], "verified")
        self.assertEqual(project.revision, 1)

    def test_credit_cap_of_five_euros_is_rejected(self):
        # 20.00 balance on 60.00 goods must redeem 20.00, not 5.00.
        project, _ = run_repair("min(balance, subtotal, 500)", "subtotal")
        self.assert_rejected(project, "credit_failures")
        quote = project.shell.compile(project._read(project.staged_path))
        self.assertEqual(quote(6000, 2000, 6000, 600)["credit"], 500)

    def test_credit_cap_that_follows_the_fee_is_rejected(self):
        project, _ = run_repair("min(balance, subtotal, max(fee, 500))", "subtotal")
        self.assert_rejected(project, "credit_failures")

    def test_balance_added_to_the_delivery_basis_is_rejected(self):
        # 50.00 goods with a 70.00 balance must not get free delivery at a 60.00 threshold.
        project, _ = run_repair("min(balance, subtotal)", "subtotal - credit + balance")
        self.assert_rejected(project, "delivery_failures")
        quote = project.shell.compile(project._read(project.staged_path))
        self.assertEqual(quote(5000, 7000, 6000, 600)["shipping"], 0)

    def test_fee_built_into_the_delivery_basis_is_rejected(self):
        project, _ = run_repair("min(balance, subtotal)", "subtotal + fee - 600")
        self.assert_rejected(project, "delivery_failures")

    def test_threshold_built_into_the_delivery_basis_is_rejected(self):
        project, _ = run_repair("min(balance, subtotal)", "subtotal + threshold - 6000")
        self.assert_rejected(project, "delivery_failures")

    def test_balance_ramp_in_the_delivery_basis_is_rejected(self):
        project, _ = run_repair("min(balance, subtotal)", "subtotal + max(balance - 500, 0)")
        self.assert_rejected(project, "delivery_failures")

    def test_genuine_repair_is_verified_and_accepted_at_several_settings(self):
        for settings in ({}, {"threshold": 7537, "balance": 243}, {"fee": 490}, {"balance": 2000},
                         {"threshold": 5000, "balance": 7000}):
            with self.subTest(settings=settings):
                project, run_id = run_repair("min(balance, subtotal)", "subtotal", **settings)
                run = project.run
                self.assertEqual(run["status"], "verified")
                latest = run["evidence"][run["latest_evidence_id"]]["result"]
                self.assertIs(latest["passed"], True)
                self.assertEqual(latest["other_settings"]["failed"], 0)
                self.assertGreaterEqual(latest["other_settings"]["checked"], len(OTHER_SETTINGS) - 1)
                project.accept(run_id, run["verification"]["hash"], run["verification"]["id"])
                self.assertEqual(project.revision, 2)

    def test_acceptance_repeats_the_other_settings(self):
        # A verifier that changes its mind at another setting between verification and acceptance.
        from helpers import VERIFY
        state = {"strict": False}

        def verify(quote, compare, *, threshold, balance, fee):
            result = VERIFY(quote, compare, threshold=threshold, balance=balance, fee=fee)
            if state["strict"] and (threshold, balance, fee) != (6000, 1, 600):
                result = dict(result, passed=False, credit_failures=1)
            return result

        project = make_project(investigate_steps() + repair_steps(), verify=verify, label="production")
        run_id = start(project)
        run = project.run
        project.decide(run_id, run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
        self.assertEqual(run["status"], "verified")
        state["strict"] = True
        with self.assertRaises(ActionError):
            project.accept(run_id, run["verification"]["hash"], run["verification"]["id"])
        self.assertEqual(project.revision, 1)

    def test_a_crash_at_another_setting_is_not_a_pass(self):
        from helpers import VERIFY

        def verify(quote, compare, *, threshold, balance, fee):
            if (threshold, balance, fee) != (6000, 1, 600):
                raise RuntimeError("boom")
            return VERIFY(quote, compare, threshold=threshold, balance=balance, fee=fee)

        project = make_project(investigate_steps() + repair_steps(), verify=verify, label="production")
        run_id = start(project)
        run = project.run
        project.decide(run_id, run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")
        self.assertIsNone(run["verification"])
        self.assertNotEqual(run["status"], "verified")


if __name__ == "__main__":
    unittest.main()
