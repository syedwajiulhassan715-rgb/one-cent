"""Shared project state, the six agent tools and the bounded model loop.

One in-memory project is shared by the client and the project-team views.
Authority lives here: only the client view can decide policy, only the PM view
can accept, and both are bound to a specific run, evidence, check and source hash.
"""
import copy
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from . import patch
from .exprlang import Comparison, ExprError
from .llm import LLMError
from .money import fmt

ROOT = Path(__file__).resolve().parent.parent
SHOP = ROOT / "shop"
RECORDING = ROOT / "recordings" / "recorded_run.json"
DECISION_QUESTION = "Should customers keep free delivery when loyalty credit takes their goods below the threshold?"
DEFAULTS = {"subtotal": 6000, "balance": 1, "threshold": 6000, "fee": 600}
MAX_TOOL_CALLS = 10
MAX_WRITES = 2  # one attempt plus one retry per phase
MAX_QUESTIONS = 3  # ask_team questions per run, across both phases
TEAM_ROLES = ("pm", "developer")  # who an ask_team question may be addressed to
ACTIVE = ("testing", "repairing")
# A run in one of these states owns the working copy. A new request can never replace it.
PROTECTED = ("assigned", "testing", "repairing", "awaiting_answer", "awaiting_decision", "verified")
TICKS_PER_USD = 10_000_000_000
SUPPORTED_SCOPE = ("This project supports one kind of change: how loyalty credit is redeemed and which goods value "
                   "decides free delivery, through the two editable expressions in shop/pricing.py. Rounding, "
                   "discounts, taxes, new fields, other files and anything outside checkout pricing are not supported.")
# Figures in a client-facing recommendation are refused: the client sees numbers only from verified evidence.
FIGURES = re.compile(r"\d|[€$£%]|\b(?:eur|euro|euros|cent|cents)\b", re.IGNORECASE)
COUNT_KEYS = ("increases", "comparison_failures", "credit_failures", "delivery_failures", "zero_balance_failures")
# One verifier call covers one threshold, one balance and one fee. A formula can bake those numbers in and
# misprice the next setting, so a source that passes at the task's settings is also run through the protected
# verifier at these fixed (threshold, balance, fee) settings, in cents, before it counts as verified or is accepted.
# They include balances above every control balance and above the basket, and fees and thresholds that differ.
OTHER_SETTINGS = ((6000, 1, 600), (6000, 2000, 600), (6000, 7000, 600), (6000, 1, 490), (6000, 600, 600),
                  (7537, 243, 600), (8217, 37, 490), (5000, 501, 600), (6000, 10000, 37), (9999, 75, 1250))

SYSTEM_PROMPT = (
    "You are the coding agent for one shop. Implement only the change the client authorized. Read the current "
    "source, request and promises. Quote the relevant sentence exactly. Write a comparison that would reveal a "
    "broken promise. Use tools for arithmetic and evidence. Keep unrelated policies unchanged. If fulfilling the "
    "request conflicts with another rule, show the smallest failing example and ask one concrete question. Never "
    "assume permission. After approval, edit only authorized expressions, rerun the original comparison and inspect "
    "independent failures. Stop on unsupported requests, ambiguous authority or repeated failure. Report only "
    "tool-observed results. Never claim a change has been applied until the server confirms it.\n\n"
    "All money is integer cents. Tools are offered only when they are usable in the current state. If the request "
    "is not about checkout pricing, explain why in one or two sentences and stop without editing anything.\n\n"
    "Work only through tool calls. A staged candidate is a disposable working copy: writing it changes nothing in "
    "the shop and is how evidence is gathered. First implement exactly what the client asked for using only the "
    "authorized expressions, then run the checks, even if you expect a conflict. Do not predict a test result: "
    "report what the tool returned. A question to the client must cite evidence from run_checks. The client and the project team can only be reached through request_decision "
    "and submit_for_review; a question written as plain text reaches nobody. If you must stop without finishing, "
    "reply with one line that starts with STOP: followed by the reason. If at any point you are blocked because the "
    "request or team_notes leave an engineering or product detail undecided that would change the code you write, "
    "and the project files and tool results do not settle it, ask the team with ask_team, before or after writing "
    "code. If you are not blocked, do not ask; proceed. "
    "read_project returns the task you were given: its title, description, client_request and team_instructions. "
    "Together they describe one piece of work. If they ask for different changes, ask the team which applies. "
    "If the task needs something outside supported_scope, reply STOP with the reason. Never implement a different "
    "request in place of the one you were given."
)
NUDGE = ("That reply contained no tool call, so nothing happened and nobody received it. Continue with one of the "
         "available tools ({tools}). If you must stop instead, reply with one line starting with STOP: and the reason.")
MAX_NUDGES = 2

TOOL_SPECS = {
    "read_project": ("Return the client request, policy settings, current revision, the shop's promises and the "
                     "editable pricing source, plus the expression rules.", {}, []),
    "propose_check": (
        "Freeze the check for this run before any test. promise_quote must be one sentence copied exactly from the "
        "promises. comparison is exactly one comparison that must hold for every order, written over before.total, "
        "after.total (also .subtotal .credit .shipping), subtotal, balance and credit with integer + and -. "
        "'before' is the receipt without loyalty credit, 'after' is the receipt from the candidate source. "
        "The server tests the comparison on a lower, an equal and a higher bill and rejects one that cannot fail.",
        {"promise_quote": {"type": "string"}, "comparison": {"type": "string"},
         "explanation": {"type": "string", "description": "Plain-language meaning for the client"},
         "scan_variable": {"type": "string", "enum": ["subtotal"]}},
        ["promise_quote", "comparison", "explanation", "scan_variable"]),
    "write_candidate": (
        "Write a staged pricing.py by replacing the right-hand side of authorized assignment lines only. "
        "Expressions may use the function's variable names, integer literals, + and -, min() and max(). "
        "Returns the staged source hash and a unified diff. If the accepted code already does what the task "
        "asks, pass an empty replacements list with your reason: the unchanged source is staged so that "
        "run_checks can confirm it, and nothing is edited.",
        {"base_revision": {"type": "integer"},
         "replacements": {"type": "array", "items": {"type": "object", "properties": {
             "target": {"type": "string", "enum": list(patch.TARGETS)}, "expression": {"type": "string"}},
             "required": ["target", "expression"]}},
         "rationale": {"type": "string"}},
        ["base_revision", "replacements", "rationale"]),
    "run_checks": (
        "Run the independent verifier on the staged candidate: the frozen comparison over 10,000 subtotals "
        "(1 to 10000 cents) at the selected balance and settings, plus protected business checks. "
        "increases = orders whose amount due is strictly higher than without credit. credit_failures = orders where "
        "the credit differs from min(balance, subtotal). delivery_failures = orders where delivery differs from "
        "deciding free delivery on the goods subtotal before credit; that alternative policy needs client approval. "
        "Each first_* field holds the earliest example as two receipts. A source that passes at the task's "
        "settings is then checked against the same business rules at other thresholds, balances and fees "
        "(other_settings); a failure there means the source is not verified.",
        {"candidate_hash": {"type": "string"}, "check_id": {"type": "string"}}, ["candidate_hash", "check_id"]),
    "request_decision": (
        "Pause and ask the client one concrete policy question, backed by evidence from run_checks. "
        "Only the client can answer. State the proposed policy change and what stays unchanged in plain words "
        "for a shop owner: no code and no variable names. Write no amounts, counts or other figures: the "
        "application shows the client the verified receipts and numbers itself, and refuses text with figures.",
        {"evidence_id": {"type": "string"}, "proposed_policy_change": {"type": "string"},
         "unchanged": {"type": "string"}}, ["evidence_id", "proposed_policy_change", "unchanged"]),
    "ask_team": (
        "Optional. Ask the project team one short engineering or product question, only when you are blocked: the "
        "request or team notes leave something undecided that changes the code you would write and the project "
        "files and tool results do not settle it. Offer two to four short answer options; the teammate may also "
        f"answer in free text. The run pauses until a teammate answers. At most {MAX_QUESTIONS} questions per run. "
        "Do not ask when you are not blocked. Never use this for the client's delivery policy; that goes through "
        "request_decision and only the client can answer it.",
        {"question": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}},
         "for": {"type": "string", "description": "Optional: id of the team member to ask (from team in "
                                                 "read_project). Defaults to the task's assignee."}},
        ["question", "options"]),
    "submit_for_review": (
        "Send a verified candidate to the project team. Only the PM can accept it.",
        {"candidate_hash": {"type": "string"}, "verification_id": {"type": "string"}},
        ["candidate_hash", "verification_id"]),
}


def tool_schema(name):
    description, properties, required = TOOL_SPECS[name]
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": required}}}


class ActionError(Exception):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status, self.reason = status, reason


def _new_id(prefix):
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


class Project:
    def __init__(self, verify=None, verifier_label="missing", llm=None, runtime_dir=None,
                 authority_enabled=None, background=True, recording_path=RECORDING):
        self.lock = threading.RLock()
        self.verify, self.verifier_label, self.llm = verify, verifier_label, llm
        # Approval and acceptance are real only with the production verifier (tests may inject a double).
        self.authority_enabled = (verifier_label == "production") if authority_enabled is None else authority_enabled
        self.background = background
        self.recording_path = recording_path
        self.workspace = Path(runtime_dir or ROOT / ".runtime") / "workspace"
        self.accepted_path = self.workspace / "shop" / "pricing.py"
        self.staged_path = self.workspace / "staged" / "pricing.py"
        self.probe_path = self.workspace / "probe" / "pricing.py"
        self.shell = patch.Shell((SHOP / "pricing.py").read_text(encoding="utf-8"))
        self.reset()

    # ------------------------------------------------------------------ files
    @staticmethod
    def _read(path):
        return path.read_text(encoding="utf-8")

    @staticmethod
    def _write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def reset(self):
        """Throw away the disposable working copy and start again from the shop baseline."""
        with self.lock:
            self.run = None
            if self.workspace.exists():
                shutil.rmtree(self.workspace)
            self._write(self.accepted_path, self._read(SHOP / "pricing.py"))
            self._write(self.workspace / "shop" / "PROMISES.md", self._read(SHOP / "PROMISES.md"))
            self.promises_text = self._read(self.workspace / "shop" / "PROMISES.md")
            self.promises = [line[2:].strip() for line in self.promises_text.splitlines() if line.startswith("- ")]
            self.revision, self.inputs_version = 1, 0
            self.settings, self.request = dict(DEFAULTS), ""
            self.history, self.notices = [], []

    def _notice(self, role, text):
        self.notices.append({"at": time.time(), "role": role, "text": text})
        del self.notices[:-6]

    # ----------------------------------------------------------- human actions
    def submit_request(self, request, threshold, balance, fee, notes="", task_id=None, task=None):
        request = (request or "").strip()
        if not request or len(request) > 600:
            raise ActionError(400, "Write the request in one to 600 characters.")
        for name, value, low in (("threshold", threshold, 1), ("balance", balance, 0), ("fee", fee, 0)):
            if type(value) is not int or not low <= value <= 10000:
                raise ActionError(400, f"{name} must be between {fmt(low)} and €100.00.")
        with self.lock:
            if self.run and self.run["status"] in PROTECTED:
                self._notice("server", f"Refused a new request: run {self.run['id']} is active and was left untouched.")
                raise ActionError(409, "Another change to the checkout is in work. It was left untouched and this "
                                       "request did not replace it.")
            if self.run and self.run["status"] not in ("accepted",):
                self._notice("server", f"Run {self.run['id']} was replaced by a new request. Its approvals are void.")
            self.request = request
            self.settings = {"subtotal": max(threshold, 1), "balance": balance, "threshold": threshold, "fee": fee}
            self.inputs_version += 1
            self.run = self._new_run()
            self.run["notes"], self.run["task_id"] = str(notes or "")[:600], task_id
            self.run["task"] = dict(task) if task else None
            self._event(self.run, "client", "request", {"request": request, "settings": dict(self.settings)})
            return self.run["id"]

    def _new_run(self):
        if self.staged_path.exists():
            self.staged_path.unlink()
        return {
            "id": _new_id("run"), "status": "requested", "phase": None, "request": self.request,
            "settings": dict(self.settings), "inputs_version": self.inputs_version,
            "base_revision": self.revision, "base_hash": patch.source_hash(self._read(self.accepted_path)),
            "events": [], "messages": [], "calls": 0, "writes": 0, "nudges": 0, "read": False, "check": None, "candidate": None,
            "evidence": {}, "latest_evidence_id": None, "first_failure_id": None, "decision_request": None,
            "approval": None, "verification": None, "corrected": None, "probes": [], "message": None, "error": None,
            "engine": getattr(self.llm, "label", None), "engine_live": bool(getattr(self.llm, "live", False)),
            "verifier": self.verifier_label, "notes": "", "task_id": None, "task": None, "model_input": None, "question": None, "answers": [], "questions_asked": 0,
            "metrics": {"model_calls": 0, "tool_calls": 0, "model_seconds": 0.0, "tokens_in": None, "tokens_out": None,
                        "calls_with_usage": 0, "cost_ticks": 0, "calls_with_cost": 0, "response_ids": [],
                        "uncertain_requests": 0},
            "clock": {"active": 0.0, "wait_client": 0.0, "wait_team": 0.0, "wait_pm": 0.0},
            "clock_since": time.time(), "created_at": time.time(), "ended_at": None,
        }

    CLOCK = {"assigned": "active", "testing": "active", "repairing": "active", "awaiting_decision": "wait_client",
             "awaiting_answer": "wait_team", "verified": "wait_pm"}
    ENDED = ("accepted", "closed", "failed", "stopped", "held")

    def _tick(self, run):
        """Book the time since the last change to whoever the run was waiting on."""
        now, bucket = time.time(), self.CLOCK.get(run["status"])
        if bucket:
            run["clock"][bucket] += now - run["clock_since"]
        run["clock_since"] = now

    def _status(self, run, status):
        self._tick(run)
        run["status"] = status
        if status in self.ENDED:
            run["ended_at"] = time.time()

    def _event(self, run, actor, name, args=None, result=None, ok=True):
        run["events"].append({"n": len(run["events"]) + 1, "at": time.time(), "actor": actor, "name": name,
                              "args": args, "result": result, "ok": ok, "phase": run["phase"]})

    def _current(self, run_id, role):
        if not self.run or self.run["id"] != run_id:
            self._notice(role, "Rejected a stale action: it referred to a request that is no longer current.")
            raise ActionError(409, "Stale: this action belongs to an earlier request. Nothing was changed.")
        return self.run

    def assign(self, run_id):
        with self.lock:
            run = self._current(run_id, "pm")
            if run["status"] not in ("requested", "failed", "stopped"):
                raise ActionError(409, f"This request is already {run['status']}.")
            if self.verify is None:
                raise ActionError(409, "The protected verifier is not installed yet, so the agent cannot run checks.")
            if self.llm is None:
                raise ActionError(409, "No model credentials are configured (XAI_API_KEY). No run was started.")
            if run["status"] != "requested":
                notes, task_id, task = run["notes"], run["task_id"], run["task"]
                run = self.run = self._new_run()
                run["notes"], run["task_id"], run["task"] = notes, task_id, task
                self._event(run, "pm", "retry")
            self._status(run, "assigned")
            run["messages"] = [{"role": "system", "content": SYSTEM_PROMPT},
                               {"role": "user", "content": "A client request has been assigned to you. "
                                                           "Begin by calling read_project."}]
            self._event(run, "pm", "assign")
        self._spawn(run, "investigate")

    def decide(self, run_id, evidence_id, inputs_version, decision):
        with self.lock:
            run = self._current(run_id, "client")
            if not self.authority_enabled:
                raise ActionError(409, "Approval is blocked: the independent verifier is not the production one.")
            if run["status"] != "awaiting_decision":
                raise ActionError(409, f"No decision is pending (status: {run['status']}).")
            pending = run["decision_request"]
            if (evidence_id != pending["evidence_id"] or inputs_version != self.inputs_version
                    or run["base_revision"] != self.revision):
                self._notice("client", "Rejected a stale approval: evidence, inputs or revision have changed.")
                raise ActionError(409, "Stale approval: the evidence, inputs or revision changed. Nothing was approved.")
            if decision == "hold":
                self._status(run, "held")
                self._event(run, "client", "decision", {"decision": "Hold release"})
                return
            if decision != "keep_free_delivery":
                raise ActionError(400, "Unknown decision.")
            run["approval"] = {
                "by": "Client (demo identity)", "at": time.time(), "decision": "Keep free delivery",
                "question": DECISION_QUESTION, "evidence_id": evidence_id, "check_id": run["check"]["id"],
                "request": run["request"], "settings": dict(run["settings"]), "base_revision": run["base_revision"],
                "proposed_policy_change": pending["proposed_policy_change"],
            }
            self._event(run, "client", "decision", {"decision": "Keep free delivery", "evidence_id": evidence_id})
            run["messages"].append({"role": "user", "content": (
                "The server recorded the client's decision: \"Keep free delivery\". Approved policy change: "
                f"{pending['proposed_policy_change']} The expression delivery_basis is now authorized for this "
                f"request only. Repair the staged source, rerun the frozen check {run['check']['id']} and submit "
                "for review only after a passing verification.")})
            self._status(run, "repairing")
        self._spawn(run, "repair")

    def accept(self, run_id, candidate_hash, verification_id):
        with self.lock:
            run = self._current(run_id, "pm")
            if run["status"] == "verified" and run["candidate"]["hash"] == patch.source_hash(self._read(self.accepted_path)):
                raise ActionError(409, "Nothing to accept: the staged source is identical to the accepted revision. "
                                       "Close the task as 'no source change' instead. No revision was created.")
            if not self.authority_enabled:
                raise ActionError(409, "Acceptance is blocked: the independent verifier is not the production one.")
            if run["status"] == "accepted":
                raise ActionError(409, "Already accepted. No second change was applied.")
            if run["status"] != "verified":
                raise ActionError(409, f"Nothing verified to accept (status: {run['status']}).")
            verification = run["verification"]
            staged = self._read(self.staged_path)
            if (verification["id"] != verification_id or verification["hash"] != candidate_hash
                    or patch.source_hash(staged) != candidate_hash or run["base_revision"] != self.revision):
                self._notice("pm", "Rejected a stale acceptance: the verified hash does not match the staged source.")
                raise ActionError(409, "Stale acceptance: the verified hash does not match. Nothing was changed.")
            recheck = self._verify_source(run, staged)
            if recheck.get("error") or not recheck["passed"]:
                self._status(run, "failed")
                run["error"] = "The protected recheck at acceptance did not pass."
                raise ActionError(409, run["error"])
            self._write(self.accepted_path, staged)
            self.revision += 1
            self._status(run, "accepted")
            run["accepted"] = {"revision": self.revision, "hash": candidate_hash, "at": time.time()}
            self._event(run, "pm", "accept", {"candidate_hash": candidate_hash, "verification_id": verification_id},
                        {"revision": self.revision, "recheck_passed": True})
            self.history.append({
                "revision": self.revision, "hash": candidate_hash, "request": run["request"],
                "settings": dict(run["settings"]), "check": run["check"]["comparison"],
                "client_decision": run["approval"]["decision"] if run["approval"] else "No policy decision was needed",
                "accepted_by": "Project team (demo identity)", "verification_id": verification_id,
                "engine": run["engine"], "at": time.time(), "receipts": copy.deepcopy(run["corrected"]),
                "promise_quote": run["check"]["promise_quote"],
                "genuine": bool(run["engine_live"] and self.verifier_label == "production")})
            self._save_recording(run)

    def close_no_change(self, run_id, by="Project team"):
        """Close a verified run whose staged source is byte-identical to the accepted revision.
        Nothing is written and no revision is created. Only a passing, rechecked run can be closed this way."""
        with self.lock:
            run = self._current(run_id, "pm")
            if not self.authority_enabled:
                raise ActionError(409, "Closing is blocked: the independent verifier is not the production one.")
            if run["status"] != "verified":
                raise ActionError(409, f"Only a verified run can be closed this way (status: {run['status']}).")
            accepted = self._read(self.accepted_path)
            staged = self._read(self.staged_path)
            if (patch.source_hash(staged) != patch.source_hash(accepted) or run["verification"]["hash"] != patch.source_hash(staged)
                    or run["base_revision"] != self.revision):
                raise ActionError(409, "This run changes the source, so it must be accepted, not closed.")
            recheck = self._verify_source(run, staged)
            if recheck.get("error") or not recheck["passed"]:
                self._status(run, "failed")
                run["error"] = "The protected recheck at closing did not pass."
                raise ActionError(409, run["error"])
            run["no_change"] = True
            self._status(run, "closed")
            run["closed"] = {"revision": self.revision, "hash": patch.source_hash(accepted), "at": time.time(), "by": by}
            self._event(run, "pm", "close_no_change", {"by": by}, {"revision": self.revision, "recheck_passed": True,
                                                                 "source_changed": False})

    def answer(self, run_id, question_id, text, by, by_id=None):
        """A teammate answers the agent's engineering question. The agent then continues with that answer.
        Any team member may answer, not only the one the question was addressed to; who answered is recorded."""
        text = " ".join(str(text or "").split())[:400]
        if not text:
            raise ActionError(400, "Write an answer first.")
        with self.lock:
            run = self._current(run_id, "team")
            question = run["question"]
            if run["status"] != "awaiting_answer" or not question or question["id"] != question_id:
                raise ActionError(409, "This question is no longer open.")
            question.update(answer=text, answered_by=by, answered_by_id=by_id, answered_at=time.time())
            run["answers"].append(dict(question))
            run["question"] = None
            self._event(run, "team", "answer", {"answer": text, "by": by, "by_id": by_id, "for": question.get("for")})
            run["messages"].append({"role": "user", "content": f"Answer from the team ({by}): {text}"})
            phase = run["phase"]
        self._spawn(run, phase, resume=True)

    def cancel(self, run_id, by):
        """Stop a run that has not been accepted. Nothing staged is applied."""
        with self.lock:
            run = self._current(run_id, "team")
            if run["status"] in self.ENDED:
                raise ActionError(409, f"This run has already ended ({run['status']}).")
            self._status(run, "stopped")
            run["message"] = f"Cancelled by {by}. Nothing was applied."
            run["question"] = None
            self._event(run, "team", "cancel", {"by": by})

    def probe_fix(self, run_id, kind, expressions=None):
        """PM-injected candidate (not AI). Checked by the same verifier; never touches the staged candidate."""
        kinds = {
            "disable_credit": ("Disable loyalty credit", {"credit": "0"}),
            "free_delivery_everywhere": ("Make all delivery free", {"delivery_basis": "threshold"}),
            "one_cent_special_case": ("Special-case a one-cent credit", {"delivery_basis": "subtotal - credit + 1"}),
        }
        with self.lock:
            run = self._current(run_id, "pm")
            if not run["candidate"] or not run["check"] or run["status"] in ACTIVE:
                raise ActionError(409, "A fake fix can be tested once the agent has a candidate and is not mid-run.")
            if kind == "custom":
                label, replacements = "Custom expressions", dict(expressions or {})
            elif kind in kinds:
                label, replacements = kinds[kind]
            else:
                raise ActionError(400, "Unknown fake fix.")
            staged = self._read(self.staged_path)
            try:
                source = self.shell.replace(staged, replacements, set(patch.TARGETS))
            except patch.PatchError as exc:
                raise ActionError(400, str(exc)) from None
            self._write(self.probe_path, source)
            source = self._read(self.probe_path)
            result = self._verify_source(run, source)
            entry = {"id": _new_id("probe"), "kind": kind, "label": label, "author": "Project team (manual, not AI)",
                     "hash": patch.source_hash(source), "diff": patch.unified_diff(staged, source),
                     "result": result, "passed": bool(result.get("passed")),
                     "staged_hash_after": patch.source_hash(self._read(self.staged_path))}
            run["probes"] = (run["probes"] + [entry])[-4:]
            self._event(run, "pm", "fake_fix", {"kind": label}, {"passed": entry["passed"]}, ok=True)
            return entry

    # --------------------------------------------------------------- verifier
    def _verify_source(self, run, source):
        """Compile the given source text and run the protected verifier with the frozen comparison."""
        try:
            quote = self.shell.compile(source)
        except patch.PatchError as exc:
            return {"error": f"Source rejected: {exc}"}
        comparison, balance = run["check"]["_compiled"], run["settings"]["balance"]

        def compare(before, after):
            return comparison.evaluate(before, after, balance)

        try:
            result = self.verify(quote, compare, threshold=run["settings"]["threshold"], balance=balance,
                                 fee=run["settings"]["fee"])
        except ValueError as exc:
            return {"error": f"The verifier blocked this run: {exc}"}
        except Exception as exc:  # noqa: BLE001 - a checker crash is never a pass
            return {"error": f"The verifier crashed ({type(exc).__name__}). Treated as not passed."}
        if not isinstance(result, dict) or type(result.get("passed")) is not bool or any(
                type(result.get(k)) is not int for k in COUNT_KEYS + ("scanned",)):
            return {"error": "The verifier returned a result outside the agreed contract. Treated as not passed."}
        clean = any(result[k] for k in COUNT_KEYS) is False and not result.get("control_failures")
        if result["passed"] and not clean:
            return {"error": "The verifier reported a pass alongside failures. Treated as not passed."}
        if result["passed"]:
            result = dict(result, other_settings=self._verify_elsewhere(run, quote))
            if result["other_settings"]["failed"]:
                result["passed"] = False
        return result

    def _verify_elsewhere(self, run, quote):
        """Run the protected verifier on the same compiled source at the other fixed settings.
        The business rules decide there; the model's comparison is tied to the task's own settings.
        Anything but a clean pass at a setting counts as a failure of that setting."""
        own = (run["settings"]["threshold"], run["settings"]["balance"], run["settings"]["fee"])
        checked, failures = [], []
        for threshold, balance, fee in OTHER_SETTINGS:
            if (threshold, balance, fee) == own:
                continue
            setting = {"threshold": threshold, "balance": balance, "fee": fee}
            checked.append(setting)
            try:
                other = self.verify(quote, lambda before, after: True, threshold=threshold, balance=balance, fee=fee)
                ok = (isinstance(other, dict) and other.get("passed") is True
                      and not any(other.get(k) for k in COUNT_KEYS) and not other.get("control_failures"))
            except Exception as exc:  # noqa: BLE001 - a blocked or crashed call is never a pass
                other, ok = {"error": f"{type(exc).__name__}: {exc}"[:200]}, False
            if not ok:
                failure = {"settings": setting}
                if isinstance(other, dict):
                    for key in COUNT_KEYS + ("error",):
                        if other.get(key):
                            failure[key] = other[key]
                    controls = other.get("control_failures") or []
                    if controls:
                        failure["control_failures"] = len(controls)
                    example = other.get("first_increase") or other.get("first_policy_failure") or (
                        {"before": controls[0]["expected"], "after": controls[0]["actual"],
                         "balance": controls[0]["balance"]} if controls else None)
                    if example:
                        failure["example"] = copy.deepcopy(example)
                failures.append(failure)
        return {"checked": len(checked), "failed": len(failures), "settings": checked, "failures": failures[:3]}

    # ------------------------------------------------------------------ tools
    def _available(self, run):
        if not run["read"]:
            return ["read_project"]
        names = self._work_tools(run)
        if self._may_ask(run, names):
            names.insert(1, "ask_team")  # offered whenever the agent may be blocked; the model decides whether to use it
        return names

    @staticmethod
    def _decision_pending(run):
        return run["status"] == "awaiting_decision" or bool(run["decision_request"] and not run["approval"])

    def _may_ask(self, run, names):
        """ask_team: in the assigned/testing and repairing phases, under the per-run cap, never while the client's
        decision is pending and never in place of request_decision when the evidence calls for the client."""
        return (run["status"] in ("assigned",) + ACTIVE and run["questions_asked"] < MAX_QUESTIONS
                and not self._decision_pending(run) and "request_decision" not in names)

    def _work_tools(self, run):
        names = ["read_project"]
        if not run["check"]:
            return names + ["propose_check"]
        if run["writes"] < MAX_WRITES:
            names.append("write_candidate")
        if run["candidate"]:
            names.append("run_checks")
            evidence = run["evidence"].get(run["latest_evidence_id"] or "")
            if evidence and evidence["candidate_hash"] == run["candidate"]["hash"] and "result" in evidence:
                if evidence["result"]["passed"]:
                    names.append("submit_for_review")
                elif run["phase"] == "investigate" and self._delivery_conflict(evidence["result"]):
                    names.append("request_decision")
        return names

    @staticmethod
    def _delivery_conflict(result):
        """True when the evidence shows the delivery policy question, in the sweep or in a control order."""
        return result["delivery_failures"] > 0 or any(
            c["actual"]["credit"] == c["expected"]["credit"] and c["actual"]["shipping"] != c["expected"]["shipping"]
            for c in result.get("control_failures") or []) or any(
            f.get("delivery_failures") and not f.get("credit_failures")
            for f in (result.get("other_settings") or {}).get("failures") or [])

    def _authorized(self, run):
        return {"credit", "delivery_basis"} if run["approval"] else {"credit"}

    def tool_read_project(self, run, args):
        run["read"] = True
        task = run["task"] or {}
        given = {
            "task": {"id": task.get("id"), "title": task.get("title"), "description": task.get("description") or None,
                     "client_request": run["request"], "team_instructions": run["notes"] or None,
                     "created_from": task.get("origin") or "client view"},
            "supported_scope": SUPPORTED_SCOPE,
            "accepted_revision": {"number": self.revision,
                                  "hash": patch.source_hash(self._read(self.accepted_path))[:12],
                                  "number_when_task_was_queued": task.get("queued_at_revision"),
                                  "changed_while_task_was_queued": (task.get("queued_at_revision") != self.revision
                                                                    if task.get("queued_at_revision") else None)},
            "team": self._team_list(),
            "previous_decisions": [{"revision": h["revision"], "client_request": h["request"],
                                    "client_decision": h["client_decision"],
                                    "settings_cents": {"loyalty_balance": h["settings"]["balance"],
                                                       "free_delivery_threshold": h["settings"]["threshold"],
                                                       "delivery_fee": h["settings"]["fee"]}} for h in self.history],
        }
        if run["model_input"] is None:
            run["model_input"] = copy.deepcopy(given)  # audit copy of what the model was actually handed
        return {
            **given,
            "request": run["request"], "team_notes": run["notes"] or None, "revision": self.revision,
            "settings_cents": {"loyalty_balance": run["settings"]["balance"],
                               "free_delivery_threshold": run["settings"]["threshold"],
                               "delivery_fee": run["settings"]["fee"]},
            "promises": self.promises_text,
            "pricing_source": {"path": "shop/pricing.py", "text": self._read(self.staged_path)
                               if run["candidate"] else self._read(self.accepted_path)},
            "editable_expressions": list(patch.TARGETS),
            "authorized_now": sorted(self._authorized(run)),
            "frozen_check": {k: run["check"][k] for k in ("id", "comparison")} if run["check"] else None,
        }

    def tool_propose_check(self, run, args):
        if run["check"]:
            return {"error": "The check for this run is frozen and cannot be replaced.", "check_id": run["check"]["id"]}
        quote = " ".join(str(args.get("promise_quote", "")).split()).strip("\"'“” ")
        if quote not in self.promises:
            return {"error": "promise_quote must be one complete sentence copied exactly from PROMISES.md."}
        if args.get("scan_variable") != "subtotal":
            return {"error": "scan_variable must be 'subtotal'."}
        try:
            comparison = Comparison(str(args.get("comparison", "")))
        except ExprError as exc:
            return {"error": f"Comparison rejected: {exc}"}
        probes = comparison.probe()
        if probes["higher"]:
            return {"error": "Comparison rejected: it still passes when the bill with credit is higher.",
                    "self_test": probes}
        if not probes["lower"]:
            return {"error": "Comparison rejected: it fails even when the bill with credit is lower.",
                    "self_test": probes}
        if not probes["small_basket"]:
            return {"error": "Comparison rejected: it fails on a correct receipt where the basket is smaller than "
                             "the loyalty balance, so credit is limited to the goods price.", "self_test": probes}
        run["check"] = {"id": _new_id("check"), "promise_quote": quote, "comparison": comparison.text,
                        "explanation": str(args.get("explanation", ""))[:400], "scan_variable": "subtotal",
                        "self_test": probes, "frozen_at": time.time(), "_compiled": comparison}
        return {"check_id": run["check"]["id"], "frozen": True, "comparison": comparison.text, "self_test": probes}

    def tool_write_candidate(self, run, args):
        if args.get("base_revision") != self.revision or run["base_revision"] != self.revision:
            return {"error": f"Stale base revision. The current revision is {self.revision}."}
        replacements = {}
        for item in args.get("replacements") or []:
            if not isinstance(item, dict) or item.get("target") in replacements:
                return {"error": "Each replacement needs a distinct target and an expression."}
            replacements[item.get("target")] = item.get("expression")
        accepted = self._read(self.accepted_path)
        base = self._read(self.staged_path) if run["candidate"] else accepted
        try:  # everything is validated before the first byte is written
            # An empty list edits nothing: the source is staged as it is so the checks can confirm it.
            source = self.shell.replace(base, replacements, self._authorized(run)) if replacements else base
        except patch.PatchError as exc:
            return {"error": f"Edit rejected before any write: {exc}"}
        self._write(self.staged_path, source)
        source = self._read(self.staged_path)  # re-read: the file on disk is the candidate
        exprs = self.shell.expressions(source)
        run["writes"] += 1
        run["candidate"] = {"hash": patch.source_hash(source), "source": source,
                            "diff": patch.unified_diff(accepted, source),
                            "expressions": {t: e.text for t, e in exprs.items()},
                            "rationale": str(args.get("rationale", ""))[:400], "phase": run["phase"]}
        # The model's own statement that nothing needs editing: no replacements, source identical to accepted.
        run["declared_no_change"] = not replacements and run["candidate"]["hash"] == patch.source_hash(accepted)
        return {"candidate_hash": run["candidate"]["hash"], "diff": run["candidate"]["diff"],
                "source_changed": run["candidate"]["hash"] != patch.source_hash(accepted),
                "writes_left_in_phase": MAX_WRITES - run["writes"]}

    def tool_run_checks(self, run, args):
        source = self._read(self.staged_path)
        if args.get("candidate_hash") != patch.source_hash(source):
            return {"error": "candidate_hash does not match the staged source."}
        if args.get("check_id") != run["check"]["id"]:
            return {"error": "check_id does not match the frozen check."}
        result = self._verify_source(run, source)
        evidence_id = _new_id("ev")
        entry = {"id": evidence_id, "candidate_hash": patch.source_hash(source), "check_id": run["check"]["id"],
                 "phase": run["phase"], "at": time.time(), "verifier": self.verifier_label}
        run["latest_evidence_id"] = evidence_id
        if result.get("error"):
            entry["error"] = result["error"]
            run["evidence"][evidence_id] = entry
            return {"error": result["error"], "evidence_id": evidence_id, "passed": False}
        entry["result"] = result
        run["evidence"][evidence_id] = entry
        if not result["passed"] and not run["first_failure_id"]:
            run["first_failure_id"] = evidence_id
        summary = {"evidence_id": evidence_id, "passed": result["passed"], "scanned": result["scanned"],
                   "coverage": "subtotals 1..10000 cents at the selected balance, threshold and fee"}
        for key in COUNT_KEYS + ("first_increase", "first_comparison_failure", "first_policy_failure"):
            summary[key] = result.get(key)
        controls = result.get("control_failures") or []
        summary["control_failures"] = {"count": len(controls), "first": controls[:2]}
        other = result.get("other_settings")
        if other:
            summary["other_settings"] = {"checked": other["checked"], "failed": other["failed"],
                                         "first_failures": other["failures"][:2]}
            if other["failed"]:
                summary["note"] = ("The source passes at this task's settings but breaks the same business rules at "
                                   "other legal settings. Do not build this task's numbers into a formula.")
        if result["passed"]:
            verification = {"id": _new_id("ver"), "hash": entry["candidate_hash"], "evidence_id": evidence_id}
            run["verification"] = verification
            summary["verification_id"] = verification["id"]
            first = run["evidence"].get(run["first_failure_id"] or "")
            example = first and (first["result"].get("first_increase") or first["result"].get("first_policy_failure"))
            if example:
                s = run["settings"]
                run["corrected"] = {"first_attempt": example["after"], "without_credit": example["before"],
                                    "corrected": self.shell.compile(source)(
                                        example["after"]["subtotal"], s["balance"], s["threshold"], s["fee"]),
                                    "hash": entry["candidate_hash"]}
        return summary

    def tool_request_decision(self, run, args):
        evidence = run["evidence"].get(args.get("evidence_id") or "")
        if not evidence or evidence["id"] != run["latest_evidence_id"] or "result" not in evidence:
            return {"error": "evidence_id must be the latest run_checks result."}
        for field in ("proposed_policy_change", "unchanged"):
            if FIGURES.search(str(args.get(field, ""))):
                return {"error": f"{field} contains figures. The application shows the client the verified amounts "
                                 "and counts itself. Rewrite it in words only: no digits, amounts or currency."}
        result = evidence["result"]
        example = result["first_increase"] or result["first_policy_failure"]
        shown, settings, elsewhere = result, dict(run["settings"]), False
        if not example:  # the conflict only shows at another verified setting: show that one, labelled as such
            for failure in (result.get("other_settings") or {}).get("failures") or []:
                if failure.get("example") and failure.get("delivery_failures"):
                    shown = {"scanned": result["scanned"], "increases": failure.get("increases", 0),
                             "delivery_failures": failure["delivery_failures"]}
                    example, settings, elsewhere = failure["example"], {**settings, **failure["settings"]}, True
                    break
        run["decision_request"] = {
            # Every figure the client sees comes from here: verifier output and the settings it was run at.
            "evidence_summary": {"scanned": shown["scanned"], "increases": shown["increases"],
                                 "delivery_failures": shown["delivery_failures"], "settings": settings,
                                 "at_other_settings": elsewhere, "example": copy.deepcopy(example)},
            "evidence_id": evidence["id"], "question": DECISION_QUESTION,
            "proposed_policy_change": str(args.get("proposed_policy_change", ""))[:400],
            "unchanged": str(args.get("unchanged", ""))[:400], "options": ["Keep free delivery", "Hold release"]}
        self._status(run, "awaiting_decision")
        return {"paused": True, "note": "Waiting for the client. Only the client view can answer."}

    @staticmethod
    def _members():
        from .workspace import MEMBERS  # imported here: workspace imports this module
        return {m["id"]: m for m in MEMBERS}

    def _team_list(self):
        return [{"id": m["id"], "name": m["name"], "title": m["title"]}
                for m in self._members().values() if m["role"] in TEAM_ROLES]

    def tool_ask_team(self, run, args):
        question = " ".join(str(args.get("question", "")).split())[:300]
        raw = args.get("options")
        options = [" ".join(str(o).split())[:110] for o in (raw if isinstance(raw, list) else []) if str(o).strip()]
        if not question:
            return {"error": "Write one concrete question."}
        if not 2 <= len(options) <= 4:
            return {"error": "Offer two to four short answer options."}
        members = self._members()
        default = (run["task"] or {}).get("assignee")
        target = args.get("for")
        target = default if target in (None, "") else str(target).strip()
        if target is None or target == "team":
            target = "team"
        elif target not in members:
            return {"error": f"Unknown team member {target!r}. Use one of: "
                             + ", ".join(m["id"] for m in self._team_list()) + "."}
        elif members[target]["role"] not in TEAM_ROLES:
            return {"error": "ask_team reaches the project team only. A question for the client goes through "
                             "request_decision, backed by evidence from run_checks."}
        run["questions_asked"] += 1
        run["question"] = {"id": _new_id("q"), "question": question, "options": options, "asked_at": time.time(),
                           "phase": run["phase"], "for": target, "number": run["questions_asked"]}
        run["resume_status"] = run["status"]
        self._status(run, "awaiting_answer")
        return {"paused": True, "note": "Waiting for a teammate. Their answer arrives as the next message."}

    def tool_submit_for_review(self, run, args):
        verification = run["verification"]
        staged_hash = patch.source_hash(self._read(self.staged_path))
        if (not verification or args.get("verification_id") != verification["id"]
                or args.get("candidate_hash") != verification["hash"] or staged_hash != verification["hash"]):
            return {"error": "No passing verification matches this candidate hash."}
        self._status(run, "verified")
        return {"submitted": True, "note": "Waiting for the project team. Nothing is applied until the PM accepts."}

    # ------------------------------------------------------------- agent loop
    def _spawn(self, run, phase, resume=False):
        if self.background:
            threading.Thread(target=self._phase, args=(run, phase, resume), daemon=True).start()
        else:
            self._phase(run, phase, resume)

    def _fail(self, run, reason):
        self._status(run, "failed")
        run["error"] = reason
        self._event(run, "server", "failure", None, {"reason": reason}, ok=False)

    def _phase(self, run, phase, resume=False):
        with self.lock:
            if self.run is not run:
                return
            if resume:
                self._status(run, run.pop("resume_status", None) or ("testing" if phase == "investigate" else "repairing"))
            else:
                self._status(run, "testing" if phase == "investigate" else "repairing")
                run.update(phase=phase, calls=0, writes=0, nudges=0)
        try:
            while True:
                with self.lock:
                    if self.run is not run or run["status"] not in ACTIVE:
                        return
                    if run["calls"] >= MAX_TOOL_CALLS:
                        return self._fail(run, f"The agent used all {MAX_TOOL_CALLS} tool calls in this phase "
                                               "without finishing. The last good revision is unchanged.")
                    tools = [tool_schema(name) for name in self._available(run)]
                    messages = list(run["messages"])
                    run["waiting_since"] = time.time()
                started, unsure = time.time(), getattr(self.llm, "uncertain_attempts", 0)
                try:
                    message = self.llm.complete(messages, tools)
                finally:
                    with self.lock:  # attempts that got no response: any charge for them is unknown to us
                        run["metrics"]["uncertain_requests"] += getattr(self.llm, "uncertain_attempts", 0) - unsure
                with self.lock:
                    run["waiting_since"] = None
                    m = run["metrics"]
                    m["model_calls"] += 1
                    m["model_seconds"] += time.time() - started
                    usage = getattr(self.llm, "last_usage", None)
                    rid = usage.get("id") if usage else None
                    if usage and rid and rid in m["response_ids"]:
                        m["model_calls"] -= 1  # the same provider response seen twice is one call, counted once
                    elif usage:
                        if rid:
                            m["response_ids"].append(rid)
                        m["tokens_in"] = (m["tokens_in"] or 0) + usage["input"]
                        m["tokens_out"] = (m["tokens_out"] or 0) + usage["output"]
                        m["calls_with_usage"] += 1
                        if usage.get("cost_ticks") is not None:
                            m["cost_ticks"] += usage["cost_ticks"]
                            m["calls_with_cost"] += 1
                    if self.run is not run or run["status"] not in ACTIVE:
                        return
                    run["messages"].append(message)
                    calls = message.get("tool_calls") or []
                    if message.get("content"):
                        self._event(run, "agent", "message", None, {"text": message["content"][:700]})
                    if not calls:
                        text = (message.get("content") or "").strip()
                        if not text.upper().startswith("STOP") and run["nudges"] < MAX_NUDGES:
                            run["nudges"] += 1
                            self._event(run, "server", "nudge", None, {"reason": "reply without a tool call"})
                            run["messages"].append({"role": "user", "content": NUDGE.format(
                                tools=", ".join(self._available(run)))})
                            continue
                        self._status(run, "stopped")
                        run["declined"] = text.upper().startswith("STOP")
                        run["message"] = text[4:].lstrip(": ").strip() if text.upper().startswith("STOP") else (
                            text or "The agent stopped without calling a tool.")
                        return
                    for call in calls:
                        result = self._dispatch(run, call)
                        run["messages"].append({"role": "tool", "tool_call_id": call["id"],
                                                "content": json.dumps(result)})
        except LLMError as exc:
            with self.lock:
                if self.run is run:
                    run["waiting_since"] = None
                    self._fail(run, f"Model call failed: {exc}. Nothing was applied. You can retry.")
        except Exception as exc:  # noqa: BLE001
            with self.lock:
                if self.run is run:
                    self._fail(run, f"Internal error in the agent loop: {type(exc).__name__}: {exc}")

    def _dispatch(self, run, call):
        name = call["function"]["name"]
        if run["status"] not in ACTIVE:
            return {"error": "The run is paused. No further tools in this turn."}
        if run["calls"] >= MAX_TOOL_CALLS:
            return {"error": "Tool-call cap reached."}
        run["calls"] += 1
        run["metrics"]["tool_calls"] += 1
        try:
            args = json.loads(call["function"].get("arguments") or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            args, result = {}, {"error": "Tool arguments must be a JSON object."}
        else:
            if name == "ask_team" and run["questions_asked"] >= MAX_QUESTIONS:
                result = {"error": f"The question limit for this run ({MAX_QUESTIONS}) is reached. Continue with the "
                                   "answers you have, or reply STOP: with the reason.",
                          "available": self._available(run)}
            elif name == "ask_team" and self._decision_pending(run):
                result = {"error": "The client's decision is pending. ask_team cannot be used for it.",
                          "available": self._available(run)}
            elif name not in self._available(run):
                result = {"error": f"Tool {name!r} is not available in the current state.",
                          "available": self._available(run)}
            else:
                result = getattr(self, "tool_" + name)(run, args)
        shown = {k: v for k, v in result.items() if k not in ("pricing_source", "promises")}
        self._event(run, "agent", name, args, shown, ok="error" not in result)
        return result

    # ------------------------------------------------------------------ views
    def _preview(self):
        quote = self.shell.compile(self._read(self.accepted_path))
        s = self.settings
        return {"revision": self.revision, "without_credit": quote(s["subtotal"], 0, s["threshold"], s["fee"]),
                "with_credit": quote(s["subtotal"], s["balance"], s["threshold"], s["fee"])}

    def checkout_quote(self, subtotal):
        """Price one basket on the accepted revision, with and without the loyalty balance."""
        if type(subtotal) is not int or not 1 <= subtotal <= 10000:
            raise ActionError(400, "The basket must be between €0.01 and €100.00.")
        with self.lock:
            quote = self.shell.compile(self._read(self.accepted_path))
            s = self.settings
            return {"revision": self.revision, "balance": s["balance"], "threshold": s["threshold"],
                    "without_credit": quote(subtotal, 0, s["threshold"], s["fee"]),
                    "with_credit": quote(subtotal, s["balance"], s["threshold"], s["fee"])}

    def _save_recording(self, run):
        """Keep the first genuine completed run (live model, production verifier) for the opening screen."""
        if not (self.recording_path and run["engine_live"] and self.verifier_label == "production"
                and run["corrected"]) or Path(self.recording_path).exists():
            return
        first = run["evidence"][run["first_failure_id"]]["result"]
        data = {"label": "Recorded run", "recorded_at": time.strftime("%Y-%m-%d %H:%M"), "engine": run["engine"],
                "request": run["request"], "settings": run["settings"], "check": run["check"]["comparison"],
                "promise_quote": run["check"]["promise_quote"], "counts": {k: first[k] for k in COUNT_KEYS},
                "scanned": first["scanned"], "receipts": run["corrected"]}
        Path(self.recording_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.recording_path).write_text(json.dumps(data, indent=2), encoding="utf-8", newline="\n")

    def trace(self, run):
        """Execution facts for one run. Anything the provider did not report stays None (shown as unavailable)."""
        clock, bucket = dict(run["clock"]), self.CLOCK.get(run["status"])
        if bucket:
            clock[bucket] += time.time() - run["clock_since"]
        m, pricing, cost = run["metrics"], getattr(self.llm, "pricing", None), None
        complete = m["model_calls"] > 0 and m["calls_with_usage"] == m["model_calls"]
        if pricing and complete:
            cost = round((m["tokens_in"] * pricing[0] + m["tokens_out"] * pricing[1]) / 1_000_000, 4)
        # Actual cost: integer ticks reported by the provider, summed first and converted once.
        priced = m["calls_with_cost"]
        cost_status = "unavailable" if not priced else ("reported" if priced == m["model_calls"] else "partial")
        accepted_hash = patch.source_hash(self._read(self.accepted_path))
        unchanged = (bool(run["candidate"]) and run["status"] not in ("accepted", "closed")
                     and run["candidate"]["hash"] == accepted_hash)
        latest = run["evidence"].get(run["latest_evidence_id"] or "") or {}
        result = latest.get("result")
        return {
            "model": run["engine"], "live": run["engine_live"], "model_calls": m["model_calls"],
            "tool_calls": m["tool_calls"], "model_seconds": round(m["model_seconds"], 1),
            "active_seconds": round(clock["active"], 1), "waiting_client_seconds": round(clock["wait_client"], 1),
            "waiting_team_seconds": round(clock["wait_team"], 1), "waiting_pm_seconds": round(clock["wait_pm"], 1),
            "tokens_in": m["tokens_in"] if complete else None, "tokens_out": m["tokens_out"] if complete else None,
            "cost_status": cost_status, "cost_ticks": m["cost_ticks"] if priced else None,
            "cost_usd": round(m["cost_ticks"] / TICKS_PER_USD, 6) if priced else None, "cost_calls": priced,
            "uncertain_requests": m["uncertain_requests"], "billing_reconciled": False,
            "model_input": copy.deepcopy(run["model_input"]), "declined": bool(run.get("declined")),
            "agent_declared_no_change": bool(run.get("declared_no_change")),
            "estimate_usd": cost, "no_change": unchanged or bool(run.get("no_change")),
            "files_changed": ["shop/pricing.py"] if run["candidate"] and not (unchanged or run.get("no_change")) else [],
            "rationale": run["candidate"]["rationale"] if run["candidate"] else None,
            "verification": None if not latest else ("error" if "error" in latest else (
                "passed" if result["passed"] else "failed")),
            "verified_hash": run["verification"]["hash"] if run["verification"] else None,
        }

    def public_state(self):
        with self.lock:
            run = None
            if self.run:
                run = {k: v for k, v in self.run.items() if k != "messages"}
                run = copy.deepcopy({**run, "check": {k: v for k, v in run["check"].items() if k != "_compiled"}
                                     if run["check"] else None})
                run["available_tools"] = self._available(self.run) if self.run["status"] in ACTIVE else []
                run["trace"] = self.trace(self.run)
            recording = None
            if self.recording_path and Path(self.recording_path).is_file():
                try:
                    recording = json.loads(Path(self.recording_path).read_text(encoding="utf-8"))
                except ValueError:
                    recording = None
            accepted = self._read(self.accepted_path)
            return {
                "revision": self.revision, "accepted_hash": patch.source_hash(accepted), "accepted_source": accepted,
                "settings": dict(self.settings), "request": self.request, "inputs_version": self.inputs_version,
                "verifier": self.verifier_label, "authority_enabled": self.authority_enabled,
                "model": getattr(self.llm, "label", None), "model_live": bool(getattr(self.llm, "live", False)),
                "promises": list(self.promises), "decision_question": DECISION_QUESTION, "preview": self._preview(),
                "run": run, "history": copy.deepcopy(self.history), "notices": list(self.notices),
                "recording": recording, "now": time.time(),
                "limits": {"tool_calls": MAX_TOOL_CALLS, "writes": MAX_WRITES,
                           "timeout": getattr(self.llm, "timeout", None)},
            }
