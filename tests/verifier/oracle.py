"""Independent receipt arithmetic for verifier tests.

The formulas here are the frozen policy, not a candidate quote and not the
checker under test. Amounts are integer cents.
"""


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
    """No credit, delivery decided on the unmodified subtotal."""
    return receipt(subtotal, 0, shipping_due(subtotal, threshold, fee))


def policy_receipt(subtotal, balance, threshold, fee):
    """Full credit and the pre-credit delivery rule."""
    return receipt(
        subtotal,
        credit_due(balance, subtotal),
        shipping_due(subtotal, threshold, fee),
    )
