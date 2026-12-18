"""Driver interface for the agent bridge. Lead-owned; see docs/HUB_CONTRACT.md.

A driver runs one real coding-agent CLI headless in a working folder and yields normalized DriverEvents.
It never talks to the server; the runner does that.
"""
from dataclasses import dataclass, field
from typing import Iterator, Protocol

# The final answer every agent must give, enforced with the CLI's --json-schema option.
FINAL_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "question", "blocked"]},
        "summary": {"type": "string", "description": "What you did, or why you are blocked (2-4 sentences)."},
        "question": {"type": "string", "description": "Only when status is question: one concrete question."},
        "options": {"type": "array", "items": {"type": "string"}, "maxItems": 4,
                    "description": "Only when status is question: 2-4 short answers the team can click."},
        "for": {"type": "string", "description": "Only when status is question: person id to ask, or 'team'."},
    },
    "required": ["status", "summary"],
    "additionalProperties": False,
}

AGENT_PROTOCOL = (
    "You work for a team through a shared project board, not a terminal. Nobody can type into this session. "
    "Work only inside the current directory. Do not push, publish or touch other folders. "
    "If a decision belongs to the team or the client (a product or policy choice you must not guess), stop and "
    "finish with status 'question', one concrete question, 2-4 short options and 'for' set to the task's "
    "assignee id or 'team'. You will be resumed with the answer. When the work is complete, finish with status "
    "'done' and a short summary. If you cannot proceed, finish with status 'blocked'."
)


@dataclass
class DriverEvent:
    """kind: 'update' (progress line), 'final' (structured final answer), 'error'.

    update: text, tool (str|None), file (str|None)
    final:  final = parsed FINAL_SCHEMA dict, session_id, cost_usd (float|None)
    error:  text
    """
    kind: str
    text: str = ""
    tool: str | None = None
    file: str | None = None
    final: dict | None = None
    session_id: str | None = None
    cost_usd: float | None = None
    raw: dict = field(default_factory=dict)


class Driver(Protocol):
    kind: str   # "claude-code", "grok-build", "fake"
    name: str   # "Claude Code", "Grok Build", "Fake agent"
    live: bool  # True for a real CLI

    def available(self) -> tuple[bool, str]:
        """(ok, reason). Checks the CLI is installed and runnable; never spends model credit."""

    def start(self, prompt: str, cwd: str, timeout: float) -> Iterator[DriverEvent]:
        """Run a new session on prompt in cwd. Ends with exactly one 'final' or 'error' event."""

    def resume(self, session_id: str, message: str, cwd: str, timeout: float) -> Iterator[DriverEvent]:
        """Continue session_id with message (the team's answer). Same ending rule as start."""
