"""One server on port 8000 with two browser roles sharing one project revision.

Run:  python -m uvicorn app.server:app --port 8000
"""
from pathlib import Path

from fastapi import FastAPI, Header
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import llm, verifier_adapter
from .money import parse_money
from .project import ActionError, Project

STATIC = Path(__file__).resolve().parent / "static"


class RequestBody(BaseModel):
    request: str
    threshold: str
    balance: str
    fee: str


class RunBody(BaseModel):
    run_id: str


class DecisionBody(BaseModel):
    run_id: str
    evidence_id: str
    inputs_version: int
    decision: str


class AcceptBody(BaseModel):
    run_id: str
    candidate_hash: str
    verification_id: str


class ProbeBody(BaseModel):
    run_id: str
    kind: str
    credit: str | None = None
    delivery_basis: str | None = None


def create_app(project=None):
    if project is None:
        verify, label = verifier_adapter.load_verifier()
        project = Project(verify=verify, verifier_label=label, llm=llm.from_env())
    app = FastAPI(title="One Cent", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.project = project
    # Only the small frontend folder is served. The repository and environment are never mounted.
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.exception_handler(ActionError)
    async def action_error(_, exc):
        return JSONResponse({"error": exc.reason}, status_code=exc.status)

    def require(role, header):
        if header != role:
            raise ActionError(403, f"Only the {role} view can do this.")

    def page(role):
        html = (STATIC / "index.html").read_text(encoding="utf-8").replace("__ROLE__", role)
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    @app.get("/")
    def root():
        return RedirectResponse("/client")

    @app.get("/client")
    def client_page():
        return page("client")

    @app.get("/pm")
    def pm_page():
        return page("pm")

    @app.get("/api/state")
    def state():
        return JSONResponse(project.public_state(), headers={"Cache-Control": "no-store"})

    @app.get("/api/quote")
    def quote(subtotal: int):
        return JSONResponse(project.checkout_quote(subtotal), headers={"Cache-Control": "no-store"})

    @app.post("/api/client/request")
    def client_request(body: RequestBody, x_demo_role: str = Header("")):
        require("client", x_demo_role)
        try:
            amounts = {k: parse_money(getattr(body, k)) for k in ("threshold", "balance", "fee")}
        except ValueError as exc:
            raise ActionError(400, str(exc)) from None
        return {"run_id": project.submit_request(body.request, **amounts)}

    @app.post("/api/client/decision")
    def client_decision(body: DecisionBody, x_demo_role: str = Header("")):
        require("client", x_demo_role)
        project.decide(body.run_id, body.evidence_id, body.inputs_version, body.decision)
        return {"ok": True}

    @app.post("/api/pm/assign")
    def pm_assign(body: RunBody, x_demo_role: str = Header("")):
        require("pm", x_demo_role)
        project.assign(body.run_id)
        return {"ok": True}

    @app.post("/api/pm/accept")
    def pm_accept(body: AcceptBody, x_demo_role: str = Header("")):
        require("pm", x_demo_role)
        project.accept(body.run_id, body.candidate_hash, body.verification_id)
        return {"ok": True}

    @app.post("/api/pm/probe")
    def pm_probe(body: ProbeBody, x_demo_role: str = Header("")):
        require("pm", x_demo_role)
        custom = {k: v for k, v in (("credit", body.credit), ("delivery_basis", body.delivery_basis)) if v}
        entry = project.probe_fix(body.run_id, body.kind, custom)
        return {"passed": entry["passed"], "id": entry["id"]}

    @app.post("/api/reset")
    def reset(x_demo_role: str = Header("")):
        if x_demo_role not in ("client", "pm"):
            raise ActionError(403, "Open /client or /pm to reset the synthetic preview.")
        project.reset()
        return {"ok": True}

    return app


app = create_app()
