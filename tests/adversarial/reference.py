"""Independent cent arithmetic for the adversarial suite.

Formulas are transcribed from the checkout rule in the project brief:

    amount due = subtotal - min(balance, subtotal) + (fee if subtotal < threshold else 0)

The before-credit receipt uses no credit and the same delivery rule on the
unmodified subtotal. The faulty first repair applies credit, then decides
delivery on goods after that credit. Nothing here imports the verifier or the
application.
"""

SCAN_START = 1
SCAN_STOP = 10000


def credit_due(balance, subtotal):
    if balance < subtotal:
        return balance
    return subtotal


def shipping_due(subtotal, threshold, fee):
    if subtotal >= threshold:
        return 0
    return fee


def receipt(subtotal, credit, shipping):
    return {
        "subtotal": subtotal,
        "credit": credit,
        "shipping": shipping,
        "total": subtotal - credit + shipping,
    }


def before_receipt(subtotal, threshold, fee):
    return receipt(subtotal, 0, shipping_due(subtotal, threshold, fee))


def policy_receipt(subtotal, balance, threshold, fee):
    """Full face-value credit and free delivery at or above the threshold."""
    return receipt(
        subtotal,
        credit_due(balance, subtotal),
        shipping_due(subtotal, threshold, fee),
    )


def net_goods_receipt(subtotal, balance, threshold, fee):
    """Credit applied, then free delivery decided on the reduced goods value."""
    credit = credit_due(balance, subtotal)
    reduced = subtotal - credit
    shipping = 0 if reduced >= threshold else fee
    return receipt(subtotal, credit, shipping)


def control_pairs(threshold):
    """The extra orders named in the frozen verifier contract, in that order."""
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
    for subtotal, balance in requested:
        if subtotal < SCAN_START or subtotal > SCAN_STOP:
            continue
        pair = (subtotal, balance)
        if pair in seen:
            continue
        seen.add(pair)
        unique.append(pair)
    return unique


def domain_report(quote, threshold, balance, fee):
    """Measure one candidate from the formulas above. Ignores ``compare``.

    ``passed`` here means the credit rule, the pre-credit delivery rule, the
    zero-balance control and the frozen extra orders all hold. It is not a
    call to the production verifier.
    """
    increases = 0
    credit_failures = 0
    delivery_failures = 0
    zero_balance_failures = 0
    first_increase = None
    first_policy_failure = None
    for subtotal in range(SCAN_START, SCAN_STOP + 1):
        before = before_receipt(subtotal, threshold, fee)
        after = quote(subtotal, balance, threshold, fee)
        expected = policy_receipt(subtotal, balance, threshold, fee)
        if after["total"] > before["total"]:
            increases += 1
            if first_increase is None:
                first_increase = {"before": dict(before), "after": dict(after)}
        credit_bad = after["credit"] != expected["credit"]
        delivery_bad = after["shipping"] != expected["shipping"]
        if credit_bad:
            credit_failures += 1
        if delivery_bad:
            delivery_failures += 1
        if (credit_bad or delivery_bad) and first_policy_failure is None:
            first_policy_failure = {"before": dict(before), "after": dict(after)}
        if quote(subtotal, 0, threshold, fee) != before:
            zero_balance_failures += 1
    controls = []
    for subtotal, pair_balance in control_pairs(threshold):
        actual = quote(subtotal, pair_balance, threshold, fee)
        expected = policy_receipt(subtotal, pair_balance, threshold, fee)
        if actual != expected:
            controls.append((subtotal, pair_balance))
    passed = (
        increases == 0
        and credit_failures == 0
        and delivery_failures == 0
        and zero_balance_failures == 0
        and not controls
    )
    return {
        "increases": increases,
        "credit_failures": credit_failures,
        "delivery_failures": delivery_failures,
        "zero_balance_failures": zero_balance_failures,
        "first_increase": first_increase,
        "first_policy_failure": first_policy_failure,
        "control_pairs": controls,
        "passed": passed,
    }


def net_goods_closed(threshold, balance, fee):
    """Closed count of the post-credit delivery window, derived separately.

    Above the threshold the reduced goods value is ``subtotal - min(balance,
    subtotal)``. That stays below the threshold only for
    ``threshold <= subtotal < threshold + balance``, clipped to 1..10000.
    A zero fee charges nothing on either side of the rule, so the window
    does not change the receipt.
    """
    last = threshold + balance - 1
    if last > SCAN_STOP:
        last = SCAN_STOP
    if fee == 0 or last < threshold:
        return {"increases": 0, "delivery_failures": 0, "first_increase": None}
    delivery_failures = last - threshold + 1
    increases = 0
    first_increase = None
    for subtotal in range(threshold, last + 1):
        credit = subtotal if subtotal <= balance else balance
        if fee > credit:
            increases += 1
            if first_increase is None:
                first_increase = subtotal
    return {
        "increases": increases,
        "delivery_failures": delivery_failures,
        "first_increase": first_increase,
    }


def generated_settings(count=6, seed=20261218):
    """Deterministic threshold, balance and fee triples inside the legal ranges."""
    modulus = 2 ** 31
    state = seed
    rows = []
    while len(rows) < count:
        state = (1103515245 * state + 12345) % modulus
        threshold = 1 + (state % 10000)
        state = (1103515245 * state + 12345) % modulus
        balance = state % 10001
        state = (1103515245 * state + 12345) % modulus
        fee = state % 10001
        rows.append((threshold, balance, fee))
    return tuple(rows)
