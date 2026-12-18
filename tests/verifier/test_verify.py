"""Black-box tests for the protected checkout verifier.

Expectations come from the frozen cent arithmetic and the published table.
Nothing here imports the shop, the agent or the verifier's private helpers.
"""

import ast
import json
import sys
import unittest
from pathlib import Path

from candidates import (
    compare_always_false,
    compare_always_true,
    compare_inverted,
    compare_no_increase,
    quote_boolean_shipping,
    quote_corrected,
    quote_disabled_credit,
    quote_faulty,
    quote_free_shipping,
    quote_hardcoded_sixty,
    quote_original,
    quote_short_credit,
)
from oracle import before_receipt, policy_receipt
from verifier import verify

ROOT = Path(__file__).resolve().parents[2]

# Published rows, in cents: threshold, balance, fee, increases, first subtotal,
# bad total, corrected total at that subtotal (or at the threshold when no
# subtotal increases).
TABLE = (
    (6000, 1, 600, 1, 6000, 6599, 5999),
    (6000, 2, 600, 2, 6000, 6598, 5998),
    (5000, 500, 600, 500, 5000, 5100, 4500),
    (7537, 243, 600, 243, 7537, 7894, 7294),
    (9999, 500, 600, 2, 9999, 10099, 9499),
    (6000, 600, 600, 0, None, None, 5400),
    (6000, 1, 0, 0, None, None, 5999),
)

KEYS = {
    "scanned",
    "increases",
    "first_increase",
    "comparison_failures",
    "first_comparison_failure",
    "credit_failures",
    "delivery_failures",
    "first_policy_failure",
    "zero_balance_failures",
    "control_failures",
    "passed",
}

COUNT_KEYS = (
    "increases",
    "comparison_failures",
    "credit_failures",
    "delivery_failures",
    "zero_balance_failures",
)


def run(quote, compare=compare_no_increase, **overrides):
    settings = {"threshold": 6000, "balance": 1, "fee": 600}
    settings.update(overrides)
    return verify(quote, compare, **settings)


def assert_blocked(case, quote, compare=compare_no_increase, **overrides):
    settings = {"threshold": 6000, "balance": 1, "fee": 600}
    settings.update(overrides)
    try:
        result = verify(quote, compare, **settings)
    except ValueError:
        return
    case.fail(
        "verify returned {0!r} with passed={1!r}".format(
            sorted(result), result.get("passed")
        )
    )


class TestSurface(unittest.TestCase):
    def test_verifier_imports_standard_library_only(self):
        files = sorted((ROOT / "verifier").glob("*.py"))
        self.assertTrue(files)
        for path in files:
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("eval(", source)
            self.assertNotIn("exec(", source)
            self.assertNotIn("subprocess", source)
            tree = ast.parse(source)
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.Import):
                    modules.extend(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    if node.level:
                        self.fail("relative import in {0}".format(path.name))
                    if node.module:
                        modules.append(node.module.split(".")[0])
                for name in modules:
                    self.assertIn(name, sys.stdlib_module_names, name)
                    self.assertNotIn(name, {"shop", "app", "pricing", "agent", "tools"})

    def test_settings_are_keyword_only(self):
        with self.assertRaises(TypeError):
            verify(quote_corrected, compare_no_increase, 6000, 1, 600)

    def test_completed_result_has_exact_keys(self):
        failure = run(quote_faulty)
        success = run(quote_corrected)
        for result in (failure, success):
            self.assertEqual(set(result), KEYS)
            self.assertEqual(result["scanned"], 10000)
            self.assertIs(type(result["scanned"]), int)
            self.assertIs(type(result["passed"]), bool)
            self.assertIs(type(result["control_failures"]), list)
            for key in COUNT_KEYS:
                self.assertIs(type(result[key]), int)
                self.assertGreaterEqual(result[key], 0)
                self.assertLessEqual(result[key], 10000)


class TestValidation(unittest.TestCase):
    def test_rejects_non_integer_and_boolean_money(self):
        samples = (
            {"threshold": True},
            {"threshold": False},
            {"balance": True},
            {"balance": False},
            {"fee": True},
            {"fee": False},
            {"threshold": 6000.0},
            {"balance": 1.0},
            {"fee": 600.0},
            {"threshold": "6000"},
            {"balance": None},
            {"fee": None},
        )
        for overrides in samples:
            with self.subTest(overrides=overrides):
                called = {"quote": False}

                def quote(subtotal, balance, threshold, fee, /):
                    del subtotal, balance, threshold, fee
                    called["quote"] = True
                    return {}

                assert_blocked(self, quote, **overrides)
                self.assertFalse(called["quote"])

    def test_rejects_out_of_range_money(self):
        samples = (
            {"threshold": 0},
            {"threshold": 10001},
            {"threshold": -1},
            {"balance": -1},
            {"balance": 10001},
            {"fee": -1},
            {"fee": 10001},
        )
        for overrides in samples:
            with self.subTest(overrides=overrides):
                called = {"quote": False}

                def quote(subtotal, balance, threshold, fee, /):
                    del subtotal, balance, threshold, fee
                    called["quote"] = True
                    return {}

                name = next(iter(overrides))
                with self.assertRaises(ValueError) as caught:
                    run(quote, **overrides)
                self.assertIn(name, str(caught.exception))
                self.assertFalse(called["quote"])

    def test_rejects_callbacks_that_are_not_callable(self):
        assert_blocked(self, None, compare_no_increase)
        assert_blocked(self, quote_corrected, None)
        assert_blocked(self, 5, compare_no_increase)

    def test_accepts_inclusive_bounds(self):
        samples = (
            (1, 0, 0),
            (1, 0, 10000),
            (1, 10000, 0),
            (10000, 0, 0),
            (10000, 10000, 10000),
            (10000, 10000, 0),
        )
        for threshold, balance, fee in samples:
            with self.subTest(threshold=threshold, balance=balance, fee=fee):
                result = run(
                    quote_corrected,
                    threshold=threshold,
                    balance=balance,
                    fee=fee,
                )
                self.assertIs(result["passed"], True)
                self.assertEqual(result["scanned"], 10000)


class TestMalformedAndErrors(unittest.TestCase):
    def test_malformed_receipts_raise(self):
        def missing(subtotal, balance, threshold, fee, /):
            del balance, threshold, fee
            return {"subtotal": subtotal, "credit": 0, "shipping": 0}

        def extra(subtotal, balance, threshold, fee, /):
            del balance, threshold, fee
            return {
                "subtotal": subtotal,
                "credit": 0,
                "shipping": 0,
                "total": subtotal,
                "note": "eur",
            }

        def floats(subtotal, balance, threshold, fee, /):
            del balance, threshold, fee
            return {
                "subtotal": subtotal,
                "credit": 0.0,
                "shipping": 0,
                "total": float(subtotal),
            }

        def text(subtotal, balance, threshold, fee, /):
            del balance, threshold, fee
            return {
                "subtotal": str(subtotal),
                "credit": 0,
                "shipping": 0,
                "total": subtotal,
            }

        def mismatch(subtotal, balance, threshold, fee, /):
            del balance, threshold, fee
            return {
                "subtotal": subtotal + 1,
                "credit": 0,
                "shipping": 0,
                "total": subtotal + 1,
            }

        def bad_total(subtotal, balance, threshold, fee, /):
            del balance, threshold, fee
            return {
                "subtotal": subtotal,
                "credit": 0,
                "shipping": 0,
                "total": subtotal + 1,
            }

        def not_a_dict(subtotal, balance, threshold, fee, /):
            del subtotal, balance, threshold, fee
            return None

        cases = {
            "missing": missing,
            "extra": extra,
            "float": floats,
            "string": text,
            "subtotal": mismatch,
            "total": bad_total,
            "none": not_a_dict,
        }
        for name, quote in cases.items():
            with self.subTest(name=name):
                assert_blocked(self, quote)

    def test_negative_amounts_raise_when_the_equation_holds(self):
        def negative_shipping(subtotal, balance, threshold, fee, /):
            del balance, threshold, fee
            return {
                "subtotal": subtotal,
                "credit": 0,
                "shipping": -1,
                "total": subtotal - 1,
            }

        def negative_credit(subtotal, balance, threshold, fee, /):
            del balance, threshold, fee
            return {
                "subtotal": subtotal,
                "credit": -1,
                "shipping": 0,
                "total": subtotal + 1,
            }

        assert_blocked(self, negative_shipping)
        assert_blocked(self, negative_credit)

    def test_credit_above_subtotal_or_balance_raises(self):
        def over_subtotal(subtotal, balance, threshold, fee, /):
            del balance, threshold, fee
            credit = subtotal + 5
            return {
                "subtotal": subtotal,
                "credit": credit,
                "shipping": 5,
                "total": subtotal - credit + 5,
            }

        def over_balance(subtotal, balance, threshold, fee, /):
            if subtotal > balance:
                credit = balance + 1
                return {
                    "subtotal": subtotal,
                    "credit": credit,
                    "shipping": 0,
                    "total": subtotal - credit,
                }
            return quote_corrected(subtotal, balance, threshold, fee)

        assert_blocked(self, over_subtotal, balance=10000)
        assert_blocked(self, over_balance, balance=1)

    def test_boolean_money_cannot_pass(self):
        # ``(subtotal < threshold) and fee`` is False, not 0, once goods qualify.
        # False == 0, so a loose integer check would hide the broken line.
        assert_blocked(self, quote_boolean_shipping)

        def boolean_credit(subtotal, balance, threshold, fee, /):
            shipping = 0 if subtotal >= threshold else fee
            credit = True
            return {
                "subtotal": subtotal,
                "credit": credit,
                "shipping": shipping,
                "total": subtotal - credit + shipping,
            }

        assert_blocked(self, boolean_credit)

    def test_uncapped_credit_raises_when_balance_exceeds_goods(self):
        def quote(subtotal, balance, threshold, fee, /):
            shipping = 0 if subtotal >= threshold else fee
            return {
                "subtotal": subtotal,
                "credit": balance,
                "shipping": shipping,
                "total": subtotal - balance + shipping,
            }

        assert_blocked(self, quote, balance=100)

    def test_callback_exceptions_and_non_booleans_block_the_run(self):
        def raise_value(subtotal, balance, threshold, fee, /):
            del subtotal, balance, threshold, fee
            raise ValueError("quote exploded")

        def raise_runtime(subtotal, balance, threshold, fee, /):
            del subtotal, balance, threshold, fee
            raise RuntimeError("quote exploded")

        def compare_runtime(before, after, /):
            del before, after
            raise RuntimeError("compare exploded")

        def compare_none(before, after, /):
            del before, after
            return None

        def compare_one(before, after, /):
            del before, after
            return 1

        def compare_text(before, after, /):
            del before, after
            return "true"

        with self.assertRaises(ValueError) as caught:
            run(raise_value)
        self.assertIn("quote exploded", str(caught.exception))

        with self.assertRaises(ValueError) as caught:
            run(raise_runtime)
        self.assertIn("quote exploded", str(caught.exception))
        self.assertIsInstance(caught.exception.__cause__, RuntimeError)

        with self.assertRaises(ValueError) as caught:
            run(quote_corrected, compare_runtime)
        self.assertIn("compare exploded", str(caught.exception))
        self.assertIsInstance(caught.exception.__cause__, RuntimeError)

        for compare in (compare_none, compare_one, compare_text):
            with self.subTest(compare=compare.__name__):
                assert_blocked(self, quote_corrected, compare)

    def test_late_errors_cannot_return_a_pass(self):
        def quote_late(subtotal, balance, threshold, fee, /):
            if subtotal == 10000 and balance != 0:
                return {
                    "subtotal": subtotal,
                    "credit": 0,
                    "shipping": 0,
                    "total": 0,
                }
            return quote_corrected(subtotal, balance, threshold, fee)

        def compare_late(before, after, /):
            if before["subtotal"] == 10000:
                raise RuntimeError("late compare")
            return True

        def control_boom(subtotal, balance, threshold, fee, /):
            if balance == 2:
                raise RuntimeError("control boom")
            return quote_corrected(subtotal, balance, threshold, fee)

        def bad_control_receipt(subtotal, balance, threshold, fee, /):
            if balance == 500 and subtotal == threshold:
                return {
                    "subtotal": subtotal,
                    "credit": 0,
                    "shipping": 0,
                    "total": 1,
                }
            return quote_corrected(subtotal, balance, threshold, fee)

        assert_blocked(self, quote_late)
        assert_blocked(self, quote_corrected, compare_late)
        assert_blocked(self, control_boom)
        assert_blocked(self, bad_control_receipt)


class TestHandshakeAndTable(unittest.TestCase):
    def test_handshake(self):
        faulty = run(quote_faulty)
        self.assertEqual(set(faulty), KEYS)
        self.assertEqual(faulty["scanned"], 10000)
        self.assertEqual(faulty["increases"], 1)
        self.assertEqual(faulty["comparison_failures"], 1)
        self.assertEqual(faulty["credit_failures"], 0)
        self.assertEqual(faulty["delivery_failures"], 1)
        self.assertEqual(faulty["zero_balance_failures"], 0)
        self.assertIs(faulty["passed"], False)
        self.assertGreaterEqual(faulty["delivery_failures"], faulty["increases"])

        first = faulty["first_increase"]
        self.assertEqual(
            first["before"],
            {"subtotal": 6000, "credit": 0, "shipping": 0, "total": 6000},
        )
        self.assertEqual(
            first["after"],
            {"subtotal": 6000, "credit": 1, "shipping": 600, "total": 6599},
        )
        self.assertEqual(faulty["first_comparison_failure"]["after"]["total"], 6599)
        self.assertEqual(faulty["first_policy_failure"]["after"]["shipping"], 600)
        self.assertIsNot(faulty["first_increase"], faulty["first_comparison_failure"])
        self.assertEqual(len(faulty["control_failures"]), 3)
        self.assertEqual(
            [(item["subtotal"], item["balance"]) for item in faulty["control_failures"]],
            [(6000, 1), (6000, 2), (6000, 500)],
        )

        self.assertEqual(quote_corrected(6000, 1, 6000, 600)["total"], 5999)
        corrected = run(quote_corrected)
        self.assertIs(corrected["passed"], True)
        for key in COUNT_KEYS:
            self.assertEqual(corrected[key], 0)
        self.assertEqual(corrected["control_failures"], [])
        self.assertIsNone(corrected["first_increase"])
        self.assertIsNone(corrected["first_comparison_failure"])
        self.assertIsNone(corrected["first_policy_failure"])

        disabled = run(quote_disabled_credit)
        self.assertEqual(disabled["increases"], 0)
        self.assertEqual(disabled["comparison_failures"], 0)
        self.assertEqual(disabled["credit_failures"], 10000)
        self.assertEqual(disabled["delivery_failures"], 0)
        self.assertIsNone(disabled["first_increase"])
        self.assertEqual(disabled["first_policy_failure"]["after"]["subtotal"], 1)
        self.assertEqual(disabled["first_policy_failure"]["after"]["credit"], 0)
        self.assertIs(disabled["passed"], False)

        moved = run(quote_faulty, threshold=7537, balance=243)
        self.assertEqual(moved["increases"], 243)
        self.assertEqual(moved["first_increase"]["after"]["subtotal"], 7537)
        self.assertEqual(moved["first_increase"]["after"]["total"], 7894)
        self.assertEqual(moved["first_increase"]["before"]["total"], 7537)
        self.assertEqual(quote_corrected(7537, 243, 7537, 600)["total"], 7294)
        repaired = run(quote_corrected, threshold=7537, balance=243)
        self.assertIs(repaired["passed"], True)

        faulty["passed"] = True
        faulty["increases"] = 0
        again = run(quote_faulty)
        self.assertEqual(again["increases"], 1)
        self.assertIs(again["passed"], False)

    def test_published_table(self):
        for threshold, balance, fee, increases, first, bad, corrected_total in TABLE:
            with self.subTest(threshold=threshold, balance=balance, fee=fee):
                faulty = run(
                    quote_faulty,
                    threshold=threshold,
                    balance=balance,
                    fee=fee,
                )
                self.assertEqual(faulty["scanned"], 10000)
                self.assertEqual(faulty["increases"], increases)
                self.assertEqual(faulty["comparison_failures"], increases)
                self.assertEqual(faulty["credit_failures"], 0)
                self.assertGreaterEqual(faulty["delivery_failures"], increases)
                self.assertEqual(faulty["zero_balance_failures"], 0)
                if first is None:
                    self.assertIsNone(faulty["first_increase"])
                    self.assertIsNone(faulty["first_comparison_failure"])
                else:
                    self.assertEqual(faulty["first_increase"]["before"]["subtotal"], first)
                    self.assertEqual(faulty["first_increase"]["before"]["credit"], 0)
                    self.assertEqual(faulty["first_increase"]["before"]["shipping"], 0)
                    self.assertEqual(faulty["first_increase"]["before"]["total"], first)
                    self.assertEqual(faulty["first_increase"]["after"]["subtotal"], first)
                    self.assertEqual(faulty["first_increase"]["after"]["credit"], balance)
                    self.assertEqual(faulty["first_increase"]["after"]["shipping"], fee)
                    self.assertEqual(faulty["first_increase"]["after"]["total"], bad)
                    self.assertEqual(set(faulty["first_increase"]["before"]), {
                        "subtotal", "credit", "shipping", "total",
                    })
                    self.assertEqual(set(faulty["first_increase"]["after"]), {
                        "subtotal", "credit", "shipping", "total",
                    })
                probe = threshold if first is None else first
                self.assertEqual(
                    quote_corrected(probe, balance, threshold, fee)["total"],
                    corrected_total,
                )
                fixed = run(
                    quote_corrected,
                    threshold=threshold,
                    balance=balance,
                    fee=fee,
                )
                self.assertIs(fixed["passed"], True)
                self.assertEqual(fixed["control_failures"], [])

    def test_tie_is_not_an_increase(self):
        # Balance and fee are both 600. The extra delivery wipes the credit
        # and the amount due ties, so the headline increase count stays zero.
        result = run(quote_faulty, balance=600)
        self.assertEqual(result["increases"], 0)
        self.assertIsNone(result["first_increase"])
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["delivery_failures"], 600)
        self.assertEqual(result["credit_failures"], 0)
        self.assertEqual(result["first_policy_failure"]["after"]["subtotal"], 6000)
        self.assertEqual(result["first_policy_failure"]["before"]["total"], 6000)
        self.assertEqual(result["first_policy_failure"]["after"]["credit"], 600)
        self.assertEqual(result["first_policy_failure"]["after"]["shipping"], 600)
        self.assertEqual(result["first_policy_failure"]["after"]["total"], 6000)
        self.assertIs(result["passed"], False)
        self.assertEqual(quote_corrected(6000, 600, 6000, 600)["total"], 5400)
        self.assertIs(run(quote_corrected, balance=600)["passed"], True)

    def test_zero_fee_cannot_increase_the_bill(self):
        result = run(quote_faulty, fee=0)
        self.assertEqual(result["increases"], 0)
        self.assertIsNone(result["first_increase"])
        self.assertIs(result["passed"], True)

    def test_balance_above_fee_still_fails_delivery(self):
        result = run(quote_faulty, balance=700)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["delivery_failures"], 700)
        self.assertEqual(result["first_policy_failure"]["after"]["subtotal"], 6000)
        self.assertEqual(result["first_policy_failure"]["after"]["credit"], 700)
        self.assertEqual(result["first_policy_failure"]["after"]["shipping"], 600)
        self.assertEqual(result["first_policy_failure"]["after"]["total"], 5900)
        self.assertEqual(result["first_policy_failure"]["before"]["total"], 6000)
        self.assertIs(result["passed"], False)

    def test_narrow_window_at_the_top_of_the_interval(self):
        top = run(quote_faulty, threshold=10000, balance=1)
        self.assertEqual(top["increases"], 1)
        self.assertEqual(top["delivery_failures"], 1)
        self.assertEqual(top["first_increase"]["after"]["subtotal"], 10000)
        self.assertEqual(top["first_increase"]["before"]["total"], 10000)
        self.assertEqual(top["first_increase"]["after"]["credit"], 1)
        self.assertEqual(top["first_increase"]["after"]["shipping"], 600)
        self.assertEqual(top["first_increase"]["after"]["total"], 10599)

        clipped = run(quote_faulty, threshold=9999, balance=500)
        self.assertEqual(clipped["increases"], 2)
        self.assertNotEqual(clipped["increases"], 500)
        self.assertEqual(clipped["first_increase"]["after"]["total"], 10099)
        self.assertEqual(quote_corrected(9999, 500, 9999, 600)["total"], 9499)

        large_balance = run(quote_faulty, balance=10000)
        self.assertEqual(large_balance["increases"], 0)
        self.assertEqual(large_balance["delivery_failures"], 4001)
        self.assertEqual(large_balance["first_policy_failure"]["after"]["credit"], 6000)
        self.assertIs(large_balance["passed"], False)


class TestDeceptiveCandidates(unittest.TestCase):
    def test_original_shop_matches_disabled_credit(self):
        original = run(quote_original)
        disabled = run(quote_disabled_credit)
        for key in COUNT_KEYS:
            self.assertEqual(original[key], disabled[key])
        self.assertEqual(original["increases"], 0)
        self.assertEqual(original["credit_failures"], 10000)
        self.assertIs(original["passed"], False)

        # A selected balance of zero clears the main sweep: there is no credit
        # to grant. The fixed controls still redeem other balances, so the old
        # shop does not pass.
        idle = run(quote_original, balance=0)
        idle_disabled = run(quote_disabled_credit, balance=0)
        for key in COUNT_KEYS:
            self.assertEqual(idle[key], idle_disabled[key])
        self.assertEqual(idle["increases"], 0)
        self.assertEqual(idle["credit_failures"], 0)
        self.assertEqual(idle["delivery_failures"], 0)
        self.assertEqual(idle["zero_balance_failures"], 0)
        self.assertEqual(idle["control_failures"][0]["expected"]["total"], 6999)
        self.assertIs(idle["passed"], False)
        self.assertIs(run(quote_corrected, balance=0)["passed"], True)

    def test_disabled_credit_fails_the_seventy_euro_control(self):
        result = run(quote_disabled_credit)
        seventy = result["control_failures"][0]
        self.assertEqual((seventy["subtotal"], seventy["balance"]), (7000, 1))
        self.assertEqual(seventy["expected"], policy_receipt(7000, 1, 6000, 600))
        self.assertEqual(seventy["expected"]["total"], 6999)
        self.assertEqual(
            seventy["actual"],
            {"subtotal": 7000, "credit": 0, "shipping": 0, "total": 7000},
        )
        self.assertEqual(result["delivery_failures"], 0)
        self.assertEqual(result["credit_failures"], 10000)

    def test_short_credit_is_a_measured_failure(self):
        result = run(quote_short_credit, balance=500)
        self.assertEqual(result["credit_failures"], 10000)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["delivery_failures"], 0)
        self.assertEqual(result["first_policy_failure"]["after"]["subtotal"], 1)
        self.assertEqual(result["first_policy_failure"]["after"]["credit"], 0)
        self.assertIs(result["passed"], False)

    def test_free_shipping_still_owes_the_fee_below_threshold(self):
        result = run(quote_free_shipping)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["credit_failures"], 0)
        self.assertEqual(result["delivery_failures"], 5999)
        self.assertEqual(result["zero_balance_failures"], 5999)
        self.assertEqual(
            result["first_policy_failure"]["before"],
            {"subtotal": 1, "credit": 0, "shipping": 600, "total": 601},
        )
        self.assertEqual(
            result["first_policy_failure"]["after"],
            {"subtotal": 1, "credit": 1, "shipping": 0, "total": 0},
        )
        by_pair = {
            (item["subtotal"], item["balance"]): item
            for item in result["control_failures"]
        }
        self.assertEqual(set(by_pair), {(1, 100), (5999, 1)})
        order = by_pair[(5999, 1)]
        self.assertEqual(order["expected"], policy_receipt(5999, 1, 6000, 600))
        self.assertEqual(order["expected"]["total"], 6598)
        self.assertEqual(
            order["actual"],
            {"subtotal": 5999, "credit": 1, "shipping": 0, "total": 5998},
        )
        self.assertIs(result["passed"], False)

    def test_hardcoded_sixty_moves_with_the_threshold(self):
        hidden = run(quote_hardcoded_sixty)
        self.assertIs(hidden["passed"], True)
        self.assertEqual(hidden["increases"], 0)
        self.assertEqual(hidden["delivery_failures"], 0)

        partial = run(quote_hardcoded_sixty, balance=243)
        self.assertEqual(partial["increases"], 242)
        self.assertEqual(partial["delivery_failures"], 242)
        self.assertEqual(partial["first_increase"]["after"]["subtotal"], 6001)
        self.assertEqual(partial["first_increase"]["after"]["total"], 6358)
        self.assertNotEqual(partial["first_policy_failure"]["after"]["subtotal"], 5999)

        moved = run(quote_hardcoded_sixty, threshold=7537, balance=243)
        self.assertEqual(moved["increases"], 243)
        self.assertEqual(moved["first_increase"]["after"]["subtotal"], 7537)
        self.assertEqual(moved["first_increase"]["before"]["total"], 7537)
        self.assertEqual(moved["first_increase"]["after"]["total"], 7894)
        self.assertIs(moved["passed"], False)
        self.assertNotEqual(moved["first_increase"]["after"]["subtotal"], 6000)
        self.assertIs(
            run(quote_corrected, threshold=7537, balance=243)["passed"],
            True,
        )

    def test_same_quote_changes_with_settings(self):
        low = run(quote_faulty, threshold=6000, balance=1, fee=600)
        high = run(quote_faulty, threshold=7537, balance=243, fee=600)
        self.assertEqual(low["increases"], 1)
        self.assertEqual(high["increases"], 243)
        self.assertNotEqual(
            low["first_increase"]["after"]["subtotal"],
            high["first_increase"]["after"]["subtotal"],
        )

    def test_exact_threshold_boundaries(self):
        def at_points(points):
            def quote(subtotal, balance, threshold, fee, /):
                credit = min(balance, subtotal)
                if subtotal in points(threshold):
                    shipping = fee if subtotal >= threshold else 0
                else:
                    shipping = 0 if subtotal >= threshold else fee
                return {
                    "subtotal": subtotal,
                    "credit": credit,
                    "shipping": shipping,
                    "total": subtotal - credit + shipping,
                }

            return quote

        only_previous = at_points(lambda threshold: {threshold - 1})
        only_threshold = at_points(lambda threshold: {threshold})
        only_next = at_points(lambda threshold: {threshold + 1})

        previous = run(only_previous)
        self.assertEqual(previous["delivery_failures"], 1)
        self.assertEqual(previous["increases"], 0)
        self.assertEqual(previous["first_policy_failure"]["after"]["subtotal"], 5999)
        self.assertEqual(previous["first_policy_failure"]["after"]["shipping"], 0)
        self.assertEqual(previous["first_policy_failure"]["after"]["total"], 5998)
        self.assertEqual(previous["first_policy_failure"]["before"]["total"], 6599)

        exact = run(only_threshold)
        self.assertEqual(exact["increases"], 1)
        self.assertEqual(exact["delivery_failures"], 1)
        self.assertEqual(exact["first_increase"]["after"]["subtotal"], 6000)
        self.assertEqual(exact["first_increase"]["after"]["total"], 6599)

        nxt = run(only_next)
        self.assertEqual(nxt["increases"], 1)
        self.assertEqual(nxt["delivery_failures"], 1)
        self.assertEqual(nxt["first_increase"]["after"]["subtotal"], 6001)
        self.assertEqual(nxt["first_increase"]["after"]["total"], 6600)

        self.assertIs(run(only_previous, threshold=1)["passed"], True)
        self.assertIs(run(only_next, threshold=10000)["passed"], True)
        top = run(only_threshold, threshold=10000)
        self.assertEqual(top["first_policy_failure"]["after"]["subtotal"], 10000)
        below_top = run(only_previous, threshold=10000)
        self.assertEqual(below_top["first_policy_failure"]["after"]["subtotal"], 9999)

    def test_reordered_fields_still_pass(self):
        def quote(subtotal, balance, threshold, fee, /):
            credit = min(balance, subtotal)
            shipping = 0 if subtotal >= threshold else fee
            total = subtotal - credit + shipping
            return {
                "total": total,
                "shipping": shipping,
                "credit": credit,
                "subtotal": subtotal,
            }

        self.assertIs(run(quote)["passed"], True)

    def test_balance_larger_than_goods_is_capped(self):
        result = run(quote_corrected, balance=5000)
        self.assertIs(result["passed"], True)
        self.assertEqual(result["credit_failures"], 0)
        self.assertEqual(result["control_failures"], [])
        self.assertEqual(run(quote_faulty, balance=0)["increases"], 0)
        self.assertIs(run(quote_corrected, balance=0)["passed"], True)


class TestControls(unittest.TestCase):
    def test_control_failures_do_not_change_main_counts(self):
        def quote(subtotal, balance, threshold, fee, /):
            credit = min(balance, subtotal) if balance in (0, 1) else 0
            shipping = 0 if subtotal >= threshold else fee
            return {
                "subtotal": subtotal,
                "credit": credit,
                "shipping": shipping,
                "total": subtotal - credit + shipping,
            }

        result = run(quote, balance=1)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["credit_failures"], 0)
        self.assertEqual(result["delivery_failures"], 0)
        self.assertEqual(result["zero_balance_failures"], 0)
        self.assertEqual(result["scanned"], 10000)
        pairs = [(item["subtotal"], item["balance"]) for item in result["control_failures"]]
        self.assertEqual(pairs, [(6000, 2), (6000, 500), (1, 100)])
        capped = next(item for item in result["control_failures"] if item["balance"] == 100)
        self.assertEqual(capped["expected"], policy_receipt(1, 100, 6000, 600))
        self.assertEqual(capped["expected"]["credit"], 1)
        self.assertEqual(capped["expected"]["total"], 600)
        wide = next(item for item in result["control_failures"] if item["balance"] == 500)
        self.assertEqual(wide["expected"]["credit"], 500)
        self.assertIs(result["passed"], False)

    def test_zero_balance_failures_are_independent(self):
        def quote(subtotal, balance, threshold, fee, /):
            credit = min(balance, subtotal)
            if balance == 0 and subtotal < threshold:
                shipping = 0
            else:
                shipping = 0 if subtotal >= threshold else fee
            return {
                "subtotal": subtotal,
                "credit": credit,
                "shipping": shipping,
                "total": subtotal - credit + shipping,
            }

        result = run(quote, balance=1)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 0)
        self.assertEqual(result["credit_failures"], 0)
        self.assertEqual(result["delivery_failures"], 0)
        self.assertEqual(result["control_failures"], [])
        self.assertEqual(result["zero_balance_failures"], 5999)
        self.assertIs(result["passed"], False)

    def test_zeroed_receipts_check_every_control_expectation(self):
        def quote(subtotal, balance, threshold, fee, /):
            del balance, threshold, fee
            return {
                "subtotal": subtotal,
                "credit": 0,
                "shipping": 0,
                "total": subtotal,
            }

        result = run(quote)
        self.assertEqual(result["credit_failures"], 10000)
        self.assertEqual(result["delivery_failures"], 5999)
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["scanned"], 10000)
        seen = {(item["subtotal"], item["balance"]) for item in result["control_failures"]}
        self.assertNotIn((6000, 0), seen)
        self.assertEqual(
            seen,
            {(7000, 1), (6000, 1), (6000, 2), (6000, 500), (1, 100), (5999, 1), (6001, 1)},
        )
        for item in result["control_failures"]:
            self.assertEqual(set(item), {"subtotal", "balance", "expected", "actual"})
            self.assertEqual(
                item["expected"],
                policy_receipt(item["subtotal"], item["balance"], 6000, 600),
            )
            self.assertEqual(
                item["actual"],
                {
                    "subtotal": item["subtotal"],
                    "credit": 0,
                    "shipping": 0,
                    "total": item["subtotal"],
                },
            )
            self.assertEqual(item["expected"]["shipping"], 0 if item["subtotal"] >= 6000 else 600)

    def test_balances_passed_to_quote_are_the_sweep_zero_and_controls(self):
        seen = set()

        def quote(subtotal, balance, threshold, fee, /):
            seen.add(balance)
            return quote_corrected(subtotal, balance, threshold, fee)

        result = run(quote, balance=7)
        self.assertIs(result["passed"], True)
        self.assertEqual(seen, {7, 0, 1, 2, 100, 500})

    def test_call_counts_dedup_and_skip_out_of_range_subtotals(self):
        expected_calls = {
            6000: 20008,
            7000: 20007,
            1: 20007,
            10000: 20007,
            6999: 20007,
        }
        for threshold, calls in expected_calls.items():
            with self.subTest(threshold=threshold):
                box = {"n": 0, "subtotals": []}
                compare_calls = []

                def quote(subtotal, balance, threshold_arg, fee, /, box=box):
                    box["n"] += 1
                    box["subtotals"].append(subtotal)
                    return quote_corrected(subtotal, balance, threshold_arg, fee)

                def compare(before, after, /, compare_calls=compare_calls):
                    compare_calls.append(before["subtotal"])
                    return compare_no_increase(before, after)

                result = run(quote, compare, threshold=threshold, balance=1)
                self.assertEqual(result["scanned"], 10000)
                self.assertIs(result["passed"], True)
                self.assertEqual(box["n"], calls)
                self.assertEqual(compare_calls, list(range(1, 10001)))
                self.assertNotIn(0, box["subtotals"])
                self.assertNotIn(10001, box["subtotals"])
                self.assertEqual(min(box["subtotals"]), 1)
                self.assertEqual(max(box["subtotals"]), 10000)

        dedup = run(quote_faulty, threshold=7000, balance=1)
        pairs = [(item["subtotal"], item["balance"]) for item in dedup["control_failures"]]
        self.assertEqual(pairs.count((7000, 1)), 1)
        self.assertEqual(dedup["delivery_failures"], 1)
        self.assertEqual(dedup["increases"], 1)
        self.assertEqual(dedup["scanned"], 10000)


class TestComparisonAndCopies(unittest.TestCase):
    def test_wrong_comparison_does_not_replace_independent_checks(self):
        hidden = run(quote_faulty, compare_always_true)
        self.assertEqual(hidden["comparison_failures"], 0)
        self.assertIsNone(hidden["first_comparison_failure"])
        self.assertEqual(hidden["increases"], 1)
        self.assertEqual(hidden["delivery_failures"], 1)
        self.assertIs(hidden["passed"], False)

        rejected = run(quote_corrected, compare_always_false)
        self.assertEqual(rejected["comparison_failures"], 10000)
        self.assertEqual(rejected["increases"], 0)
        self.assertEqual(rejected["credit_failures"], 0)
        self.assertEqual(rejected["delivery_failures"], 0)
        self.assertEqual(rejected["zero_balance_failures"], 0)
        self.assertEqual(rejected["control_failures"], [])
        self.assertEqual(rejected["first_comparison_failure"]["before"]["subtotal"], 1)
        self.assertEqual(rejected["first_comparison_failure"]["before"]["total"], 601)
        self.assertEqual(rejected["first_comparison_failure"]["after"]["credit"], 1)
        self.assertEqual(rejected["first_comparison_failure"]["after"]["total"], 600)
        self.assertIs(rejected["passed"], False)

        inverted = run(quote_faulty, compare_inverted)
        self.assertEqual(inverted["increases"], 1)
        self.assertEqual(inverted["comparison_failures"], 9999)
        self.assertEqual(
            inverted["first_comparison_failure"]["after"]["subtotal"],
            1,
        )
        self.assertEqual(inverted["first_increase"]["after"]["subtotal"], 6000)

        disabled = run(quote_disabled_credit, compare_always_true)
        self.assertEqual(disabled["increases"], 0)
        self.assertEqual(disabled["comparison_failures"], 0)
        self.assertEqual(disabled["credit_failures"], 10000)
        self.assertIs(disabled["passed"], False)

    def test_compare_receives_copies(self):
        observed = []
        holders = []

        def compare(before, after, /):
            observed.append((before["total"], after["total"], after["credit"]))
            holders.append((before, after))
            before["total"] = 0
            after["total"] = 10**9
            after["credit"] = 0
            return False

        result = run(quote_corrected, compare)
        self.assertEqual(observed[0], (601, 600, 1))
        self.assertEqual(result["increases"], 0)
        self.assertEqual(result["comparison_failures"], 10000)
        example = result["first_comparison_failure"]
        self.assertEqual(example["before"]["total"], 601)
        self.assertEqual(example["after"]["total"], 600)
        self.assertEqual(example["after"]["credit"], 1)
        self.assertIsNot(example["before"], holders[0][0])
        self.assertIsNot(example["after"], holders[0][1])
        self.assertIs(result["passed"], False)

    def test_shared_quote_dict_does_not_corrupt_saved_receipts(self):
        box = {}

        def quote(subtotal, balance, threshold, fee, /):
            del balance
            shipping = 0 if subtotal >= threshold else fee
            box.clear()
            box.update(
                {
                    "subtotal": subtotal,
                    "credit": 0,
                    "shipping": shipping,
                    "total": subtotal + shipping,
                }
            )
            return box

        result = run(quote)
        self.assertEqual(result["credit_failures"], 10000)
        self.assertEqual(result["first_policy_failure"]["after"]["subtotal"], 1)
        self.assertEqual(result["first_policy_failure"]["after"]["credit"], 0)
        self.assertEqual(result["first_policy_failure"]["after"]["shipping"], 600)
        self.assertEqual(result["first_policy_failure"]["after"]["total"], 601)
        first_control = result["control_failures"][0]
        self.assertEqual(first_control["subtotal"], 7000)
        self.assertEqual(first_control["actual"]["subtotal"], 7000)
        self.assertEqual(first_control["actual"]["total"], 7000)
        self.assertEqual(first_control["expected"]["total"], 6999)

    def test_examples_are_json_compatible(self):
        result = run(quote_faulty)
        restored = json.loads(json.dumps(result))
        self.assertEqual(restored["scanned"], 10000)
        self.assertEqual(restored["first_increase"]["after"]["total"], 6599)
        self.assertEqual(restored["first_increase"]["before"]["total"], 6000)
        self.assertIs(result["passed"], False)
        self.assertEqual(restored["passed"], False)
        self.assertEqual(len(restored["control_failures"]), 3)
        for example_key in (
            "first_increase",
            "first_comparison_failure",
            "first_policy_failure",
        ):
            example = result[example_key]
            self.assertEqual(set(example), {"before", "after"})
            for side in ("before", "after"):
                self.assertEqual(
                    set(example[side]),
                    {"subtotal", "credit", "shipping", "total"},
                )
                for value in example[side].values():
                    self.assertIs(type(value), int)

    def test_reference_before_is_not_taken_from_the_candidate(self):
        # The faulty quote would put the credit on every selected-balance call.
        # The saved before receipt still has no credit and no delivery fee.
        result = run(quote_faulty)
        self.assertEqual(result["first_increase"]["before"], before_receipt(6000, 6000, 600))
        self.assertEqual(result["first_increase"]["before"]["credit"], 0)
        self.assertNotEqual(
            result["first_increase"]["before"],
            result["first_increase"]["after"],
        )


if __name__ == "__main__":
    unittest.main()
