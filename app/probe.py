"""Credential probe: one genuine tool call against the configured model.

Run:  python -m app.probe
"""
import json
import sys

from . import llm


def main():
    client = llm.from_env()
    if client is None:
        print("No model key. Set XAI_API_KEY in the environment or in .env")
        return 1
    tools = [{"type": "function", "function": {
        "name": "add_cents", "description": "Add two integer cent amounts.",
        "parameters": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                       "required": ["a", "b"]}}}]
    try:
        message = client.complete(
            [{"role": "user", "content": "Use the tool to add 5999 and 600 cents."}], tools)
    except llm.LLMError as exc:
        print("Model call failed:", exc)
        try:
            print("Models visible to this key:", ", ".join(client.list_models()))
        except Exception as inner:  # noqa: BLE001
            print("Could not list models:", type(inner).__name__)
        return 1
    calls = message.get("tool_calls") or []
    print(client.label)
    print("tool calls:", json.dumps([c["function"] for c in calls]))
    return 0 if calls else 1


if __name__ == "__main__":
    sys.exit(main())
