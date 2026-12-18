import importlib.util
import unittest

import helpers  # noqa: F401  (puts the repository root on sys.path)
from app import patch
from app.exprlang import Comparison, Expression, ExprError
from app.money import fmt, parse_money

BASELINE = (helpers.ROOT / "shop" / "pricing.py").read_text(encoding="utf-8")


class MoneyTests(unittest.TestCase):
    def test_parse_and_format(self):
        self.assertEqual(parse_money("60"), 6000)
        self.assertEqual(parse_money("€75.37"), 7537)
        self.assertEqual(parse_money("0.01"), 1)
        self.assertEqual(parse_money("2,4"), 240)
        self.assertEqual(fmt(6599), "€65.99")
        self.assertEqual(fmt(-1), "−€0.01")

    def test_rejects_bad_amounts(self):
        for bad in ("1.234", "-1", "abc", "", "1e3", True, 1.5):
            with self.assertRaises(ValueError):
                parse_money(bad)


class ExpressionTests(unittest.TestCase):
    def test_allowed(self):
        e = Expression("min(balance, subtotal) + 0 - 0", ("balance", "subtotal"))
        self.assertEqual(e.evaluate({"balance": 243, "subtotal": 100}), 100)

    def test_rejects_everything_else(self):
        for bad in ("__import__('os')", "subtotal * 2", "open('x')", "subtotal if 1 else 2", "balance.real",
                    "1.5", "True", "abs(balance)", "min(balance)", "unknown", "subtotal ** 2", "lambda: 1",
                    "[1][0]", "min(*[1,2])", "balance; 1", "subtotal < 3", "'a'", "x" * 500, "min(a=1, b=2)"):
            with self.assertRaises(ExprError, msg=bad):
                Expression(bad, ("balance", "subtotal"))


class ComparisonTests(unittest.TestCase):
    def test_expected_interpretation(self):
        c = Comparison("after.total ≤ before.total")
        self.assertEqual(c.probe(), {"lower": True, "equal": True, "higher": False, "small_basket": True})

    def test_always_passing_check_is_detectable(self):
        self.assertTrue(Comparison("after.total >= before.total - 100000").probe()["higher"])
        self.assertTrue(Comparison("after.subtotal == before.subtotal").probe()["higher"])

    def test_must_reference_both_receipts_and_be_one_comparison(self):
        for bad in ("after.total <= 6000", "before.total >= 0", "after.total", "1 < after.total < before.total",
                    "after.total <= before.total and 1", "after.secret <= before.total", "other.total <= before.total",
                    "after.total.real <= before.total"):
            with self.assertRaises(ExprError, msg=bad):
                Comparison(bad)


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.shell = patch.Shell(BASELINE)

    def test_parity_with_trusted_python_source(self):
        """The interpreter and the real Python file agree on trusted fixtures."""
        spec = importlib.util.spec_from_file_location("trusted_pricing", helpers.ROOT / "shop" / "pricing.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        interpreted = self.shell.compile(BASELINE)
        for args in ((6000, 1, 6000, 600), (5999, 0, 6000, 600), (1, 100, 6000, 600), (10000, 500, 7537, 0)):
            self.assertEqual(interpreted(*args), module.quote(*args))

    def test_first_implementation_reproduces_the_bill(self):
        source = self.shell.replace(BASELINE, {"credit": "min(balance, subtotal)"}, {"credit"})
        self.assertEqual(self.shell.compile(source)(6000, 1, 6000, 600),
                         {"subtotal": 6000, "credit": 1, "shipping": 600, "total": 6599})
        fixed = self.shell.replace(source, {"delivery_basis": "subtotal"}, {"credit", "delivery_basis"})
        self.assertEqual(self.shell.compile(fixed)(6000, 1, 6000, 600)["total"], 5999)

    def test_unauthorized_or_unknown_target_rejected(self):
        with self.assertRaises(patch.PatchError):
            self.shell.replace(BASELINE, {"delivery_basis": "subtotal"}, {"credit"})
        with self.assertRaises(patch.PatchError):
            self.shell.replace(BASELINE, {"shipping": "0"}, {"credit", "delivery_basis"})
        with self.assertRaises(patch.PatchError):
            self.shell.replace(BASELINE, {"credit": "0\n    shipping = 0"}, {"credit"})

    def test_edits_outside_authorized_lines_rejected(self):
        for tampered in (BASELINE.replace("else fee", "else 0"), BASELINE + "import os\n",
                         BASELINE.replace("credit = 0", "credit = 0  # x"),
                         BASELINE.replace("credit = 0", "credit = __import__('os').getpid()")):
            with self.assertRaises(patch.PatchError):
                self.shell.compile(tampered)


if __name__ == "__main__":
    unittest.main()
