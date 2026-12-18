"""Fake agent: an offline stand-in for a coding-agent CLI. Never calls a model; always reports live = False.

On the first run it writes FAKE_AGENT_NOTE.md, yields a few updates and asks one question. On resume it records
the answer in the same file and finishes 'done'. Used for offline demos and tests.
"""
from __future__ import annotations

import os
import time
import uuid
from typing import Iterator

from bridge.drivers.base import DriverEvent

NOTE_FILE = "FAKE_AGENT_NOTE.md"


class FakeDriver:
    kind = "fake"
    name = "Fake agent"
    live = False

    def __init__(self, ask: bool = True, fail: bool = False, step_delay: float | None = None,
                 steps: int = 3, cost_usd: float | None = 0.0):
        self.ask = ask
        self.fail = fail
        if step_delay is None:
            step_delay = float(os.environ.get("ONE_CENT_FAKE_DELAY", "0.3"))
        self.step_delay = step_delay
        self.steps = steps
        self.cost_usd = cost_usd
        self._cancelled = False

    def available(self) -> tuple[bool, str]:
        return True, "Fake agent (offline, no model, no CLI)"

    def cancel(self) -> None:
        self._cancelled = True

    def _sleep(self) -> None:
        end = time.monotonic() + self.step_delay
        while time.monotonic() < end and not self._cancelled:
            time.sleep(min(0.05, max(0.0, end - time.monotonic())))

    def start(self, prompt: str, cwd: str, timeout: float) -> Iterator[DriverEvent]:
        self._cancelled = False
        session_id = "fake-" + uuid.uuid4().hex[:10]
        yield DriverEvent(kind="update", text="Fake agent: reading the task brief", tool="Read")
        self._sleep()
        if self.fail:
            yield DriverEvent(kind="error", text="Fake agent: simulated failure")
            return
        title = next((l for l in prompt.splitlines() if l.startswith("Task ")), "Task")
        path = os.path.join(cwd, NOTE_FILE)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"# Fake agent note\n\nWritten by the Fake agent (no model was called).\n\n{title}\n")
        yield DriverEvent(kind="update", text=f"Fake agent: wrote {NOTE_FILE}", tool="Write", file=NOTE_FILE)
        for i in range(max(0, self.steps - 2)):
            if self._cancelled:
                return
            self._sleep()
            yield DriverEvent(kind="update", text=f"Fake agent: working, step {i + 1}", tool="Think")
        self._sleep()
        if self.ask:
            final = {"status": "question", "summary": "Fake agent needs a decision before finishing.",
                     "question": "Fake agent question: should the note say 'approved' or 'needs review'?",
                     "options": ["approved", "needs review"]}
        else:
            final = {"status": "done", "summary": f"Fake agent wrote {NOTE_FILE}."}
        yield DriverEvent(kind="final", final=final, session_id=session_id, cost_usd=self.cost_usd)

    def resume(self, session_id: str, message: str, cwd: str, timeout: float) -> Iterator[DriverEvent]:
        self._cancelled = False
        yield DriverEvent(kind="update", text="Fake agent: applying the team's answer", tool="Edit", file=NOTE_FILE)
        self._sleep()
        path = os.path.join(cwd, NOTE_FILE)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"\nTeam answer: {message.strip().splitlines()[0] if message.strip() else ''}\n")
        final = {"status": "done", "summary": f"Fake agent recorded the team's answer in {NOTE_FILE}."}
        yield DriverEvent(kind="final", final=final, session_id=session_id, cost_usd=self.cost_usd)
