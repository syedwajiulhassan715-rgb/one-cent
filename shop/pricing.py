"""Checkout pricing for the synthetic shop. All amounts are integer cents."""


def quote(subtotal, balance, threshold, fee):
    # Loyalty credit redeemed on this order.
    credit = 0
    # Goods value that decides free delivery. Policy line: change only with client approval.
    delivery_basis = subtotal - credit
    shipping = 0 if delivery_basis >= threshold else fee
    total = subtotal - credit + shipping
    return {"subtotal": subtotal, "credit": credit, "shipping": shipping, "total": total}
