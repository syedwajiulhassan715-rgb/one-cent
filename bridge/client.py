"""HTTP client for the hub's Bridge API (docs/HUB_CONTRACT.md, "Bridge API").

Every request carries the header X-Bridge-Token. Connection problems and 5xx answers are retried with
exponential backoff; a 403 is never retried and raises BridgeAuthError with a clear message.
"""
from __future__ import annotations

import time
from typing import Any

import httpx

TOKEN_HEADER = "X-Bridge-Token"


class BridgeError(Exception):
    """The server could not be reached or refused a request."""


class BridgeAuthError(BridgeError):
    """The server rejected the bridge token (HTTP 403)."""


class BridgeUnknownAgent(BridgeError):
    """The server does not know this agent (HTTP 404), e.g. after it restarted. Register again."""


class BridgeClient:
    def __init__(self, server: str, token: str, *, retries: int = 4, backoff: float = 0.5,
                 max_backoff: float = 8.0, timeout: float = 15.0, transport: httpx.BaseTransport | None = None):
        if not server:
            raise BridgeError("No server URL given (use --server http://<host>:8000).")
        if not token:
            raise BridgeAuthError("No bridge token given (use --token or set ONE_CENT_BRIDGE_TOKEN).")
        self.server = server.rstrip("/")
        self.token = token
        self.retries = max(0, retries)
        self.backoff = backoff
        self.max_backoff = max_backoff
        self.timeout = timeout
        kwargs: dict[str, Any] = {"headers": {TOKEN_HEADER: token}, "timeout": timeout}
        if transport is not None:
            kwargs["transport"] = transport
        self._http = httpx.Client(**kwargs)

    def close(self) -> None:
        self._http.close()

    # ---- low level -------------------------------------------------------------------------------------------

    def _request(self, method: str, path: str, *, json: dict | None = None, params: dict | None = None,
                 timeout: float | None = None, retries: int | None = None) -> dict:
        url = f"{self.server}{path}"
        attempts = (self.retries if retries is None else retries) + 1
        delay = self.backoff
        last_error = ""
        for attempt in range(attempts):
            try:
                resp = self._http.request(method, url, json=json, params=params,
                                          timeout=timeout if timeout is not None else self.timeout)
            except httpx.HTTPError as exc:
                last_error = f"cannot reach {self.server} ({type(exc).__name__}: {exc})"
            except RuntimeError as exc:   # the client was closed (bridge shutting down)
                raise BridgeError(f"bridge client closed: {exc}") from None
            else:
                if resp.status_code == 403:
                    raise BridgeAuthError(
                        f"The server at {self.server} rejected the bridge token (403). Use the token the server "
                        f"printed as 'Bridge token: ...' or its ONE_CENT_BRIDGE_TOKEN.")
                if resp.status_code >= 500:
                    last_error = f"{method} {path} failed with HTTP {resp.status_code}"
                elif resp.status_code == 404:
                    raise BridgeUnknownAgent(f"{method} {path} refused (HTTP 404): {_error_text(resp)}")
                elif resp.status_code >= 400:
                    raise BridgeError(f"{method} {path} refused (HTTP {resp.status_code}): {_error_text(resp)}")
                else:
                    try:
                        data = resp.json()
                    except ValueError:
                        raise BridgeError(f"{method} {path} returned something that is not JSON") from None
                    return data if isinstance(data, dict) else {"data": data}
            if attempt + 1 < attempts:
                time.sleep(delay)
                delay = min(delay * 2, self.max_backoff)
        raise BridgeError(last_error or f"{method} {path} failed")

    # ---- Bridge API ------------------------------------------------------------------------------------------

    def register(self, agent_id: str, owner: str, kind: str, name: str, host: str, live: bool,
                 retries: int | None = None) -> dict:
        return self._request("POST", "/api/bridge/register", json={
            "agent_id": agent_id, "owner": owner, "kind": kind, "name": name, "host": host, "live": bool(live)},
            retries=retries)

    def heartbeat(self, agent_id: str) -> dict:
        return self._request("POST", "/api/bridge/heartbeat", json={"agent_id": agent_id}, retries=1)

    def work(self, agent_id: str, wait: float = 20) -> dict:
        """Long poll. Returns {"task": brief|None, "answers": [...], "cancel": [...]} with defaults filled."""
        wait_s = max(0, int(wait))
        data = self._request("GET", "/api/bridge/work", params={"agent_id": agent_id, "wait": wait_s},
                             timeout=wait_s + self.timeout)
        return {
            "task": data.get("task") or None,
            "answers": list(data.get("answers") or []),
            "cancel": [str(t) for t in (data.get("cancel") or [])],
        }

    def events(self, agent_id: str, task_id: str, events: list[dict]) -> dict:
        return self._request("POST", "/api/bridge/events",
                             json={"agent_id": agent_id, "task_id": task_id, "events": events})


def _error_text(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            return str(data.get("error") or data.get("detail") or data)
    except ValueError:
        pass
    return resp.text[:200]
