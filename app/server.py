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
from .workspace import Conflict, Workspace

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


class TaskBody(BaseModel):
    title: str
    description: str = ""
    assignee: str | None = None
    kind: str = "human"
    request: str = ""
    threshold: str = ""
    balance: str = ""
    fee: str = ""
    notes: str = ""


class TaskAction(BaseModel):
    assignee: str | None = None
    status: str | None = None
    note: str = ""
    question_id: str | None = None
    answer: str | None = None


class BeatBody(BaseModel):
    session: str
    member: str
    view: str = ""


def create_app(project=None):
    if project is None:
        verify, label = verifier_adapter.load_verifier()
        project = Project(verify=verify, verifier_label=label, llm=llm.from_env())
    app = FastAPI(title="One Cent", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.project = project
    workspace = app.state.workspace = Workspace(project)
    # Only the small frontend folder is served. The repository and environment are never mounted.
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.exception_handler(ActionError)
    async def action_error(_, exc):
        body = {"error": exc.reason}
        if isinstance(exc, Conflict):
            body["conflict"] = exc.detail
        return JSONResponse(body, status_code=exc.status)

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
        if not body.request.strip() or len(body.request.strip()) > 600:
            raise ActionError(400, "Write the request in one to 600 characters.")
        for name, value in amounts.items():
            if not (1 if name == "threshold" else 0) <= value <= 10000:
                raise ActionError(400, f"{name} must be an amount up to €100.00.")
        return workspace.client_request(body.request, **amounts)

    @app.post("/api/client/decision")
    def client_decision(body: DecisionBody, x_demo_role: str = Header("")):
        require("client", x_demo_role)
        project.decide(body.run_id, body.evidence_id, body.inputs_version, body.decision)
        workspace.state()
        return {"ok": True}

    @app.post("/api/pm/assign")
    def pm_assign(body: RunBody, x_demo_role: str = Header("")):
        require("pm", x_demo_role)
        with project.lock:
            run = project.run
            task_id = run.get("task_id") if run and run["id"] == body.run_id else None
            if task_id and task_id in workspace.tasks:
                # The detailed view starts the same task the workspace shows, under the same file claim.
                workspace.start(next(m["id"] for m in workspace.members.values() if m["role"] == "pm"), task_id)
            else:
                project.assign(body.run_id)
        return {"ok": True}

    @app.post("/api/pm/accept")
    def pm_accept(body: AcceptBody, x_demo_role: str = Header("")):
        require("pm", x_demo_role)
        project.accept(body.run_id, body.candidate_hash, body.verification_id)
        workspace.state()
        return {"ok": True}

    @app.post("/api/pm/close")
    def pm_close(body: RunBody, x_demo_role: str = Header("")):
        require("pm", x_demo_role)
        project.close_no_change(body.run_id)
        workspace.state()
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
        with project.lock:
            active = workspace.active_task()
            if active:
                raise ActionError(409, f"{active['id']} is active. Cancel it in the workspace before resetting, "
                                       "so no one's work disappears silently.")
            project.reset()
            workspace.reset()
        return {"ok": True}

    # ------------------------------------------------------------ workspace
    @app.get("/workspace")
    def workspace_page():
        return HTMLResponse((STATIC / "workspace.html").read_text(encoding="utf-8"),
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/workspace/state")
    def workspace_state(session: str = "", member: str = "", view: str = ""):
        if session and member:  # the poll doubles as the presence heartbeat
            workspace.heartbeat(session, member, view)
        return JSONResponse(workspace.state(), headers={"Cache-Control": "no-store"})

    @app.post("/api/workspace/heartbeat")
    def workspace_heartbeat(body: BeatBody):
        workspace.heartbeat(body.session, body.member, body.view)
        return {"ok": True}

    @app.post("/api/workspace/leave")
    def workspace_leave(body: BeatBody):
        workspace.leave(body.session)
        return {"ok": True}

    @app.post("/api/workspace/tasks")
    def task_create(body: TaskBody, x_demo_user: str = Header("")):
        settings = None
        if body.kind == "agent":
            try:
                settings = {k: parse_money(getattr(body, k)) for k in ("threshold", "balance", "fee")}
            except ValueError as exc:
                raise ActionError(400, str(exc)) from None
        return {"task_id": workspace.create(x_demo_user, body.title, body.description, body.assignee, body.kind,
                                            body.request, settings, body.notes)}

    @app.post("/api/workspace/tasks/{task_id}/{action}")
    def task_action(task_id: str, action: str, body: TaskAction, x_demo_user: str = Header("")):
        if action == "assign":
            workspace.assign(x_demo_user, task_id, body.assignee)
        elif action == "move":
            workspace.move(x_demo_user, task_id, body.status, body.note)
        elif action == "start":
            workspace.start(x_demo_user, task_id)
        elif action == "queue":
            workspace.enqueue(x_demo_user, task_id)
        elif action == "cancel":
            workspace.cancel(x_demo_user, task_id)
        elif action == "close":
            workspace.close_no_change(x_demo_user, task_id)
        elif action == "answer":
            workspace.answer(x_demo_user, task_id, body.question_id, body.answer)
        else:
            raise ActionError(404, "Unknown task action.")
        return {"ok": True}

    return app


app = create_app()
