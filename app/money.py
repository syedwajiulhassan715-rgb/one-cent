"""Money is integer cents everywhere. Parsing and formatting happen only at the boundary."""
import re

_MONEY = re.compile(r"^(\d{1,7})(?:[.,](\d{1,2}))?$")


def parse_money(text):
    """Parse '60', '60.5', '€60.00' into integer cents. Reject anything else."""
    if isinstance(text, bool) or not isinstance(text, (str, int)):
        raise ValueError("Amount must be text such as 60.00")
    cleaned = str(text).strip().replace("€", "").replace(" ", "")
    match = _MONEY.match(cleaned)
    if not match:
        raise ValueError(f"Not a valid amount: {text!r}. Use euros with at most two decimals.")
    cents = (match.group(2) or "").ljust(2, "0")
    return int(match.group(1)) * 100 + int(cents or 0)


def fmt(cents):
    sign = "−" if cents < 0 else ""
    cents = abs(int(cents))
    return f"{sign}€{cents // 100}.{cents % 100:02d}"
