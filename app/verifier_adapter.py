"""The single place where the application reaches the protected verifier.

`verifier.verify` is owned by the independent verifier engineer and used only
through its frozen public interface. There is no fallback: if the package is
missing, checks are blocked and the UI says so.
"""


def load_verifier():
    """Return (verify callable or None, label). Label is production or missing."""
    try:
        from verifier import verify
    except ImportError:
        return None, "missing"
    return verify, "production"
