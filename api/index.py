"""Vercel entry point: the read-only FIXTURE preview of the hub page, never the live server.

Serves tests/ui/hub_fixture_server.py (invented state, red "FIXTURE PREVIEW — not live" banner, every action
refused with 403). The live app (app.server) is not deployed: it keeps state in memory and has no sign-in.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.ui.hub_fixture_server import app  # noqa: E402,F401
