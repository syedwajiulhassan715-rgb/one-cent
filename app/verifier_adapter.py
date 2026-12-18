"""The single place where the application reaches the protected verifier.

Production: `from verifier import verify` (owned by Agent B, frozen interface).
Until it lands, an explicit development switch may load a labeled fixture from
tests/app/. There is no silent fallback: without either, checks are blocked.
"""
import importlib.util
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_verifier():
    """Return (verify callable or None, label). Label is production, fixture or missing."""
    try:
        from verifier import verify
        return verify, "production"
    except ImportError:
        pass
    if os.environ.get("ONE_CENT_DEV_FIXTURE") == "1":
        path = ROOT / "tests" / "app" / "fixture_verifier.py"
        spec = importlib.util.spec_from_file_location("one_cent_fixture_verifier", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.verify, "fixture"
    return None, "missing"
