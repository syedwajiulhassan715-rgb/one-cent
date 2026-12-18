"""Join page: how a second laptop joins this project. Serves /join and GET /api/join/info.

The bridge token is shown only to requests from the host machine itself (loopback, or the
client address equals the address the server answered on). Everyone else sees a placeholder.
"""
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

STATIC = Path(__file__).resolve().parent / "static"
TOKEN_PLACEHOLDER = "<ask the host for the token>"

PEOPLE = [
    {"id": "maya", "name": "Maya Okafor", "role": "Project manager", "agent": None},
    {"id": "jonas", "name": "Jonas Weber", "role": "Developer", "agent": "claude-code"},
    {"id": "lena", "name": "Lena Hofer", "role": "Developer", "agent": "grok-build"},
    {"id": "sara", "name": "Sara Ilic", "role": "Developer", "agent": None},
    {"id": "clara", "name": "Clara Brandt", "role": "Client, shop owner", "agent": None},
]

LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}


def is_local(client_host, server_host):
    """True when the request comes from the host machine itself."""
    if not client_host:
        return False
    if client_host in LOOPBACK or client_host.startswith("127."):
        return True
    return bool(server_host) and client_host == server_host


def join_info(base_url, token, local):
    shown = token if local else TOKEN_PLACEHOLDER
    people = []
    for p in PEOPLE:
        entry = dict(p, url=f"{base_url}/project?as={p['id']}")
        if p["agent"]:
            entry["bridge_command"] = (f"python -m bridge --server {base_url} --token {shown} "
                                       f"--as {p['id']} --agent {p['agent']} --repo <path to your clone>")
        people.append(entry)
    return {"server": base_url, "join_url": f"{base_url}/join", "local": local,
            "token": token if local else None, "token_hint": shown, "people": people}


def build_join_router():
    router = APIRouter()

    def info_for(request: Request):
        host = request.headers.get("host") or (request.url.netloc or "localhost:8000")
        base_url = f"{request.url.scheme}://{host}"
        client = request.client.host if request.client else ""
        server = (request.scope.get("server") or (None, None))[0]
        hub = getattr(request.app.state, "hub", None)
        token = getattr(hub, "token", "") or ""
        return join_info(base_url, token, is_local(client, server))

    @router.get("/join", response_class=HTMLResponse)
    def join_page():
        return HTMLResponse((STATIC / "join.html").read_text(encoding="utf-8"))

    @router.get("/api/join/info")
    def join_api(request: Request):
        return info_for(request)

    return router
