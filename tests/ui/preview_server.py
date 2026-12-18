"""FIXTURE preview of the workspace page. Not the application.

Serves the real static frontend against invented state from tests/ui/fixtures/, so populated layouts can
be looked at without a model key. Every page carries a fixture banner. All actions are refused.

Run:  py -3 -m uvicorn tests.ui.preview_server:app --port 8001      (never 8000)
Open: http://localhost:8001/workspace   and switch scenes from the banner.
"""
import copy
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "app" / "static"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
NEW_TOP = ("agents", "runs", "content", "fixture")
NEW_TASK = ("lane", "review", "receipt")


def legacy(state):
    """The same scene as today's server would send it: none of the fields the integrator is still adding."""
    state = copy.deepcopy(state)
    for key in NEW_TOP:
        state.pop(key, None)
    state["kinds"].pop("content", None)
    state["tasks"] = [t for t in state["tasks"] if t["kind"] != "content"]
    for task in state["tasks"]:
        for key in NEW_TASK:
            task.pop(key, None)
    ids = {t["id"] for t in state["tasks"]}
    state["writers"] = {f: t for f, t in state["writers"].items() if t in ids}
    return state


def load(scene):
    name, old = (scene[:-7], True) if scene.endswith("_legacy") else (scene, False)
    state = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return legacy(state) if old else state


SCENES = sorted(p.stem for p in FIXTURES.glob("*.json"))
SCENES += [s + "_legacy" for s in SCENES]
app = FastAPI(title="One Cent · FIXTURE preview", docs_url=None, redoc_url=None, openapi_url=None)
app.state.scene = "two_lanes"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
NO_STORE = {"Cache-Control": "no-store"}


@app.get("/")
def root():
    return RedirectResponse("/workspace")


@app.get("/fixture/{scene}")
def choose(scene: str):
    if scene in SCENES:
        app.state.scene = scene
    return RedirectResponse("/workspace")


@app.get("/workspace")
def workspace_page():
    links = " ".join(f'<a href="/fixture/{s}" style="color:inherit;{"font-weight:700" if s == app.state.scene else ""}">{s}</a>'
                     for s in SCENES)
    banner = ('<div id="fixture-banner" style="background:#ff5a43;color:#fff;font:600 13px/1.4 Consolas,monospace;'
              'padding:6px 28px">FIXTURE DATA · invented state from tests/ui/fixtures · not a real run, no model '
              f'was called, actions are disabled · scene: {links}</div>')
    html = (STATIC / "workspace.html").read_text(encoding="utf-8").replace('<body class="ws">', '<body class="ws">' + banner, 1)
    return HTMLResponse(html, headers=NO_STORE)


@app.get("/api/workspace/state")
def state():
    return JSONResponse(load(app.state.scene), headers=NO_STORE)


@app.post("/api/workspace/leave")
def leave():
    return {"ok": True}


@app.post("/api/{path:path}")
def refuse(path: str):
    return JSONResponse({"error": "Fixture preview: actions are disabled. Nothing was changed."}, status_code=409)


@app.get("/{page}")
def other(page: str):
    return HTMLResponse(f"<p style='font:16px sans-serif;padding:40px'>FIXTURE preview: /{page} is not part of it. "
                        "<a href='/workspace'>Back to the workspace</a></p>", status_code=404)
