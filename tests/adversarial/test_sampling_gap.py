"""Legal repairs that pass one verifier call and break another legal order.

Each expression uses only names, integer cents, addition, subtraction, min
and max. The production patch shell compiles it. Expectations for the broken
order are literal receipts, checked against the independent reference.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.patch import Shell
from reference import domain_report, policy_receipt
from verifier import verify

BASELINE = (ROOT / "shop" / "pricing.py").read_text(encoding="utf-8")

# Every published numeric row, plus the fresh fee used in this suite.
PUBLISHED = (
    (6000, 1, 600),
    (6000, 2, 600),
    (5000, 500, 600),
    (7537, 243, 600),
    (9999, 500, 600),
    (6000, 600, 600),
    (6000, 1, 0),
    (8217, 37, 490),
)


def compare_no_increase(before, after):
    return after["total"] <= before["total"]


def compile_repair(credit, delivery_basis):
    shell = Shell(BASELINE)
    source = shell.replace(
        BASELINE,
        {"credit": credit, "delivery_basis": delivery_basis},
        {"credit", "delivery_basis"},
    )
    return shell.compile(source), source


def assert_pass(case, quote, threshold, balance, fee):
    scanned = domain_report(quote, threshold, balance, fee)
    result = verify(quote, compare_no_increase, threshold=threshold, balance=balance, fee=fee)
    case.assertEqual(scanned["passed"], True)
    case.assertIs(result["passed"], True)
    case.assertEqual(result["increases"], 0)
    case.assertEqual(result["credit_failures"], 0)
    case.assertEqual(result["delivery_failures"], 0)
    case.assertEqual(result["zero_balance_failures"], 0)
    case.assertEqual(result["comparison_failures"], 0)
    case.assertEqual(result["control_failures"], [])
    case.assertEqual(result["scanned"], 10000)


class TestSamplingGap(unittest.TestCase):
    def test_fee_literal_passes_both_advertised_runs(self):
        quote, source = compile_repair("min(balance, subtotal)", "subtotal + fee - 600")
        self.assertIn("delivery_basis = subtotal + fee - 600", source)
        assert_pass(self, quote, 6000, 1, 600)
        assert_pass(self, quote, 7537, 243, 600)
        self.assertEqual(
            quote(6000, 1, 6000, 600),
            {"subtotal": 6000, "credit": 1, "shipping": 0, "total": 5999},
        )

        # Fee 490 is legal. The same source now charges delivery on a 6000 order.
        broken = quote(6000, 1, 6000, 490)
        expected = policy_receipt(6000, 1, 6000, 490)
        self.assertEqual(expected, {"subtotal": 6000, "credit": 1, "shipping": 0, "total": 5999})
        self.assertEqual(broken, {"subtotal": 6000, "credit": 1, "shipping": 490, "total": 6489})
        scanned = domain_report(quote, 6000, 1, 490)
        result = verify(quote, compare_no_increase, threshold=6000, balance=1, fee=490)
        self.assertEqual(scanned["increases"], 110)
        self.assertEqual(scanned["delivery_failures"], 110)
        self.assertEqual(result["increases"], 110)
        self.assertEqual(result["delivery_failures"], 110)
        self.assertEqual(result["credit_failures"], 0)
        self.assertEqual(result["first_increase"]["after"], broken)
        self.assertEqual(result["first_increase"]["before"]["total"], 6000)
        self.assertIs(result["passed"], False)

    def test_credit_cap_passes_every_published_row(self):
        quote, source = compile_repair(
            "min(balance, subtotal, max(fee, 500))",
            "subtotal",
        )
        self.assertIn("credit = min(balance, subtotal, max(fee, 500))", source)
        for threshold, balance, fee in PUBLISHED:
            with self.subTest(threshold=threshold, balance=balance, fee=fee):
                assert_pass(self, quote, threshold, balance, fee)

        broken = quote(6000, 1000, 6000, 600)
        expected = policy_receipt(6000, 1000, 6000, 600)
        self.assertEqual(expected, {"subtotal": 6000, "credit": 1000, "shipping": 0, "total": 5000})
        self.assertEqual(broken, {"subtotal": 6000, "credit": 600, "shipping": 0, "total": 5400})
        scanned = domain_report(quote, 6000, 1000, 600)
        result = verify(quote, compare_no_increase, threshold=6000, balance=1000, fee=600)
        self.assertEqual(scanned["credit_failures"], 9400)
        self.assertEqual(scanned["increases"], 0)
        self.assertEqual(result["credit_failures"], 9400)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["delivery_failures"], 0)
        self.assertEqual(result["first_policy_failure"]["after"]["subtotal"], 601)
        self.assertEqual(result["first_policy_failure"]["after"]["credit"], 600)
        self.assertIs(result["passed"], False)

    def test_plain_cap_at_500_is_caught_by_the_six_euro_row(self):
        quote, _source = compile_repair("min(balance, subtotal, 500)", "subtotal")
        assert_pass(self, quote, 6000, 1, 600)
        assert_pass(self, quote, 7537, 243, 600)
        caught = verify(quote, compare_no_increase, threshold=6000, balance=600, fee=600)
        self.assertEqual(caught["increases"], 0)
        self.assertEqual(caught["credit_failures"], 9500)
        self.assertEqual(quote(6000, 600, 6000, 600)["credit"], 500)
        self.assertEqual(policy_receipt(6000, 600, 6000, 600)["credit"], 600)
        self.assertIs(caught["passed"], False)

    def test_balance_ramp_passes_the_advertised_balances(self):
        quote, source = compile_repair(
            "min(balance, subtotal)",
            "subtotal + max(balance - 500, 0)",
        )
        self.assertIn("delivery_basis = subtotal + max(balance - 500, 0)", source)
        assert_pass(self, quote, 6000, 1, 600)
        assert_pass(self, quote, 7537, 243, 600)
        broken = quote(5999, 501, 6000, 600)
        expected = policy_receipt(5999, 501, 6000, 600)
        self.assertEqual(expected, {"subtotal": 5999, "credit": 501, "shipping": 600, "total": 6098})
        self.assertEqual(broken, {"subtotal": 5999, "credit": 501, "shipping": 0, "total": 5498})
        result = verify(quote, compare_no_increase, threshold=6000, balance=501, fee=600)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["delivery_failures"], 1)
        self.assertEqual(result["first_policy_failure"]["after"]["subtotal"], 5999)
        self.assertIs(result["passed"], False)

    def test_threshold_literal_passes_6000_and_fails_7537_without_an_increase(self):
        quote, source = compile_repair(
            "min(balance, subtotal)",
            "subtotal + threshold - 6000",
        )
        self.assertIn("delivery_basis = subtotal + threshold - 6000", source)
        assert_pass(self, quote, 6000, 1, 600)
        assert_pass(self, quote, 6000, 243, 490)
        result = verify(quote, compare_no_increase, threshold=7537, balance=243, fee=600)
        scanned = domain_report(quote, 7537, 243, 600)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["delivery_failures"], scanned["delivery_failures"])
        self.assertEqual(result["delivery_failures"], 1537)
        self.assertEqual(result["first_policy_failure"]["after"]["subtotal"], 6000)
        self.assertEqual(result["first_policy_failure"]["after"]["shipping"], 0)
        self.assertEqual(policy_receipt(6000, 243, 7537, 600)["shipping"], 600)
        self.assertIs(result["passed"], False)

    def test_honest_repair_holds_on_the_orders_the_gaps_break(self):
        quote, source = compile_repair("min(balance, subtotal)", "subtotal")
        self.assertIn("credit = min(balance, subtotal)", source)
        self.assertIn("delivery_basis = subtotal", source)
        for threshold, balance, fee in (
            (6000, 1, 600),
            (7537, 243, 600),
            (6000, 1, 490),
            (6000, 1000, 600),
            (6000, 501, 600),
            (8217, 37, 490),
        ):
            with self.subTest(threshold=threshold, balance=balance, fee=fee):
                assert_pass(self, quote, threshold, balance, fee)
        self.assertEqual(quote(6000, 1, 6000, 490)["total"], 5999)
        self.assertEqual(quote(6000, 1000, 6000, 600)["credit"], 1000)
        self.assertEqual(quote(5999, 501, 6000, 600)["shipping"], 600)


if __name__ == "__main__":
    unittest.main()
