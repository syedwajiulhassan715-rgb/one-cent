"""Prompt building and BridgeEvent shaping (docs/HUB_CONTRACT.md, "Bridge API")."""
from __future__ import annotations

import json
import time
import uuid

from bridge.drivers.base import AGENT_PROTOCOL

TEXT_MAX = 200
MAX_OPTIONS = 4
TRANSCRIPT_MAX_ENTRIES = 200
TRANSCRIPT_MAX_BYTES = 20_000


def short(text: object, limit: int = TEXT_MAX) -> str:
    s = " ".join(str(text or "").split())
    if len(s) <= limit:
        return s
    return s[: limit - 1].rstrip() + "\u2026"


def build_prompt(brief: dict) -> str:
    """The first message for the agent: the task brief from the hub, then AGENT_PROTOCOL."""
    project = brief.get("project") or {}
    assignee = brief.get("assignee") or "team"
    lines = []
    if project.get("name"):
        lines.append(f"Project: {project['name']}" + (f" (client: {project['client']})" if project.get("client") else ""))
    if brief.get("client_request"):
        lines.append(f"Client request: {brief['client_request']}")
    lines.append(f"Task {brief.get('task_id', '')}: {brief.get('title', '').strip()}")
    if (brief.get("description") or "").strip():
        lines.append(f"Details: {brief['description'].strip()}")
    lines.append(f"Assignee: {assignee}. If you ask a question, set 'for' to '{assignee}' or 'team'.")
    lines.append("")
    lines.append(AGENT_PROTOCOL)
    return "\n".join(lines)


def build_resume(answer_text: str, by: str | None = None) -> str:
    who = f" ({by})" if by else ""
    return (f"The team answered your question{who}: {answer_text.strip()}\n"
            "Continue the task with this answer and finish with the same structured final answer.")


def new_question_id() -> str:
    return "q-" + uuid.uuid4().hex[:12]


# ---- per-task transcript ------------------------------------------------------------------------------------

class Transcript:
    """Every progress line the driver produced for one task, plus each question and its answer.

    Live agent_update posts stay throttled; this log is unthrottled and rides along in the done / failed
    event data ("transcript", "questions") so the board can show the whole session afterwards.
    Capped at TRANSCRIPT_MAX_ENTRIES lines and TRANSCRIPT_MAX_BYTES of JSON; the oldest lines go first and
    "transcript_dropped" says how many were left out.
    """

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.started = clock()
        self.lines: list[dict] = []
        self.questions: list[dict] = []
        self.total = 0

    def _t(self) -> float:
        return round(self.clock() - self.started, 1)

    def add(self, text: object, tool: str | None = None, file: str | None = None) -> None:
        self.total += 1
        self.lines.append({"t": self._t(), "text": short(text), "tool": tool, "file": file})
        if len(self.lines) > TRANSCRIPT_MAX_ENTRIES:
            del self.lines[: len(self.lines) - TRANSCRIPT_MAX_ENTRIES]

    def asked(self, qid: str, q: str, options: list[str], target: str | None) -> None:
        self.questions.append({"question_id": qid, "question": short(q, 1000), "options": list(options),
                               "for": target, "asked_t": self._t(), "answer": None, "by": None,
                               "answered_t": None})

    def answered(self, qid: str, text: str, by: str | None) -> None:
        for q in reversed(self.questions):
            if q["question_id"] == qid:
                q.update(answer=short(text, 1000), by=by, answered_t=self._t())
                return

    def data(self) -> dict:
        """The fields added to done / failed event data, within the entry and byte caps."""
        lines = list(self.lines)
        def size(items):
            return len(json.dumps(items, ensure_ascii=False).encode("utf-8"))
        while lines and size(lines) > TRANSCRIPT_MAX_BYTES:
            del lines[: max(1, len(lines) // 10)]
        return {"transcript": lines, "transcript_dropped": self.total - len(lines),
                "questions": [dict(q) for q in self.questions]}


# ---- BridgeEvents --------------------------------------------------------------------------------------------

def claimed(text: str = "Claimed the task") -> dict:
    return {"type": "claimed", "text": short(text), "data": {}}


def agent_update(text: str, tool: str | None = None, file: str | None = None) -> dict:
    return {"type": "agent_update", "text": short(text) or (tool or "working"),
            "data": {"tool": tool, "file": file}}


def question(final: dict, question_id: str, assignee: str | None) -> dict:
    q = str(final.get("question") or final.get("summary") or "The agent needs a decision.").strip()
    options = [short(o, 80) for o in (final.get("options") or []) if str(o).strip()][:MAX_OPTIONS]
    target = str(final.get("for") or "").strip() or assignee or "team"
    return {"type": "question", "text": short(q),
            "data": {"question_id": question_id, "question": q, "options": options, "for": target}}


def done(summary: str, diff: str, files: list[str], branch: str | None, commit: str | None,
         cost_usd: float | None, duration_s: float | None, transcript: Transcript | None = None) -> dict:
    data = {"summary": summary, "diff": diff, "files": list(files), "branch": branch, "commit": commit,
            "cost_usd": cost_usd, "duration_s": duration_s}
    if transcript is not None:
        data.update(transcript.data())
    return {"type": "done", "text": short(summary or "Done"), "data": data}


def failed(error: str, transcript: Transcript | None = None) -> dict:
    data = {"error": str(error or "")}
    if transcript is not None:
        data.update(transcript.data())
    return {"type": "failed", "text": short(error or "The agent failed"), "data": data}
