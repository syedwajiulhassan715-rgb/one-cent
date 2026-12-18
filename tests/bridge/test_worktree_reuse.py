"""Cancel a task, then start the same task id again right away: each run must have its own worktree.

Rehearsal defect: the cancelled run's cleanup removed `.bridge-work/H-2` while the new run of H-2 used the same
path, and the new run crashed with FileNotFoundError. Uses the FakeDriver and the in-process fake hub from
test_core.py.
Run: python -m unittest discover -s tests/bridge -p "test_worktree*.py" -v
"""
from __future__ import annotations

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_core import BridgeTestCase, brief, git, wait_for  # noqa: E402

from bridge import worktree  # noqa: E402
from bridge.drivers.base import DriverEvent  # noqa: E402
from bridge.drivers.fake import NOTE_FILE, FakeDriver  # noqa: E402

LATE_FILE = "LATE_FROM_CANCELLED_RUN.txt"


class LingeringDriver(FakeDriver):
    """First run ignores cancel for a while, then deletes the note and writes a late file in its folder.

    Later runs write the note, pause, then read it back: if a cancelled run shares (and wrecks) the same folder,
    the read raises FileNotFoundError, as in the rehearsal.
    """

    def __init__(self, linger: float = 1.2):
        super().__init__(ask=False, step_delay=0.0)
        self.linger = linger
        self.runs = 0
        self.first_cwd: str | None = None
        self.first_finished = threading.Event()

    def start(self, prompt, cwd, timeout):
        self.runs += 1
        if self.runs == 1:
            self.first_cwd = cwd
            try:
                yield DriverEvent(kind="update", text="slow agent: starting", tool="Read")
                time.sleep(self.linger)   # ignores cancel, like a CLI that is slow to exit
                try:
                    os.remove(os.path.join(cwd, NOTE_FILE))
                except OSError:
                    pass
                with open(os.path.join(cwd, LATE_FILE), "w", encoding="utf-8") as fh:
                    fh.write("written after cancel\n")
                yield DriverEvent(kind="update", text="slow agent: still here", tool="Write")
            finally:
                self.first_finished.set()
            return
        path = os.path.join(cwd, NOTE_FILE)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# note from the second run\n")
        yield DriverEvent(kind="update", text="wrote the note", tool="Write", file=NOTE_FILE)
        time.sleep(self.linger + 0.5)    # long enough for the first run's late writes to land
        with open(path, "r", encoding="utf-8") as fh:
            fh.read()
        yield DriverEvent(kind="final", session_id="s2", cost_usd=0.0,
                          final={"status": "done", "summary": "second run done"})


class TestWorktreePerRun(BridgeTestCase):
    def test_same_task_twice_gets_separate_folders(self):
        a = worktree.create(self.repo, "H-2")
        b = worktree.create(self.repo, "H-2")
        try:
            self.assertNotEqual(a.path, b.path)
            self.assertNotEqual(a.branch, b.branch)
            self.assertEqual(a.branch, "agent/H-2")
            self.assertTrue(b.branch.startswith("agent/H-2-"))
            self.assertEqual(os.path.basename(b.path), b.branch[len("agent/"):])
            with open(os.path.join(b.path, "keep.txt"), "w", encoding="utf-8") as fh:
                fh.write("b\n")
            worktree.cleanup(a)
            self.assertFalse(os.path.exists(a.path))
            self.assertTrue(os.path.exists(os.path.join(b.path, "keep.txt")))   # b untouched
            res = worktree.finish(b, "H-2: b")
            self.assertEqual(res.files, ["keep.txt"])
            self.assertEqual(git(["rev-parse", b.branch], self.repo), res.commit)
        finally:
            worktree.cleanup(b, delete_branch=True)
            worktree.cleanup(a, delete_branch=True)
        self.assertEqual(git(["status", "--porcelain"], self.repo), "")


class TestCancelThenRestart(BridgeTestCase):
    def _run_until(self, r, n, timeout=30):
        t = threading.Thread(target=r.run, daemon=True)
        t.start()
        try:
            ok = wait_for(lambda: len(r.completed) >= n, timeout)
        finally:
            r.stop()
            t.join(5)
        self.assertTrue(ok, "runner did not finish both runs; log:\n" + "\n".join(self.logs))

    def _cancel_then_restart(self, hub, ev):
        if ev["type"] == "agent_update" and ev["text"].startswith("slow agent") and not hub.cancel_sent:
            hub.cancel_sent = True
            hub.push(cancel=ev["task_id"])
            # the board re-seeds the same task id as soon as the cancel lands
            threading.Timer(0.3, lambda: hub.push(tasks=brief())).start()

    def test_restart_while_cancelled_agent_lingers(self):
        """The cancelled agent outlives the cancel wait: its folder is kept, the new run works elsewhere."""
        self.hub.cancel_sent = False
        self.hub.on_event = self._cancel_then_restart
        self.hub.push(tasks=brief())
        driver = LingeringDriver(linger=1.2)
        r = self.runner(driver)
        r.cancel_wait = 0.2
        self._run_until(r, 2)

        self.assertEqual(r.completed, [("H-2", "cancelled"), ("H-2", "done")], "\n".join(self.logs))
        self.assertFalse(any("FileNotFoundError" in l for l in self.logs), "\n".join(self.logs))
        done = [e for e in self.hub.events if e["type"] == "done"][-1]["data"]
        self.assertEqual(done["files"], [NOTE_FILE])
        self.assertNotIn(LATE_FILE, done["diff"])
        self.assertTrue(done["branch"].startswith("agent/H-2-"), done["branch"])   # its own branch
        self.assertEqual(git(["rev-parse", done["branch"]], self.repo), done["commit"])
        self.assertTrue(driver.first_finished.wait(5))
        # the cancelled run's late file landed in its own folder, not the new run's
        self.assertTrue(os.path.exists(os.path.join(driver.first_cwd, LATE_FILE)))
        self.assertEqual(git(["status", "--porcelain"], self.repo), "")

    def test_cancel_waits_for_driver_then_cleans_up(self):
        """Cancel waits (bounded) for the agent to stop, so cleanup and the restart never overlap."""
        self.hub.cancel_sent = False
        self.hub.on_event = self._cancel_then_restart
        self.hub.push(tasks=brief())
        driver = LingeringDriver(linger=0.6)
        r = self.runner(driver)
        self._run_until(r, 2)

        self.assertEqual(r.completed, [("H-2", "cancelled"), ("H-2", "done")], "\n".join(self.logs))
        self.assertTrue(driver.first_finished.is_set())           # the cancel waited for the agent
        self.assertFalse(os.path.exists(driver.first_cwd))        # and then removed only its own folder
        done = [e for e in self.hub.events if e["type"] == "done"][-1]["data"]
        self.assertEqual(done["files"], [NOTE_FILE])
        self.assertNotIn(LATE_FILE, done["diff"])
        self.assertEqual(git(["rev-parse", done["branch"]], self.repo), done["commit"])
        work = os.path.join(self.repo, worktree.WORK_DIR)
        self.assertEqual(os.listdir(work) if os.path.isdir(work) else [], [])
        self.assertEqual(git(["status", "--porcelain"], self.repo), "")


if __name__ == "__main__":
    unittest.main()
