"""Deterministic check for customer-facing delivery copy. Standard library only.

validate(text, baseline_text) compares a candidate copy file with the accepted one. It decides
whether the candidate may be shown to customers: same keys and shape, plain short text, and no
amounts. Amounts reach the customer only through the placeholders, which the shop fills in.
It reads nothing but its two arguments and never raises on bad input.
"""
import hashlib
import json
import re
import unicodedata

MAX_LENGTH = 200
PLACEHOLDERS = ("threshold", "fee")
MARKUP = frozenset("<>&`*_#[]|\\~^")
TOP_LEVEL = ("version", "locale", "entries")
_KNOWN = re.compile(r"\{(%s)\}" % "|".join(PLACEHOLDERS))


class _Duplicate(ValueError):
    pass


def content_hash(text):
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _pairs(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise _Duplicate(key)
        seen[key] = value
    return seen


def _parse(text):
    """Return (document, None) or (None, reason)."""
    if not isinstance(text, str):
        return None, "is not text"
    try:
        return json.loads(text, object_pairs_hook=_pairs), None
    except _Duplicate as exc:
        return None, f"has the duplicate key {exc.args[0]!r}"
    except (ValueError, RecursionError):
        return None, "is not valid JSON"


def _shape(data):
    """Reason the document does not have the agreed structure, or None."""
    if not isinstance(data, dict) or set(data) != set(TOP_LEVEL):
        return "structure changed: the file must be an object with exactly version, locale and entries"
    if not isinstance(data["entries"], dict):
        return "structure changed: entries must be an object of key and text"
    return None


def _same(a, b):
    return type(a) is type(b) and a == b


def placeholders(text):
    """Known placeholders used in one entry, in a fixed order."""
    found = set(_KNOWN.findall(text))
    return [name for name in PLACEHOLDERS if name in found]


def _entry_failures(key, text, baseline):
    if not isinstance(text, str):
        return [f"{key}: must be text"]
    failures = []
    if not text.strip():
        failures.append(f"{key}: is empty")
    if len(text) > MAX_LENGTH:
        failures.append(f"{key}: is longer than {MAX_LENGTH} characters")
    if any(ch.isdigit() or ch.isnumeric() for ch in text):
        failures.append(f"{key}: contains a digit; amounts appear only as placeholders")
    if any(unicodedata.category(ch) == "Sc" for ch in text):
        failures.append(f"{key}: contains a currency symbol; amounts appear only as placeholders")
    rest = _KNOWN.sub("", text)
    if "{" in rest or "}" in rest:
        failures.append(f"{key}: has an unknown placeholder or stray brace; only "
                        + " and ".join("{%s}" % name for name in PLACEHOLDERS) + " are allowed")
    if isinstance(baseline, str):
        used = placeholders(text)
        for name in placeholders(baseline):
            if name not in used:
                failures.append(f"{key}: dropped placeholder {{{name}}} that the accepted text has")
    if any(ch in MARKUP or unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") for ch in text):
        failures.append(f"{key}: contains markup or control characters")
    return failures


def validate(text, baseline_text):
    """Return {"passed": bool, "failures": [str], "hash": str}. passed is True only with no failures."""
    digest = content_hash(text if isinstance(text, str) else "")
    failures = []
    base, reason = _parse(baseline_text)
    reason = reason or _shape(base)
    if reason:
        return {"passed": False, "failures": [f"baseline {reason}; nothing can be compared with it"], "hash": digest}
    data, reason = _parse(text)
    if reason:
        return {"passed": False, "failures": [f"file {reason}"], "hash": digest}
    reason = _shape(data)
    if reason:
        return {"passed": False, "failures": [reason], "hash": digest}
    for field in ("version", "locale"):
        if not _same(data[field], base[field]):
            failures.append(f"{field} changed: it must stay {base[field]!r}")
    entries, accepted = data["entries"], base["entries"]
    for key in sorted(set(accepted) - set(entries)):
        failures.append(f"{key}: missing entry; the set of keys must not change")
    for key in sorted(set(entries) - set(accepted)):
        failures.append(f"{key}: unexpected entry; the set of keys must not change")
    for key in sorted(entries):
        failures.extend(_entry_failures(key, entries[key], accepted.get(key)))
    return {"passed": not failures, "failures": failures, "hash": digest}
