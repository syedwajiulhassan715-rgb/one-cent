"""Shared setup for workspace validation.

The model is the scripted double from the existing app tests. No live model is called.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_TESTS = ROOT / "tests" / "app"
for entry in (str(ROOT), str(APP_TESTS)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from helpers import call, investigate_steps, make_project, repair_steps, timeout_error  # noqa: E402
from app.server import create_app  # noqa: E402
from app.workspace import Workspace  # noqa: E402

REQUEST = "Let customers spend their remaining loyalty balance at checkout."
SETTINGS = {"threshold": 6000, "balance": 1, "fee": 600}
PRICING = "shop/pricing.py"
HOLDS = ("assigned", "testing", "repairing", "awaiting_answer", "awaiting_decision", "verified")


def workspace(steps, **kwargs):
    project = make_project(steps)
    return project, Workspace(project, **kwargs)


def app_for(steps):
    project = make_project(steps)
    app = create_app(project)
    return project, app, app.state.workspace


def coding(ws, by="maya", owner="jonas", title="Enable loyalty credit", notes="", settings=None):
    return ws.create(by, title, "", owner, "agent", REQUEST, settings or dict(SETTINGS), notes)


def task_of(ws, task_id):
    return next(item for item in ws.state()["tasks"] if item["id"] == task_id)


def rhs(source, name):
    prefix = name + " ="
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(prefix):
            return stripped.split("=", 1)[1].strip()
    raise AssertionError(name + " is not assigned")


def holding_steps(question):
    """Pause on an engineering question. This holds the pricing file without a verifier sweep."""

    def read_project(_messages):
        return call("read_project")

    def ask_team(_messages):
        return call("ask_team", question=question, options=["Yes", "No"])

    return [read_project, ask_team]


__all__ = [
    "HOLDS", "PRICING", "REQUEST", "SETTINGS", "app_for", "call", "coding", "holding_steps",
    "investigate_steps", "make_project", "repair_steps", "rhs", "task_of", "timeout_error", "workspace",
]
