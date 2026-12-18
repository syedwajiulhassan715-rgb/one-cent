"""FIXTURE preview of the /project hub page. Not the application.

Serves the real app/static/project.html against invented state from tests/ui/fixtures/hub_state.json, over the
same endpoints the hub uses (GET /api/hub/state, GET /api/hub/stream). Every page carries a red
"FIXTURE PREVIEW — not live" banner and every action is refused with 403.

Run:  py -3 -m uvicorn tests.ui.hub_fixture_server:app --port 8002      (never 8000)
Open: http://localhost:8002/project   (add ?as=clara for the client view)
"""
import asyncio
import copy
import json
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "app" / "static"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "hub_state.json"
NO_STORE = {"Cache-Control": "no-store"}
BANNER = ('<div id="fixture-banner" class="fixture" role="note">FIXTURE PREVIEW — not live · invented state from '
          'tests/ui/fixtures/hub_state.json · no agent runs · every action is refused</div>')
# Lines the preview streams for the working agent, so the "now" line visibly changes. Invented.
TICKS = ["Running the receipt tests", "Editing shop/receipt.py: formatting the credit as -0.01",
         "Reading tests/test_receipt.py", "Editing shop/receipt.py: adding the loyalty credit line"]
TIME_KEYS = ("at", "now", "now_at", "asked_at", "created_at", "updated_at", "started_at", "finished_at", "request_at")


def _shift(node, delta):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in TIME_KEYS and isinstance(v, (int, float)):
                node[k] = v + delta
            else:
                _shift(v, delta)
    elif isinstance(node, list):
        for v in node:
            _shift(v, delta)


def load_state():
    """The fixture with every timestamp moved so that its `now` is the present moment."""
    state = json.loads(FIXTURE.read_text(encoding="utf-8"))
    _shift(state, time.time() - state["now"])
    return state


app = FastAPI(title="One Cent · hub FIXTURE preview", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def root():
    return RedirectResponse("/project")


@app.get("/project")
def project_page():
    html = (STATIC / "project.html").read_text(encoding="utf-8")
    html = html.replace('<body class="hub">', '<body class="hub">' + BANNER, 1)
    return HTMLResponse(html, headers=NO_STORE)


@app.get("/api/hub/state")
def hub_state():
    return JSONResponse(load_state(), headers=NO_STORE)


def sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.get("/api/hub/stream")
async def hub_stream(ticks: float = 4.0, limit: float = 25.0):
    state = load_state()

    async def gen():
        yield sse("state", state)
        seq = state["seq"]
        i = 0
        # End the stream after `limit` seconds so it fits serverless function limits; the page reconnects or polls.
        end = time.monotonic() + max(1.0, limit)
        while time.monotonic() < end:
            await asyncio.sleep(max(0.5, ticks))
            seq += 1
            text = TICKS[i % len(TICKS)]
            i += 1
            yield sse("event", {"seq": seq, "at": time.time(), "type": "agent_update", "task_id": "H-2",
                                "agent_id": "claude-jonas", "actor": "claude-jonas", "text": text,
                                "data": {"fixture": True}})

    return StreamingResponse(gen(), media_type="text/event-stream", headers={**NO_STORE, "X-Accel-Buffering": "no"})


@app.post("/api/{path:path}")
def refuse(path: str):
    return JSONResponse({"error": "fixture preview: actions are disabled, nothing was changed"}, status_code=403)


@app.get("/{page}")
def other(page: str):
    return HTMLResponse(BANNER + f"<p style='font:16px sans-serif;padding:40px'>FIXTURE preview: /{page} is not part of it. "
                        "<a href='/project'>Open the project page</a></p>", status_code=404)
