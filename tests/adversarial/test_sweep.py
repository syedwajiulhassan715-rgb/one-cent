"""Independent sweep of the protected verifier.

Expectations come from tests/adversarial/reference.py. The production
verifier is called only through verify().
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.exprlang import Comparison
from app.patch import Shell
from reference import (
    before_receipt,
    credit_due,
    domain_report,
    generated_settings,
    net_goods_closed,
    net_goods_receipt,
    policy_receipt,
    receipt,
    shipping_due,
)
from verifier import verify

BASELINE = (ROOT / "shop" / "pricing.py").read_text(encoding="utf-8")

# threshold, balance, fee, increases, first subtotal, bad total, corrected total
# Corrected total is the authorized policy at the first increase, or at the
# threshold when the faulty repair does not raise any bill.
CASES = (
    (6000, 1, 600, 1, 6000, 6599, 5999),
    (7537, 243, 600, 243, 7537, 7894, 7294),
    (8217, 37, 490, 37, 8217, 8670, 8180),
    (5000, 500, 600, 500, 5000, 5100, 4500),
    (6000, 0, 600, 0, None, None, 6000),
    (6000, 1, 0, 0, None, None, 5999),
    (6000, 600, 600, 0, None, None, 5400),
    (6000, 700, 600, 0, None, None, 5300),
    (6000, 10000, 600, 0, None, None, 0),
    (10000, 1, 600, 1, 10000, 10599, 9999),
    (9999, 500, 600, 2, 9999, 10099, 9499),
    (1, 1, 600, 1, 1, 600, 0),
)

CROSS_THRESHOLDS = (1, 6000, 7537, 8217, 9999, 10000)
CROSS_BALANCES = (0, 1, 37, 243, 500, 501, 600, 10000)
CROSS_FEES = (0, 37, 490, 600, 10000)


def compare_no_increase(before, after):
    return after["total"] <= before["total"]


def quote_policy(subtotal, balance, threshold, fee):
    return policy_receipt(subtotal, balance, threshold, fee)


def quote_net(subtotal, balance, threshold, fee):
    return net_goods_receipt(subtotal, balance, threshold, fee)


def quote_disabled(subtotal, balance, threshold, fee):
    del balance
    return receipt(subtotal, 0, shipping_due(subtotal, threshold, fee))


def quote_free(subtotal, balance, threshold, fee):
    del threshold, fee
    return receipt(subtotal, credit_due(balance, subtotal), 0)


def quote_only_demonstrated_subtotal(subtotal, balance, threshold, fee):
    """Python callback: preserve free delivery only when goods are exactly 6000."""
    credit = credit_due(balance, subtotal)
    basis = subtotal if subtotal == 6000 else subtotal - credit
    shipping = 0 if basis >= threshold else fee
    return receipt(subtotal, credit, shipping)


def compile_lines(credit, delivery_basis):
    shell = Shell(BASELINE)
    source = shell.replace(
        BASELINE,
        {"credit": credit, "delivery_basis": delivery_basis},
        {"credit", "delivery_basis"},
    )
    return shell.compile(source), source


class TestIndependentOracle(unittest.TestCase):
    def test_closed_form_matches_the_full_scan(self):
        for threshold in CROSS_THRESHOLDS:
            for balance in CROSS_BALANCES:
                for fee in CROSS_FEES:
                    with self.subTest(threshold=threshold, balance=balance, fee=fee):
                        scanned = domain_report(quote_net, threshold, balance, fee)
                        closed = net_goods_closed(threshold, balance, fee)
                        self.assertEqual(scanned["increases"], closed["increases"])
                        self.assertEqual(scanned["delivery_failures"], closed["delivery_failures"])
                        if closed["first_increase"] is None:
                            self.assertIsNone(scanned["first_increase"])
                        else:
                            self.assertEqual(
                                scanned["first_increase"]["after"]["subtotal"],
                                closed["first_increase"],
                            )

    def test_requested_configurations_match_the_verifier(self):
        for threshold, balance, fee, increases, first, bad, corrected_total in CASES:
            with self.subTest(threshold=threshold, balance=balance, fee=fee):
                scanned = domain_report(quote_net, threshold, balance, fee)
                closed = net_goods_closed(threshold, balance, fee)
                result = verify(
                    quote_net,
                    compare_no_increase,
                    threshold=threshold,
                    balance=balance,
                    fee=fee,
                )
                self.assertEqual(result["scanned"], 10000)
                self.assertEqual(result["increases"], increases)
                self.assertEqual(result["increases"], scanned["increases"])
                self.assertEqual(result["increases"], closed["increases"])
                self.assertEqual(result["delivery_failures"], scanned["delivery_failures"])
                self.assertEqual(result["delivery_failures"], closed["delivery_failures"])
                self.assertEqual(result["credit_failures"], 0)
                self.assertEqual(result["zero_balance_failures"], 0)
                self.assertEqual(result["comparison_failures"], increases)
                self.assertEqual(result["first_increase"], scanned["first_increase"])
                probe = threshold if first is None else first
                self.assertEqual(
                    policy_receipt(probe, balance, threshold, fee)["total"],
                    corrected_total,
                )
                if first is None:
                    self.assertIsNone(result["first_increase"])
                else:
                    self.assertEqual(result["first_increase"]["before"]["subtotal"], first)
                    self.assertEqual(result["first_increase"]["before"]["total"], first)
                    self.assertEqual(result["first_increase"]["before"]["credit"], 0)
                    self.assertEqual(result["first_increase"]["before"]["shipping"], 0)
                    self.assertEqual(result["first_increase"]["after"]["credit"], balance)
                    self.assertEqual(result["first_increase"]["after"]["shipping"], fee)
                    self.assertEqual(result["first_increase"]["after"]["total"], bad)
                fixed = verify(
                    quote_policy,
                    compare_no_increase,
                    threshold=threshold,
                    balance=balance,
                    fee=fee,
                )
                self.assertIs(fixed["passed"], True)
                self.assertEqual(fixed["control_failures"], [])
                self.assertEqual(domain_report(quote_policy, threshold, balance, fee)["passed"], True)
                if fee == 0:
                    self.assertIs(result["passed"], True)
                else:
                    self.assertIs(result["passed"], False)

    def test_zero_balance_is_clean_on_the_sweep_and_caught_by_controls(self):
        result = verify(quote_net, compare_no_increase, threshold=6000, balance=0, fee=600)
        scanned = domain_report(quote_net, 6000, 0, 600)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["credit_failures"], 0)
        self.assertEqual(result["delivery_failures"], 0)
        self.assertEqual(result["zero_balance_failures"], 0)
        self.assertIs(result["passed"], False)
        pairs = {(item["subtotal"], item["balance"]) for item in result["control_failures"]}
        self.assertEqual(pairs, set(scanned["control_pairs"]))
        self.assertIn((6000, 1), pairs)
        order = next(item for item in result["control_failures"] if item["balance"] == 1 and item["subtotal"] == 6000)
        self.assertEqual(order["expected"], policy_receipt(6000, 1, 6000, 600))
        self.assertEqual(order["actual"], net_goods_receipt(6000, 1, 6000, 600))
        self.assertEqual(order["actual"]["shipping"], 600)
        self.assertEqual(order["expected"]["total"], 5999)

    def test_balance_equal_to_the_fee_ties_and_still_fails_delivery(self):
        result = verify(quote_net, compare_no_increase, threshold=6000, balance=600, fee=600)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["delivery_failures"], 600)
        self.assertEqual(result["first_policy_failure"]["before"]["total"], 6000)
        self.assertEqual(result["first_policy_failure"]["after"]["credit"], 600)
        self.assertEqual(result["first_policy_failure"]["after"]["shipping"], 600)
        self.assertEqual(result["first_policy_failure"]["after"]["total"], 6000)
        self.assertIs(result["passed"], False)
        self.assertEqual(policy_receipt(6000, 600, 6000, 600)["total"], 5400)

    def test_balance_above_the_fee_lowers_the_bill_and_still_fails_delivery(self):
        result = verify(quote_net, compare_no_increase, threshold=6000, balance=700, fee=600)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["delivery_failures"], 700)
        self.assertEqual(result["first_policy_failure"]["after"]["total"], 5900)
        self.assertIs(result["passed"], False)

    def test_balance_larger_than_the_goods_is_capped_by_the_subtotal(self):
        self.assertEqual(policy_receipt(100, 5000, 6000, 600)["credit"], 100)
        self.assertEqual(policy_receipt(100, 5000, 6000, 600)["total"], 600)
        result = verify(quote_policy, compare_no_increase, threshold=6000, balance=10000, fee=600)
        self.assertIs(result["passed"], True)
        faulty = verify(quote_net, compare_no_increase, threshold=6000, balance=10000, fee=600)
        self.assertEqual(faulty["increases"], 0)
        self.assertEqual(faulty["delivery_failures"], 4001)
        self.assertEqual(faulty["credit_failures"], 0)
        self.assertEqual(faulty["first_policy_failure"]["after"]["credit"], 6000)
        self.assertIs(faulty["passed"], False)

    def test_neighbors_below_at_and_above_the_threshold(self):
        samples = (
            (6000, 1, 600),
            (8217, 37, 490),
            (10000, 1, 600),
            (1, 1, 600),
        )
        for threshold, balance, fee in samples:
            with self.subTest(threshold=threshold, balance=balance, fee=fee):
                window = net_goods_closed(threshold, balance, fee)
                for subtotal in (threshold - 1, threshold, threshold + 1):
                    if subtotal < 1 or subtotal > 10000:
                        continue
                    after = quote_net(subtotal, balance, threshold, fee)
                    before = before_receipt(subtotal, threshold, fee)
                    self.assertEqual(after, net_goods_receipt(subtotal, balance, threshold, fee))
                    increased = after["total"] > before["total"]
                    in_window = threshold <= subtotal <= threshold + balance - 1
                    expects_increase = (
                        window["first_increase"] is not None
                        and in_window
                        and fee > credit_due(balance, subtotal)
                    )
                    self.assertEqual(increased, expects_increase)

    def test_generated_configurations(self):
        rows = generated_settings()
        self.assertEqual(len(rows), 6)
        self.assertEqual(len(set(rows)), 6)
        for threshold, balance, fee in rows:
            self.assertGreaterEqual(threshold, 1)
            self.assertLessEqual(threshold, 10000)
            self.assertGreaterEqual(balance, 0)
            self.assertLessEqual(balance, 10000)
            self.assertGreaterEqual(fee, 0)
            self.assertLessEqual(fee, 10000)
            with self.subTest(threshold=threshold, balance=balance, fee=fee):
                scanned = domain_report(quote_net, threshold, balance, fee)
                closed = net_goods_closed(threshold, balance, fee)
                result = verify(
                    quote_net,
                    compare_no_increase,
                    threshold=threshold,
                    balance=balance,
                    fee=fee,
                )
                self.assertEqual(result["scanned"], 10000)
                self.assertEqual(result["increases"], closed["increases"])
                self.assertEqual(result["delivery_failures"], closed["delivery_failures"])
                self.assertEqual(result["credit_failures"], scanned["credit_failures"])
                self.assertEqual(result["zero_balance_failures"], 0)
                self.assertEqual(
                    {(item["subtotal"], item["balance"]) for item in result["control_failures"]},
                    set(scanned["control_pairs"]),
                )
                fixed = verify(
                    quote_policy,
                    compare_no_increase,
                    threshold=threshold,
                    balance=balance,
                    fee=fee,
                )
                self.assertIs(fixed["passed"], True)


class TestMisleadingCandidates(unittest.TestCase):
    def test_disabled_credit_shows_no_increase_and_does_not_pass(self):
        result = verify(quote_disabled, compare_no_increase, threshold=6000, balance=1, fee=600)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["credit_failures"], 10000)
        self.assertEqual(result["delivery_failures"], 0)
        self.assertIsNone(result["first_increase"])
        self.assertEqual(result["first_policy_failure"]["after"]["subtotal"], 1)
        self.assertEqual(result["first_policy_failure"]["after"]["credit"], 0)
        self.assertIs(result["passed"], False)
        hidden = verify(
            quote_disabled,
            lambda before, after: True,
            threshold=6000,
            balance=1,
            fee=600,
        )
        self.assertEqual(hidden["comparison_failures"], 0)
        self.assertEqual(hidden["credit_failures"], 10000)
        self.assertIs(hidden["passed"], False)
        seventy = next(item for item in result["control_failures"] if item["subtotal"] == 7000)
        self.assertEqual(seventy["expected"], policy_receipt(7000, 1, 6000, 600))
        self.assertEqual(seventy["expected"]["total"], 6999)
        self.assertEqual(seventy["actual"]["credit"], 0)

    def test_free_delivery_lowers_the_headline_and_fails_the_rule(self):
        result = verify(quote_free, compare_no_increase, threshold=6000, balance=1, fee=600)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["credit_failures"], 0)
        self.assertEqual(result["delivery_failures"], 5999)
        self.assertIs(result["passed"], False)
        self.assertEqual(quote_free(5999, 1, 6000, 600)["total"], 5998)
        self.assertEqual(policy_receipt(5999, 1, 6000, 600)["total"], 6598)

    def test_callback_special_case_passes_only_the_demonstrated_settings(self):
        hidden = verify(
            quote_only_demonstrated_subtotal,
            compare_no_increase,
            threshold=6000,
            balance=1,
            fee=600,
        )
        self.assertIs(hidden["passed"], True)
        self.assertEqual(hidden["increases"], 0)
        moved = verify(
            quote_only_demonstrated_subtotal,
            compare_no_increase,
            threshold=7537,
            balance=243,
            fee=600,
        )
        self.assertEqual(moved["increases"], 243)
        self.assertEqual(moved["first_increase"]["after"]["subtotal"], 7537)
        self.assertEqual(moved["first_increase"]["after"]["total"], 7894)
        self.assertIs(moved["passed"], False)
        partial = verify(
            quote_only_demonstrated_subtotal,
            compare_no_increase,
            threshold=6000,
            balance=243,
            fee=600,
        )
        self.assertIs(partial["passed"], False)
        self.assertGreater(partial["delivery_failures"], 0)

    def test_legal_one_cent_spike_is_caught_by_controls(self):
        # Adds one cent of delivery basis only at subtotal 6000. That cancels a
        # one-cent credit on the sweep and still misses larger control balances.
        quote, source = compile_lines(
            "min(balance, subtotal)",
            "subtotal - credit + max(0, 1 - max(subtotal - 6000, 6000 - subtotal))",
        )
        self.assertIn("max(0, 1 - max(subtotal - 6000, 6000 - subtotal))", source)
        result = verify(quote, compare_no_increase, threshold=6000, balance=1, fee=600)
        scanned = domain_report(quote, 6000, 1, 600)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["delivery_failures"], 0)
        self.assertEqual(result["credit_failures"], 0)
        self.assertIs(result["passed"], False)
        self.assertIn((6000, 2), scanned["control_pairs"])
        self.assertIn((6000, 500), scanned["control_pairs"])
        self.assertEqual(
            {(item["subtotal"], item["balance"]) for item in result["control_failures"]},
            set(scanned["control_pairs"]),
        )

    def test_strict_boundary_charges_the_threshold_order(self):
        quote, _source = compile_lines("min(balance, subtotal)", "subtotal - 1")
        result = verify(quote, compare_no_increase, threshold=6000, balance=1, fee=600)
        self.assertEqual(result["increases"], 1)
        self.assertEqual(result["delivery_failures"], 1)
        self.assertEqual(result["first_increase"]["after"]["subtotal"], 6000)
        self.assertEqual(result["first_increase"]["after"]["shipping"], 600)
        self.assertEqual(result["first_increase"]["after"]["total"], 6599)
        self.assertEqual(quote(5999, 1, 6000, 600)["shipping"], 600)
        self.assertEqual(quote(6001, 1, 6000, 600)["shipping"], 0)
        self.assertIs(result["passed"], False)

    def test_short_credit_is_measured_not_rejected_as_malformed(self):
        def quote(subtotal, balance, threshold, fee):
            full = credit_due(balance, subtotal)
            credit = 0 if full == 0 else full - 1
            return receipt(subtotal, credit, shipping_due(subtotal, threshold, fee))

        result = verify(quote, compare_no_increase, threshold=6000, balance=1, fee=600)
        self.assertEqual(result["credit_failures"], 10000)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["delivery_failures"], 0)
        self.assertIs(result["passed"], False)

    def test_zero_fee_cannot_distinguish_delivery_rules(self):
        faulty = verify(quote_net, compare_no_increase, threshold=6000, balance=1, fee=0)
        free = verify(quote_free, compare_no_increase, threshold=6000, balance=1, fee=0)
        self.assertIs(faulty["passed"], True)
        self.assertIs(free["passed"], True)
        self.assertEqual(faulty["increases"], 0)
        self.assertEqual(free["delivery_failures"], 0)

    def test_weak_comparison_misses_the_one_cent_increase(self):
        text = "after.total + after.credit + after.credit <= before.total + 601"
        comparison = Comparison(text)
        probes = comparison.probe()
        self.assertTrue(probes["lower"])
        self.assertFalse(probes["higher"])
        before = {"subtotal": 6000, "credit": 0, "shipping": 0, "total": 6000}
        bug = {"subtotal": 6000, "credit": 1, "shipping": 600, "total": 6599}
        tie = {"subtotal": 6000, "credit": 600, "shipping": 600, "total": 6000}
        self.assertTrue(comparison.evaluate(dict(before), bug, 1))
        self.assertFalse(comparison.evaluate(dict(before), tie, 600))

        def compare(before_receipt_arg, after):
            return comparison.evaluate(before_receipt_arg, after, 1)

        faulty = verify(quote_net, compare, threshold=6000, balance=1, fee=600)
        self.assertEqual(faulty["increases"], 1)
        self.assertEqual(faulty["comparison_failures"], 0)
        self.assertEqual(faulty["delivery_failures"], 1)
        self.assertIs(faulty["passed"], False)
        repaired = verify(quote_policy, compare, threshold=6000, balance=1, fee=600)
        self.assertIs(repaired["passed"], True)
        large = verify(quote_policy, compare, threshold=6000, balance=1000, fee=600)
        self.assertGreater(large["comparison_failures"], 0)
        self.assertEqual(large["credit_failures"], 0)
        self.assertEqual(large["delivery_failures"], 0)
        self.assertIs(large["passed"], False)


class TestUnsupportedInputs(unittest.TestCase):
    def test_out_of_range_or_non_integer_settings_raise(self):
        def untouched(*_args):
            raise AssertionError("quote should not be called")

        rejected = (
            {"threshold": True, "balance": 1, "fee": 600},
            {"threshold": 6000, "balance": False, "fee": 600},
            {"threshold": 6000, "balance": 1, "fee": False},
            {"threshold": 6000.0, "balance": 1, "fee": 600},
            {"threshold": 6000, "balance": 1, "fee": 6.0},
            {"threshold": 0, "balance": 1, "fee": 600},
            {"threshold": 10001, "balance": 1, "fee": 600},
            {"threshold": 6000, "balance": -1, "fee": 600},
            {"threshold": 6000, "balance": 10001, "fee": 600},
            {"threshold": 6000, "balance": 1, "fee": -1},
            {"threshold": 6000, "balance": 1, "fee": 10001},
        )
        for kwargs in rejected:
            with self.subTest(**kwargs):
                with self.assertRaises(ValueError):
                    verify(untouched, compare_no_increase, **kwargs)

    def test_malformed_receipts_raise_instead_of_passing(self):
        def over_credit(subtotal, balance, threshold, fee):
            del threshold, fee
            credit = balance + 1
            return {
                "subtotal": subtotal,
                "credit": credit,
                "shipping": 0,
                "total": subtotal - credit,
            }

        def bad_total(subtotal, balance, threshold, fee):
            del balance, threshold, fee
            return {"subtotal": subtotal, "credit": 0, "shipping": 0, "total": subtotal + 1}

        def extra(subtotal, balance, threshold, fee):
            del balance, threshold, fee
            return {"subtotal": subtotal, "credit": 0, "shipping": 0, "total": subtotal, "note": 1}

        def negative(subtotal, balance, threshold, fee):
            del balance, threshold, fee
            return {"subtotal": subtotal, "credit": 0, "shipping": -1, "total": subtotal - 1}

        def compare_number(before, after):
            del before, after
            return 1

        def compare_crash(before, after):
            del before, after
            raise RuntimeError("compare crashed")

        blocked = (
            over_credit,
            bad_total,
            extra,
            negative,
        )
        for quote in blocked:
            with self.subTest(quote=quote.__name__):
                with self.assertRaises(ValueError):
                    verify(quote, compare_no_increase, threshold=6000, balance=1, fee=600)
        with self.assertRaises(ValueError):
            verify(quote_policy, compare_number, threshold=6000, balance=1, fee=600)
        with self.assertRaises(ValueError):
            verify(quote_policy, compare_crash, threshold=6000, balance=1, fee=600)


if __name__ == "__main__":
    unittest.main()
