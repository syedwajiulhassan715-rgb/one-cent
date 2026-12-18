"""Live model probe: proves the key, the model ID and one genuine tool round trip.

Run:  python -m app.probe
Nothing about the key is printed. Exit code 0 only when the model called the
tool and then used the tool result.
"""
import json
import sys

from . import llm

TOOL = [{"type": "function", "function": {
    "name": "add_cents", "description": "Add two integer cent amounts and return the sum.",
    "parameters": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                   "required": ["a", "b"]}}}]


def main():
    client = llm.from_env()
    if client is None:
        print("NO KEY: set XAI_API_KEY in the environment or in .env (see .env.example)")
        return 1
    print(f"endpoint {client.base_url} · api {client.api} · model {client.model}")
    try:
        models = client.list_models()
        print("model listed for this key:", client.model in models, "| available:", ", ".join(sorted(models)[:12]))
    except Exception as exc:  # noqa: BLE001
        print("could not list models:", type(exc).__name__, "(continuing)")
    messages = [{"role": "user", "content": "Use the add_cents tool to add 5999 and 600, then tell me the sum."}]
    try:
        first = client.complete(messages, TOOL)
        calls = first.get("tool_calls") or []
        print("tool calls:", json.dumps([c["function"] for c in calls]))
        if not calls:
            print("FAILED: the model answered without calling the tool:", first.get("content", "")[:200])
            return 1
        args = json.loads(calls[0]["function"]["arguments"])
        messages += [first, {"role": "tool", "tool_call_id": calls[0]["id"],
                             "content": json.dumps({"sum": args["a"] + args["b"]})}]
        second = client.complete(messages, TOOL)
    except (llm.LLMError, ValueError, KeyError) as exc:
        print("FAILED:", exc)
        print("If the model ID is wrong set XAI_MODEL. For the legacy endpoint set XAI_API=chat.")
        return 1
    print("final answer:", (second.get("content") or "")[:200])
    ok = "6599" in (second.get("content") or "").replace(",", "").replace(".", "")
    print("LIVE PROBE PASSED" if ok else "FAILED: the answer does not contain 6599")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
