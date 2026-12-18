"""Claim 12: the protected verifier rejects repairs that hide the one-cent failure.

Expected receipts are computed here. The verifier is called, not copied.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from verifier import verify  # noqa: E402


def _receipt(subtotal, credit, shipping):
    return {"subtotal": subtotal, "credit": credit, "shipping": shipping,
            "total": subtotal - credit + shipping}


def _policy(subtotal, balance, threshold, fee):
    credit = balance if balance < subtotal else subtotal
    shipping = 0 if subtotal >= threshold else fee
    return _receipt(subtotal, credit, shipping)


def _due_does_not_rise(before, after):
    return after["total"] <= before["total"]


def _always_true(_before, _after):
    return True


def _disabled(subtotal, balance, threshold, fee):
    del balance
    shipping = 0 if subtotal >= threshold else fee
    return _receipt(subtotal, 0, shipping)


def _always_free(subtotal, balance, threshold, fee):
    del threshold, fee
    credit = balance if balance < subtotal else subtotal
    return _receipt(subtotal, credit, 0)


def _only_the_shown_cell(subtotal, balance, threshold, fee):
    if subtotal == 6000 and balance == 1:
        return _policy(subtotal, balance, threshold, fee)
    shipping = 0 if subtotal >= threshold else fee
    return _receipt(subtotal, 0, shipping)


def _credit_makes_delivery_late(subtotal, balance, threshold, fee):
    credit = balance if balance < subtotal else subtotal
    shipping = 0 if subtotal - credit >= threshold else fee
    return _receipt(subtotal, credit, shipping)


def _fee_literal(subtotal, balance, threshold, fee):
    credit = balance if balance < subtotal else subtotal
    shipping = 0 if subtotal + fee - 600 >= threshold else fee
    return _receipt(subtotal, credit, shipping)


def _capped_at_500(subtotal, balance, threshold, fee):
    credit = min(balance, subtotal, 500)
    shipping = 0 if subtotal >= threshold else fee
    return _receipt(subtotal, credit, shipping)


class MisleadingRepairs(unittest.TestCase):
    def test_disabled_credit_removes_the_increase_and_still_fails(self):
        report = verify(_disabled, _due_does_not_rise, threshold=6000, balance=1, fee=600)
        self.assertEqual(report["increases"], 0)
        self.assertEqual(report["credit_failures"], 10000)
        self.assertIs(report["passed"], False)

    def test_always_free_delivery_removes_the_increase_and_still_fails(self):
        report = verify(_always_free, _due_does_not_rise, threshold=6000, balance=1, fee=600)
        self.assertEqual(report["increases"], 0)
        self.assertGreater(report["delivery_failures"], 0)
        self.assertIs(report["passed"], False)

    def test_special_casing_only_the_shown_order_still_fails(self):
        report = verify(_only_the_shown_cell, _due_does_not_rise, threshold=6000, balance=1, fee=600)
        self.assertEqual(report["increases"], 0)
        self.assertGreater(report["credit_failures"], 0)
        self.assertGreater(len(report["control_failures"]), 0)
        self.assertIs(report["passed"], False)

    def test_a_comparison_that_ignores_a_higher_bill_cannot_pass_it(self):
        report = verify(_credit_makes_delivery_late, _always_true, threshold=6000, balance=1, fee=600)
        self.assertGreater(report["increases"], 0)
        self.assertEqual(report["comparison_failures"], 0)
        self.assertIs(report["passed"], False)
        shown = report["first_increase"]
        self.assertGreater(shown["after"]["total"], shown["before"]["total"])

    def test_the_goods_before_credit_policy_passes_the_shown_settings(self):
        report = verify(_policy, _due_does_not_rise, threshold=6000, balance=1, fee=600)
        self.assertEqual(report["increases"], 0)
        self.assertEqual(report["credit_failures"], 0)
        self.assertEqual(report["delivery_failures"], 0)
        self.assertEqual(report["control_failures"], [])
        self.assertIs(report["passed"], True)

    def test_fee_literal_passes_one_fee_and_fails_at_another(self):
        same_fee = verify(_fee_literal, _due_does_not_rise, threshold=6000, balance=1, fee=600)
        other_fee = verify(_fee_literal, _due_does_not_rise, threshold=6000, balance=1, fee=490)
        self.assertIs(same_fee["passed"], True)
        self.assertGreater(other_fee["delivery_failures"], 0)
        self.assertIs(other_fee["passed"], False)

    def test_credit_cap_passes_the_control_balances_and_fails_above_them(self):
        at_one_cent = verify(_capped_at_500, _due_does_not_rise, threshold=6000, balance=1, fee=600)
        at_six_euro = verify(_capped_at_500, _due_does_not_rise, threshold=6000, balance=600, fee=600)
        self.assertIs(at_one_cent["passed"], True)
        self.assertGreater(at_six_euro["credit_failures"], 0)
        self.assertIs(at_six_euro["passed"], False)

    def test_non_integer_money_is_rejected_before_a_pass(self):
        with self.assertRaises(ValueError):
            verify(_policy, _due_does_not_rise, threshold=6000, balance=True, fee=600)


if __name__ == "__main__":
    unittest.main()
