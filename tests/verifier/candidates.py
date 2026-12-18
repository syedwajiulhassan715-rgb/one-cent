"""Local quote callbacks. None of these import the application or the verifier."""


def receipt(subtotal, credit, shipping):
    return {
        "subtotal": subtotal,
        "credit": credit,
        "shipping": shipping,
        "total": subtotal - credit + shipping,
    }


def quote_original(subtotal, balance, threshold, fee, /):
    """Shop before the request: no redemption, delivery on the full goods subtotal."""
    del balance
    return receipt(subtotal, 0, 0 if subtotal >= threshold else fee)


def quote_faulty(subtotal, balance, threshold, fee, /):
    """Redeems credit, then decides delivery from goods after the credit."""
    credit = min(balance, subtotal)
    net = subtotal - credit
    return receipt(subtotal, credit, 0 if net >= threshold else fee)


def quote_corrected(subtotal, balance, threshold, fee, /):
    """Redeems credit and keeps delivery on the pre-credit subtotal."""
    credit = min(balance, subtotal)
    return receipt(subtotal, credit, 0 if subtotal >= threshold else fee)


def quote_disabled_credit(subtotal, balance, threshold, fee, /):
    """Deceptive repair: drop loyalty credit and leave delivery unchanged."""
    del balance
    return receipt(subtotal, 0, 0 if subtotal >= threshold else fee)


def quote_free_shipping(subtotal, balance, threshold, fee, /):
    """Deceptive repair: waive delivery at every subtotal."""
    del threshold, fee
    return receipt(subtotal, min(balance, subtotal), 0)


def quote_hardcoded_sixty(subtotal, balance, threshold, fee, /):
    """Deceptive repair: preserve free delivery only when goods are exactly 6000."""
    credit = min(balance, subtotal)
    basis = subtotal if subtotal == 6000 else subtotal - credit
    return receipt(subtotal, credit, 0 if basis >= threshold else fee)


def quote_short_credit(subtotal, balance, threshold, fee, /):
    """Grants one cent less than the available credit whenever credit is owed."""
    full = min(balance, subtotal)
    credit = 0 if full == 0 else full - 1
    return receipt(subtotal, credit, 0 if subtotal >= threshold else fee)


def quote_boolean_shipping(subtotal, balance, threshold, fee, /):
    """Broken delivery expression: ``condition and fee`` yields False above the threshold."""
    credit = min(balance, subtotal)
    shipping = (subtotal < threshold) and fee
    return {
        "subtotal": subtotal,
        "credit": credit,
        "shipping": shipping,
        "total": subtotal - credit + shipping,
    }


def compare_no_increase(before, after, /):
    return after["total"] <= before["total"]


def compare_always_true(before, after, /):
    del before, after
    return True


def compare_always_false(before, after, /):
    del before, after
    return False


def compare_inverted(before, after, /):
    return after["total"] > before["total"]
