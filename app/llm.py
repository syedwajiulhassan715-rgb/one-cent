"""Replaceable server-side model adapter (OpenAI-compatible chat completions with tools).

Default provider is the xAI Grok API. The key is read from the server environment
or a local .env file and is never sent to the browser.
"""
import json
import os
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


class LLMError(Exception):
    pass


def load_env_file(path=None):
    path = Path(path or ROOT / ".env")
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


class ChatClient:
    live = True

    def __init__(self, api_key, base_url, model, timeout=60.0):
        self.api_key, self.base_url, self.model, self.timeout = api_key, base_url.rstrip("/"), model, timeout
        host = httpx.URL(self.base_url).host
        self.label = f"live · {host} · {model}"

    def complete(self, messages, tools):
        body = {"model": self.model, "messages": messages, "temperature": 0}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        try:
            response = httpx.post(self.base_url + "/chat/completions", json=body, timeout=self.timeout,
                                  headers={"Authorization": "Bearer " + self.api_key})
        except httpx.TimeoutException:
            raise LLMError(f"timed out after {self.timeout:.0f}s") from None
        except httpx.HTTPError as exc:
            raise LLMError(f"network error: {type(exc).__name__}") from None
        if response.status_code != 200:
            raise LLMError(f"provider returned HTTP {response.status_code}: {response.text[:300]}")
        try:
            message = response.json()["choices"][0]["message"]
        except (ValueError, KeyError, IndexError):
            raise LLMError("provider returned an unexpected response shape") from None
        clean = {"role": "assistant", "content": message.get("content") or ""}
        if message.get("tool_calls"):
            clean["tool_calls"] = [
                {"id": c["id"], "type": "function",
                 "function": {"name": c["function"]["name"], "arguments": c["function"].get("arguments") or "{}"}}
                for c in message["tool_calls"]]
        return clean

    def list_models(self):
        response = httpx.get(self.base_url + "/models", timeout=20,
                             headers={"Authorization": "Bearer " + self.api_key})
        response.raise_for_status()
        return [m.get("id") for m in response.json().get("data", [])]


def from_env():
    """Return a live client, or None when no credentials are configured."""
    load_env_file()
    key = os.environ.get("XAI_API_KEY") or os.environ.get("ONE_CENT_API_KEY")
    if not key:
        return None
    return ChatClient(key, os.environ.get("ONE_CENT_BASE_URL", "https://api.x.ai/v1"),
                      os.environ.get("ONE_CENT_MODEL", "grok-4"),
                      float(os.environ.get("ONE_CENT_MODEL_TIMEOUT", "60")))
