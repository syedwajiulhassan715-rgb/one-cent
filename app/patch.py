"""Restricted patch engine for shop/pricing.py.

Only the right-hand sides of two assignment lines may change. Everything else in
the file is an immutable shell. The staged file is re-read from disk, matched
against the shell, and its two expressions are interpreted by app.exprlang.
The preview, the diff and the verifier callback all come from that same text.
"""
import difflib
import hashlib
import re

from .exprlang import Expression, ExprError

TARGETS = ("credit", "delivery_basis")
NAMES = {
    "credit": ("subtotal", "balance", "threshold", "fee"),
    "delivery_basis": ("subtotal", "balance", "threshold", "fee", "credit"),
}


class PatchError(ValueError):
    pass


def source_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Shell:
    """The immutable part of pricing.py, derived from the trusted baseline."""

    def __init__(self, baseline):
        pattern = r"^(    credit = )(.+)\n((?:.*\n)*?)(    delivery_basis = )(.+)\n"
        found = list(re.finditer(pattern, baseline, flags=re.MULTILINE))
        if len(found) != 1:
            raise PatchError("Baseline pricing source does not have the expected editable lines")
        m = found[0]
        self.parts = (baseline[:m.start()] + m.group(1), "\n" + m.group(3) + m.group(4), "\n" + baseline[m.end():])
        self._match = re.compile(
            re.escape(self.parts[0]) + r"([^\n]+)" + re.escape(self.parts[1]) + r"([^\n]+)" + re.escape(self.parts[2]))

    def expressions(self, source):
        """Return validated {target: Expression}. Reject any edit outside the two lines."""
        m = self._match.fullmatch(source)
        if not m:
            raise PatchError("Source differs from the pricing shell outside the authorized expressions")
        try:
            return {t: Expression(m.group(i + 1), NAMES[t]) for i, t in enumerate(TARGETS)}
        except ExprError as exc:
            raise PatchError(str(exc)) from None

    def render(self, credit, delivery_basis):
        return self.parts[0] + credit + self.parts[1] + delivery_basis + self.parts[2]

    def replace(self, source, replacements, authorized):
        """Apply expression replacements. Everything is validated before any text is produced."""
        if not isinstance(replacements, dict) or not replacements:
            raise PatchError("Provide at least one replacement")
        for target in replacements:
            if target not in TARGETS:
                raise PatchError(f"{target!r} is not an editable expression. Editable: {', '.join(TARGETS)}")
            if target not in authorized:
                raise PatchError(f"Editing {target!r} is not authorized. Authorized now: {', '.join(sorted(authorized))}")
        current = {t: e.text for t, e in self.expressions(source).items()}
        for target, text in replacements.items():
            try:
                current[target] = Expression(text, NAMES[target]).text
            except ExprError as exc:
                raise PatchError(f"{target}: {exc}") from None
        return self.render(current["credit"], current["delivery_basis"])

    def compile(self, source):
        """Build quote(subtotal, balance, threshold, fee) by interpreting the validated source."""
        exprs = self.expressions(source)

        def quote(subtotal, balance, threshold, fee):
            env = {"subtotal": subtotal, "balance": balance, "threshold": threshold, "fee": fee}
            credit = exprs["credit"].evaluate(env)
            env["credit"] = credit
            delivery_basis = exprs["delivery_basis"].evaluate(env)
            shipping = 0 if delivery_basis >= threshold else fee
            total = subtotal - credit + shipping
            return {"subtotal": subtotal, "credit": credit, "shipping": shipping, "total": total}

        return quote


def unified_diff(old, new, name="shop/pricing.py"):
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "a/" + name, "b/" + name))
