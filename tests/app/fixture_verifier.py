"""FIXTURE ONLY. A small stand-in shaped like the frozen verifier contract.

It exists so app tests and a labeled development preview can run before the
production verifier (owned by Agent B) is merged. It is not the verifier.
"""


def _reference(s, b, t, f):
    credit = min(b, s)
    shipping = 0 if s >= t else f
    return {"subtotal": s, "credit": credit, "shipping": shipping, "total": s - credit + shipping}


def verify(quote, compare, *, threshold, balance, fee):
    out = {"scanned": 0, "increases": 0, "first_increase": None, "comparison_failures": 0,
           "first_comparison_failure": None, "credit_failures": 0, "delivery_failures": 0,
           "first_policy_failure": None, "zero_balance_failures": 0, "control_failures": []}
    for s in range(1, 10001):
        before = _reference(s, 0, threshold, fee)
        after = quote(s, balance, threshold, fee)
        if after["total"] != after["subtotal"] - after["credit"] + after["shipping"] or after["subtotal"] != s:
            raise ValueError("incoherent receipt")
        example = {"before": before, "after": after}
        expected = _reference(s, balance, threshold, fee)
        if after["total"] > before["total"]:
            out["increases"] += 1
            out["first_increase"] = out["first_increase"] or example
        answer = compare(dict(before), dict(after))
        if type(answer) is not bool:
            raise ValueError("comparison must return a boolean")
        if not answer:
            out["comparison_failures"] += 1
            out["first_comparison_failure"] = out["first_comparison_failure"] or example
        bad_credit, bad_delivery = after["credit"] != expected["credit"], after["shipping"] != expected["shipping"]
        out["credit_failures"] += bad_credit
        out["delivery_failures"] += bad_delivery
        if bad_credit or bad_delivery:
            out["first_policy_failure"] = out["first_policy_failure"] or example
        if quote(s, 0, threshold, fee) != before:
            out["zero_balance_failures"] += 1
        out["scanned"] += 1
    pairs = [(7000, 1), (threshold, 1), (threshold, 0), (threshold, 2), (threshold, 500), (1, 100),
             (threshold - 1, 1), (threshold + 1, 1)]
    for s, b in dict.fromkeys(pairs):
        if 1 <= s <= 10000:
            expected, actual = _reference(s, b, threshold, fee), quote(s, b, threshold, fee)
            if actual != expected:
                out["control_failures"].append({"subtotal": s, "balance": b, "expected": expected, "actual": actual})
    out["passed"] = not any(out[k] for k in ("increases", "comparison_failures", "credit_failures",
                                             "delivery_failures", "zero_balance_failures")) and not out["control_failures"]
    return out
