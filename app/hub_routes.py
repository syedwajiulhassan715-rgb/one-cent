"""HTTP routes of the project hub: the browser API (/api/hub/...) and the bridge API (/api/bridge/...).
Errors are ActionError, rendered as {"error": ...} by the application's handler."""
import asyncio
import json
import time

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from .money import parse_money
from .project import ActionError

STATE_EVERY = 1.0     # at most one full state per second on the stream
PING_EVERY = 10.0
BEAT_EVERY = 3.0      # presence refresh while a stream is open


class HubTaskBody(BaseModel):
    title: str = ""
    description: str = ""
    assignee: str | None = None
    agent_id: str | None = None
    request: str = ""
    threshold: str = ""
    balance: str = ""
    fee: str = ""
    notes: str = ""


class AssignBody(BaseModel):
    assignee: str | None = None
    agent_id: str | None = None


class MoveBody(BaseModel):
    status: str = ""
    note: str = ""


class AnswerBody(BaseModel):
    text: str = ""


class ClientRequestBody(BaseModel):
    request: str = ""


class RegisterBody(BaseModel):
    agent_id: str = ""
    owner: str = ""
    kind: str = ""
    name: str = ""
    host: str = ""
    live: bool = False


class AgentBody(BaseModel):
    agent_id: str = ""


class EventsBody(BaseModel):
    agent_id: str = ""
    task_id: str = ""
    events: list = []


NO_STORE = {"Cache-Control": "no-store"}


def _sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def build_router(hub):
    router = APIRouter()

    # ------------------------------------------------------------- browser
    @router.get("/api/hub/state")
    def hub_state(session: str = "", member: str = ""):
        return JSONResponse(hub.state(session, member), headers=NO_STORE)

    @router.get("/api/hub/stream")
    async def hub_stream(request: Request, session: str = "", member: str = "", since: int | None = None):
        if session and member:
            await asyncio.to_thread(hub.ws.heartbeat, session, member, "project")  # 403 before streaming

        async def stream():
            yield "retry: 2000\n\n"
            state = await asyncio.to_thread(hub.state)
            yield _sse("state", state)
            epoch = state["epoch"]
            last = state["seq"] if since is None else max(0, int(since))
            if since is not None and since < state["seq"]:
                _, _, missed = await asyncio.to_thread(hub.events_since, last, epoch)
                for event in missed:
                    yield _sse("event", event)
                    last = event["seq"]
            sent_state, last_ping, last_beat, dirty = time.monotonic(), time.monotonic(), time.monotonic(), False
            while True:
                if await request.is_disconnected():
                    break
                new_epoch, seq, events = await asyncio.to_thread(hub.wait_events, last, epoch, 0.5)
                if new_epoch != epoch:
                    epoch, last, dirty, sent_state = new_epoch, 0, False, time.monotonic()
                    state = await asyncio.to_thread(hub.state)
                    yield _sse("state", state)
                    last = state["seq"]
                    continue
                for event in events:
                    yield _sse("event", event)
                    last = event["seq"]
                    dirty = True
                now = time.monotonic()
                if session and member and now - last_beat >= BEAT_EVERY:
                    last_beat = now
                    try:
                        await asyncio.to_thread(hub.ws.heartbeat, session, member, "project")
                    except ActionError:
                        pass
                if dirty and now - sent_state >= STATE_EVERY:
                    dirty, sent_state = False, now
                    yield _sse("state", await asyncio.to_thread(hub.state))
                if now - last_ping >= PING_EVERY:
                    last_ping = now
                    yield ": ping\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @router.post("/api/hub/tasks")
    def hub_create(body: HubTaskBody, x_demo_user: str = Header("")):
        settings = None
        if body.agent_id == "checkout" and any((body.threshold, body.balance, body.fee)):
            try:
                settings = {k: parse_money(getattr(body, k)) for k in ("threshold", "balance", "fee")
                            if getattr(body, k)}
            except ValueError as exc:
                raise ActionError(400, str(exc)) from None
        return {"task_id": hub.create(x_demo_user, body.title, body.description, body.assignee, body.agent_id,
                                      body.request, settings, body.notes)}

    @router.post("/api/hub/tasks/{task_id}/assign")
    def hub_assign(task_id: str, body: AssignBody, x_demo_user: str = Header("")):
        hub.assign(x_demo_user, task_id, body.assignee, body.agent_id)
        return {"ok": True}

    @router.post("/api/hub/tasks/{task_id}/start")
    def hub_start(task_id: str, x_demo_user: str = Header("")):
        hub.start_task(x_demo_user, task_id)
        return {"ok": True}

    @router.post("/api/hub/tasks/{task_id}/move")
    def hub_move(task_id: str, body: MoveBody, x_demo_user: str = Header("")):
        hub.move(x_demo_user, task_id, body.status, body.note)
        return {"ok": True}

    @router.post("/api/hub/tasks/{task_id}/cancel")
    def hub_cancel(task_id: str, x_demo_user: str = Header("")):
        hub.cancel(x_demo_user, task_id)
        return {"ok": True}

    @router.post("/api/hub/questions/{question_id}/answer")
    def hub_answer(question_id: str, body: AnswerBody, x_demo_user: str = Header("")):
        hub.answer(x_demo_user, question_id, body.text)
        return {"ok": True}

    @router.post("/api/hub/seed")
    def hub_seed(x_demo_user: str = Header("")):
        return hub.seed(x_demo_user)

    @router.post("/api/hub/client/request")
    def hub_client_request(body: ClientRequestBody, x_demo_user: str = Header("")):
        hub.client_request(x_demo_user, body.request)
        return {"ok": True}

    # -------------------------------------------------------------- bridge
    @router.post("/api/bridge/register")
    def bridge_register(body: RegisterBody, x_bridge_token: str = Header("")):
        hub.check_token(x_bridge_token)
        agent = hub.register(body.agent_id, body.owner, body.kind, body.name, body.host, body.live)
        return {"ok": True, "agent": agent}

    @router.post("/api/bridge/heartbeat")
    def bridge_heartbeat(body: AgentBody, x_bridge_token: str = Header("")):
        hub.check_token(x_bridge_token)
        hub.heartbeat(body.agent_id)
        return {"ok": True}

    @router.get("/api/bridge/work")
    def bridge_work(agent_id: str = "", wait: float = 20.0, x_bridge_token: str = Header("")):
        hub.check_token(x_bridge_token)
        return JSONResponse(hub.work(agent_id, wait), headers=NO_STORE)

    @router.post("/api/bridge/events")
    def bridge_events(body: EventsBody, x_bridge_token: str = Header("")):
        hub.check_token(x_bridge_token)
        hub.bridge_events(body.agent_id, body.task_id, body.events)
        return {"ok": True}

    return router
