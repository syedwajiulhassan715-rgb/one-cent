"""Test helpers for the content lane. The model is a scripted double: no live model is called."""
import json
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.llm import LLMError  # noqa: E402

BASELINE = (ROOT / "shop" / "delivery.json").read_text(encoding="utf-8")
BANNER = "Enjoy free delivery when you spend {threshold} or more."
BRIEF = {"id": "task_copy_1", "title": "Friendlier free-delivery banner",
         "description": "The banner reads stiff. Make it warmer without changing what it promises.",
         "request": "Please make the free delivery banner sound friendlier.",
         "notes": "Keep it to one sentence."}


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": "c_" + name, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def last_tool(messages, key):
    """Find the newest tool result that contains `key` (the scripted double reads real tool output)."""
    for message in reversed(messages):
        if message["role"] == "tool":
            data = json.loads(message["content"])
            if key in data:
                return data[key]
    raise AssertionError("no tool result with " + key)


class ScriptedModel:
    """A scripted test double. Each step is a function of the conversation so far."""
    live = False
    label = "scripted test double (not AI)"
    timeout = 1.0

    def __init__(self, steps):
        self.steps, self.seen_tools, self.seen_messages = list(steps), [], []

    def complete(self, messages, tools):
        self.seen_tools.append([t["function"]["name"] for t in tools])
        self.seen_messages.append(list(messages))
        if not self.steps:
            return {"role": "assistant", "content": "Done."}
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(messages)


class BlockingModel(ScriptedModel):
    """Holds its first call open until the test releases it, like a slow provider."""

    def __init__(self, steps):
        super().__init__(steps)
        self.entered, self.release = threading.Event(), threading.Event()

    def complete(self, messages, tools):
        if not self.entered.is_set():
            self.entered.set()
            if not self.release.wait(10):
                raise LLMError("test never released the model call")
        return super().complete(messages, tools)


def edit_steps(entries=None, submit=True):
    steps = [
        lambda m: call("read_content"),
        lambda m: call("write_content", entries=entries or {"free_delivery_banner": BANNER},
                       rationale="Warmer wording, same promise."),
        lambda m: call("validate_content", candidate_hash=last_tool(m, "candidate_hash")),
    ]
    if submit:
        steps.append(lambda m: call("submit_for_review", candidate_hash=last_tool(m, "candidate_hash")))
    return steps


def make_lane(steps, lock=None, background=False, model=None):
    from app.content_agent import ContentLane
    tmp = tempfile.mkdtemp(prefix="one_cent_content_test_")
    if model is None and steps is not None:
        model = ScriptedModel(steps)
    return ContentLane(model, tmp, lock or threading.RLock(), background=background)


def timeout_error():
    return LLMError("timed out after 1s")
