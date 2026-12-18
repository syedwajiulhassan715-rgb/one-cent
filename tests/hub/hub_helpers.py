"""Helpers for the hub tests: an app on a scripted model double (no network, no key)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "tests" / "app"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from fastapi.testclient import TestClient  # noqa: E402

import helpers  # noqa: E402  (tests/app/helpers.py)
from app.server import create_app  # noqa: E402

TOKEN = "test-bridge-token"


def build(steps=None):
    """App, hub and a client factory. The project runs synchronously (background=False)."""
    project = helpers.make_project(steps if steps is not None else [])
    app = create_app(project, bridge_token=TOKEN)
    hub = app.state.hub

    def client(user=None, token=None):
        headers = {}
        if user:
            headers["X-Demo-User"] = user
        if token:
            headers["X-Bridge-Token"] = token
        return TestClient(app, headers=headers)

    return app, hub, client


def bridge(client_factory, agent_id="claude-jonas", owner="jonas", kind="claude-code"):
    b = client_factory(token=TOKEN)
    r = b.post("/api/bridge/register", json={"agent_id": agent_id, "owner": owner, "kind": kind,
                                              "name": "Claude Code", "host": "jonas-laptop", "live": False})
    assert r.status_code == 200, r.text
    return b
