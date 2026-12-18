"""Replaceable server-side model adapter for the xAI Grok API.

Primary interface: the Responses API (POST /v1/responses), as the official docs
recommend. XAI_API=chat switches to the legacy chat-completions shape. The key
is read from the server environment or a local .env file. It is never logged,
never returned in an error and never sent to the browser.
"""
import os
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE_URL = "https://api.grok.com/v1"
CANDIDATE_MODEL = "grok-4.7"  # listed in the official docs; confirmed only by a successful probe


class LLMError(Exception):
    pass


def load_env_file(path=None):
    path = Path(path or ROOT / ".env")
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def to_responses_input(messages):
    """Translate the app's chat-style transcript into Responses API input items."""
    items = []
    for m in messages:
        if m["role"] == "tool":
            items.append({"type": "function_call_output", "call_id": m["tool_call_id"], "output": m["content"]})
            continue
        if m.get("content"):
            items.append({"role": m["role"], "content": m["content"]})
        for call in m.get("tool_calls") or []:
            items.append({"type": "function_call", "call_id": call["id"], "name": call["function"]["name"],
                          "arguments": call["function"]["arguments"]})
    return items


def from_responses_output(data):
    """Translate a Responses API result into the app's assistant message."""
    text, calls = [], []
    for item in data.get("output") or []:
        if item.get("type") == "function_call":
            calls.append({"id": item.get("call_id") or item.get("id"), "type": "function",
                          "function": {"name": item["name"], "arguments": item.get("arguments") or "{}"}})
        elif item.get("type") == "message":
            for part in item.get("content") or []:
                if part.get("type") in ("output_text", "text") and part.get("text"):
                    text.append(part["text"])
    message = {"role": "assistant", "content": "\n".join(text)}
    if calls:
        message["tool_calls"] = calls
    return message


class ChatClient:
    live = True

    def __init__(self, api_key, base_url=DEFAULT_BASE_URL, model=CANDIDATE_MODEL, timeout=120.0, api="responses", effort="low"):
        self._key = api_key
        self.base_url, self.model, self.timeout, self.api = base_url.rstrip("/"), model, timeout, api
        self.effort = effort
        self.last_usage = None  # token counts of the latest call, exactly as the provider reported them
        self.uncertain_attempts = 0  # requests that were sent but returned no usable response (billing unknown)
        self.pricing = None     # (input, output) in dollars per million tokens, only when configured
        self.label = f"live · {httpx.URL(self.base_url).host} · {model}"

    def __repr__(self):
        return f"ChatClient({self.label})"

    def _redact(self, text):
        return str(text).replace(self._key, "[key hidden]") if self._key else str(text)

    def _post(self, path, body):
        for attempt in (1, 2, 3, 4):  # quiet retries for a dropped or refused connection, never for a timeout
            try:
                response = httpx.post(self.base_url + path, json=body, timeout=self.timeout,
                                      headers={"Authorization": "Bearer " + self._key})
                break
            except httpx.TimeoutException:
                self.uncertain_attempts += 1
                raise LLMError(f"timed out after {self.timeout:.0f}s") from None
            except httpx.HTTPError as exc:
                self.uncertain_attempts += 1
                if attempt == 4:
                    raise LLMError(f"network error after 4 attempts: {type(exc).__name__}") from None
                time.sleep(1.5 * attempt)
        if response.status_code != 200:
            raise LLMError(self._redact(f"provider returned HTTP {response.status_code}: {response.text[:300]}"))
        try:
            return response.json()
        except ValueError:
            self.uncertain_attempts += 1
            raise LLMError("provider returned a non-JSON response") from None

    @staticmethod
    def _usage(data):
        u = data.get("usage") if isinstance(data, dict) else None
        if not isinstance(u, dict):
            return None
        tokens_in = u.get("input_tokens", u.get("prompt_tokens"))
        tokens_out = u.get("output_tokens", u.get("completion_tokens"))
        if type(tokens_in) is not int or type(tokens_out) is not int:
            return None
        ticks = u.get("cost_in_usd_ticks")  # provider-reported cost; 10,000,000,000 ticks = 1 US dollar
        return {"input": tokens_in, "output": tokens_out, "id": data.get("id") if isinstance(data.get("id"), str) else None,
                "cost_ticks": ticks if type(ticks) is int and ticks >= 0 else None}

    def complete(self, messages, tools):
        self.last_usage = None
        if self.api == "chat":
            body = {"model": self.model, "messages": messages}
            if tools:
                body.update(tools=tools, tool_choice="auto")
            try:
                data = self._post("/chat/completions", body)
                self.last_usage = self._usage(data)
                message = data["choices"][0]["message"]
                clean = {"role": "assistant", "content": message.get("content") or ""}
                if message.get("tool_calls"):
                    clean["tool_calls"] = [
                        {"id": c["id"], "type": "function", "function": {
                            "name": c["function"]["name"], "arguments": c["function"].get("arguments") or "{}"}}
                        for c in message["tool_calls"]]
                return clean
            except (KeyError, IndexError, TypeError):
                raise LLMError("provider returned an unexpected response shape") from None
        body = {"model": self.model, "input": to_responses_input(messages), "store": False}
        if tools:
            body["tools"] = [{"type": "function", **t["function"]} for t in tools]
            body["tool_choice"] = "auto"
        if self.effort:
            body["reasoning"] = {"effort": self.effort}
        try:
            data = self._post("/responses", body)
            self.last_usage = self._usage(data)
            return from_responses_output(data)
        except (KeyError, TypeError, AttributeError):
            raise LLMError("provider returned an unexpected response shape") from None

    def list_models(self):
        response = httpx.get(self.base_url + "/models", timeout=20, headers={"Authorization": "Bearer " + self._key})
        response.raise_for_status()
        return [m.get("id") for m in response.json().get("data", [])]


def from_env():
    """Return a live client, or None when no credentials are configured."""
    load_env_file()
    key = os.environ.get("XAI_API_KEY")
    if not key:
        return None
    client = ChatClient(key, os.environ.get("XAI_BASE_URL", DEFAULT_BASE_URL),
                      os.environ.get("XAI_MODEL", CANDIDATE_MODEL),
                      float(os.environ.get("XAI_TIMEOUT", "120")), os.environ.get("XAI_API", "responses"),
                      os.environ.get("XAI_REASONING_EFFORT", "low"))
    try:  # cost is shown only when both prices are configured by the operator
        client.pricing = (float(os.environ["XAI_PRICE_INPUT_PER_MTOK"]), float(os.environ["XAI_PRICE_OUTPUT_PER_MTOK"]))
    except (KeyError, ValueError):
        client.pricing = None
    return client
