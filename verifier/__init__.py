"""Protected integer-cent checkout verifier.

``verify`` is the only public entry point. It scans subtotals 1 through 10000
and never imports the shop or the agent.
"""

_FIELDS = ("subtotal", "credit", "shipping", "total")
_FIELD_SET = set(_FIELDS)


def verify(quote, compare, *, threshold, balance, fee):
    """Return the sweep report for one balance and one delivery policy.

    Amounts are integer cents. A malformed receipt, a non-boolean comparison
    or any callback exception raises ValueError and does not return a pass.
    """
    _require_cents("threshold", threshold, 1, 10000)
    _require_cents("balance", balance, 0, 10000)
    _require_cents("fee", fee, 0, 10000)
    if not callable(quote):
        raise ValueError("quote must be callable")
    if not callable(compare):
        raise ValueError("compare must be callable")

    increases = 0
    first_increase = None
    comparison_failures = 0
    first_comparison_failure = None
    credit_failures = 0
    delivery_failures = 0
    first_policy_failure = None
    zero_balance_failures = 0
    scanned = 0

    for subtotal in range(1, 10001):
        scanned += 1
        before = _policy_receipt(subtotal, 0, threshold, fee)
        after = _call_quote(quote, subtotal, balance, threshold, fee)

        if after["total"] > before["total"]:
            increases += 1
            if first_increase is None:
                first_increase = _example(before, after)

        verdict = _call_compare(compare, before, after)
        if verdict is False:
            comparison_failures += 1
            if first_comparison_failure is None:
                first_comparison_failure = _example(before, after)

        expected_credit = balance if balance < subtotal else subtotal
        expected_shipping = 0 if subtotal >= threshold else fee
        credit_bad = after["credit"] != expected_credit
        delivery_bad = after["shipping"] != expected_shipping
        if credit_bad:
            credit_failures += 1
        if delivery_bad:
            delivery_failures += 1
        if (credit_bad or delivery_bad) and first_policy_failure is None:
            first_policy_failure = _example(before, after)

        zero_after = _call_quote(quote, subtotal, 0, threshold, fee)
        if zero_after != before:
            zero_balance_failures += 1

    control_failures = _control_failures(quote, threshold, fee)
    passed = (
        increases == 0
        and comparison_failures == 0
        and credit_failures == 0
        and delivery_failures == 0
        and zero_balance_failures == 0
        and control_failures == []
    )
    return {
        "scanned": scanned,
        "increases": increases,
        "first_increase": first_increase,
        "comparison_failures": comparison_failures,
        "first_comparison_failure": first_comparison_failure,
        "credit_failures": credit_failures,
        "delivery_failures": delivery_failures,
        "first_policy_failure": first_policy_failure,
        "zero_balance_failures": zero_balance_failures,
        "control_failures": control_failures,
        "passed": passed,
    }


def _require_cents(name, value, low, high):
    if type(value) is not int:
        raise ValueError("{0} must be an integer number of cents".format(name))
    if value < low or value > high:
        raise ValueError("{0} must be from {1} through {2}".format(name, low, high))


def _call_quote(quote, subtotal, balance, threshold, fee):
    try:
        raw = quote(subtotal, balance, threshold, fee)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("quote failed: {0}".format(exc)) from exc
    return _validated_copy(raw, subtotal, balance)


def _call_compare(compare, before, after):
    try:
        verdict = compare(_copy(before), _copy(after))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("compare failed: {0}".format(exc)) from exc
    if type(verdict) is not bool:
        raise ValueError("compare must return a boolean")
    return verdict


def _validated_copy(raw, subtotal, balance):
    if type(raw) is not dict:
        raise ValueError("receipt must be a dict")
    if set(raw) != _FIELD_SET:
        raise ValueError(
            "receipt must contain exactly subtotal, credit, shipping and total"
        )
    values = {}
    for name in _FIELDS:
        value = raw[name]
        if type(value) is not int:
            raise ValueError("{0} must be an integer number of cents".format(name))
        if value < 0:
            raise ValueError("{0} must be nonnegative".format(name))
        values[name] = value
    if values["subtotal"] != subtotal:
        raise ValueError("receipt subtotal must match the requested subtotal")
    if values["credit"] > subtotal or values["credit"] > balance:
        raise ValueError("credit must not exceed subtotal or balance")
    expected_total = values["subtotal"] - values["credit"] + values["shipping"]
    if values["total"] != expected_total:
        raise ValueError("total must equal subtotal minus credit plus shipping")
    return values


def _policy_receipt(subtotal, balance, threshold, fee):
    credit = balance if balance < subtotal else subtotal
    shipping = 0 if subtotal >= threshold else fee
    return {
        "subtotal": subtotal,
        "credit": credit,
        "shipping": shipping,
        "total": subtotal - credit + shipping,
    }


def _control_pairs(threshold):
    requested = (
        (7000, 1),
        (threshold, 1),
        (threshold, 0),
        (threshold, 2),
        (threshold, 500),
        (1, 100),
        (threshold - 1, 1),
        (threshold + 1, 1),
    )
    unique = []
    seen = set()
    for subtotal, pair_balance in requested:
        if subtotal < 1 or subtotal > 10000:
            continue
        pair = (subtotal, pair_balance)
        if pair in seen:
            continue
        seen.add(pair)
        unique.append(pair)
    return unique


def _control_failures(quote, threshold, fee):
    failures = []
    for subtotal, pair_balance in _control_pairs(threshold):
        actual = _call_quote(quote, subtotal, pair_balance, threshold, fee)
        expected = _policy_receipt(subtotal, pair_balance, threshold, fee)
        if actual != expected:
            failures.append(
                {
                    "subtotal": subtotal,
                    "balance": pair_balance,
                    "expected": expected,
                    "actual": _copy(actual),
                }
            )
    return failures


def _copy(receipt):
    return {
        "subtotal": receipt["subtotal"],
        "credit": receipt["credit"],
        "shipping": receipt["shipping"],
        "total": receipt["total"],
    }


def _example(before, after):
    return {"before": _copy(before), "after": _copy(after)}
