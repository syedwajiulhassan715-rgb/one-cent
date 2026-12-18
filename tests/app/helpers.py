"""Test helpers. The model is a scripted double (no live model is called by the test suite).
The verifier is the real protected one, reached through the application adapter."""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.llm import LLMError  # noqa: E402
from app.project import Project  # noqa: E402
from app.verifier_adapter import load_verifier  # noqa: E402

VERIFY, VERIFIER_LABEL = load_verifier()

PROMISE = "Spending available loyalty credit must never increase the amount due."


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
        self.steps, self.seen_tools = list(steps), []

    def complete(self, messages, tools):
        self.seen_tools.append([t["function"]["name"] for t in tools])
        if not self.steps:
            return {"role": "assistant", "content": "Done."}
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(messages)


def investigate_steps(comparison="after.total <= before.total", credit="min(balance, subtotal)"):
    return [
        lambda m: call("read_project"),
        lambda m: call("propose_check", promise_quote=PROMISE, comparison=comparison,
                       explanation="The bill with credit must not exceed the bill without it.",
                       scan_variable="subtotal"),
        lambda m: call("write_candidate", base_revision=last_tool(m, "revision"),
                       replacements=[{"target": "credit", "expression": credit}], rationale="Redeem credit."),
        lambda m: call("run_checks", candidate_hash=last_tool(m, "candidate_hash"),
                       check_id=last_tool(m, "check_id")),
        lambda m: call("request_decision", evidence_id=last_tool(m, "evidence_id"),
                       proposed_policy_change="Decide free delivery on goods before loyalty credit.",
                       unchanged="Threshold, fee and credit value stay the same."),
    ]


def repair_steps(basis="subtotal"):
    return [
        lambda m: call("write_candidate", base_revision=last_tool(m, "revision"),
                       replacements=[{"target": "delivery_basis", "expression": basis}], rationale="Approved."),
        lambda m: call("run_checks", candidate_hash=last_tool(m, "candidate_hash"),
                       check_id=last_tool(m, "check_id")),
        lambda m: call("submit_for_review", candidate_hash=last_tool(m, "candidate_hash"),
                       verification_id=last_tool(m, "verification_id")),
    ]


def make_project(steps, verify=VERIFY, label=VERIFIER_LABEL, authority=None):
    tmp = tempfile.mkdtemp(prefix="one_cent_test_")
    model = ScriptedModel(steps) if steps is not None else None
    return Project(verify=verify, verifier_label=label, llm=model, runtime_dir=tmp,
                   authority_enabled=authority, background=False, recording_path=None)


def start(project, request="Let customers spend their remaining loyalty balance at checkout, even a single cent. "
                           "Keep our existing delivery rules unless I approve a change.",
          threshold=6000, balance=1, fee=600):
    run_id = project.submit_request(request, threshold, balance, fee)
    project.assign(run_id)
    return run_id


def timeout_error():
    return LLMError("timed out after 1s")
