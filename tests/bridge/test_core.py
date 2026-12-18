"""Bridge core tests: runner + client + worktree + fake driver against an in-process fake hub.

No network beyond 127.0.0.1, no model, no real agent CLI.
Run: python -m unittest discover -s tests/bridge -p "test_core*.py" -v
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bridge import drivers, protocol, worktree  # noqa: E402
from bridge.client import BridgeAuthError, BridgeClient  # noqa: E402
from bridge.drivers.base import DriverEvent  # noqa: E402
from bridge.drivers.fake import NOTE_FILE, FakeDriver  # noqa: E402
from bridge.runner import Runner, main  # noqa: E402

TOKEN = "test-token"


class FakeHub:
    """Implements the four Bridge endpoints of docs/HUB_CONTRACT.md and records every call."""

    def __init__(self, token: str = TOKEN):
        self.token = token
        self.cond = threading.Condition()
        self.calls: list[tuple[str, str, dict]] = []
        self.registered: list[dict] = []
        self.heartbeats = 0
        self.tasks: list[dict] = []
        self.answers: list[dict] = []
        self.cancel: list[str] = []
        self.events: list[dict] = []           # flattened BridgeEvents with "task_id" and "_at"
        self.posts: list[float] = []           # time of each /events post
        self.on_event = None                   # callback(hub, event)
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _auth(self):
                if self.headers.get("X-Bridge-Token") != hub.token:
                    self._send(403, {"error": "bad bridge token"})
                    return False
                return True

            def do_GET(self):
                url = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                with hub.cond:
                    hub.calls.append(("GET", url.path, q))
                if not self._auth():
                    return
                if url.path != "/api/bridge/work":
                    return self._send(404, {"error": "not found"})
                deadline = time.monotonic() + float(q.get("wait", 0))
                with hub.cond:
                    while not (hub.tasks or hub.answers or hub.cancel) and time.monotonic() < deadline:
                        hub.cond.wait(timeout=max(0.01, deadline - time.monotonic()))
                    body = {"task": hub.tasks.pop(0) if hub.tasks else None,
                            "answers": hub.answers[:], "cancel": hub.cancel[:]}
                    hub.answers.clear()
                    hub.cancel.clear()
                self._send(200, body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                with hub.cond:
                    hub.calls.append(("POST", self.path, body))
                if not self._auth():
                    return
                if self.path == "/api/bridge/register":
                    with hub.cond:
                        hub.registered.append(body)
                    return self._send(200, {"ok": True, "agent": {"id": body["agent_id"]}})
                if self.path == "/api/bridge/heartbeat":
                    with hub.cond:
                        hub.heartbeats += 1
                    return self._send(200, {"ok": True})
                if self.path == "/api/bridge/events":
                    new = []
                    with hub.cond:
                        hub.posts.append(time.monotonic())
                        for ev in body.get("events", []):
                            ev = dict(ev, task_id=body.get("task_id"), _at=time.monotonic())
                            hub.events.append(ev)
                            new.append(ev)
                        hub.cond.notify_all()
                    for ev in new:
                        if hub.on_event:
                            hub.on_event(hub, ev)
                    return self._send(200, {"ok": True})
                self._send(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def push(self, **kw):
        with self.cond:
            for k, v in kw.items():
                getattr(self, k).extend(v if isinstance(v, list) else [v])
            self.cond.notify_all()

    def types(self, task_id=None):
        return [e["type"] for e in self.events if task_id is None or e["task_id"] == task_id]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def git(args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def make_repo(parent: str) -> str:
    repo = os.path.join(parent, "repo")
    os.makedirs(repo)
    git(["init", "-q"], repo)
    git(["config", "user.name", "Test"], repo)
    git(["config", "user.email", "test@example.invalid"], repo)
    git(["config", "commit.gpgsign", "false"], repo)
    with open(os.path.join(repo, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("# shop\n")
    git(["add", "-A"], repo)
    git(["commit", "-q", "-m", "init"], repo)
    return repo


def brief(task_id="H-2", assignee="jonas"):
    return {"task_id": task_id, "title": "Add receipt line for loyalty credit",
            "description": "Show the loyalty credit on the receipt.", "client_request": "Spend a single cent.",
            "assignee": assignee, "project": {"name": "Checkout loyalty credit", "client": "Clara Brandt"}}


def wait_for(pred, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


class BridgeTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.repo = make_repo(self.tmp.name)
        self.hub = FakeHub()
        self.clients = []
        self.logs: list[str] = []

    def tearDown(self):
        for c in self.clients:
            c.close()
        self.hub.close()
        self.tmp.cleanup()

    def runner(self, driver=None, token=TOKEN, **kw):
        client = BridgeClient(self.hub.url, token, retries=1, backoff=0.05)
        self.clients.append(client)
        opts = dict(agent_id="fake-jonas", owner="jonas", repo=self.repo, host="test-laptop", timeout=30,
                    poll_wait=0.3, heartbeat_interval=0.1, post_interval=0.05, log=self.logs.append)
        opts.update(kw)
        return Runner(client, driver or FakeDriver(step_delay=0.0), **opts)

    def run_once(self, runner, timeout=30):
        result = {}
        t = threading.Thread(target=lambda: result.setdefault("code", runner.run(once=True)), daemon=True)
        t.start()
        t.join(timeout)
        self.assertFalse(t.is_alive(), "runner did not finish; log:\n" + "\n".join(self.logs))
        return result.get("code")


class TestRegisterHeartbeat(BridgeTestCase):
    def test_register_and_heartbeat(self):
        r = self.runner()
        t = threading.Thread(target=r.run, daemon=True)
        t.start()
        try:
            self.assertTrue(wait_for(lambda: self.hub.heartbeats >= 2, 5), "no heartbeats")
            self.assertTrue(any(c[1] == "/api/bridge/work" for c in self.hub.calls), "never polled /work")
        finally:
            r.stop()
            t.join(5)
        reg = self.hub.registered[0]
        self.assertEqual(reg, {"agent_id": "fake-jonas", "owner": "jonas", "kind": "fake", "name": "Fake agent",
                               "host": "test-laptop", "live": False})
        self.assertFalse(t.is_alive())


class TestFullCycle(BridgeTestCase):
    def test_claim_update_question_answer_resume_done(self):
        head_before = git(["rev-parse", "HEAD"], self.repo)
        asked = {}

        def answer(hub, ev):
            if ev["type"] == "question":
                asked.update(ev["data"])
                hub.push(answers={"task_id": ev["task_id"], "question_id": ev["data"]["question_id"],
                                  "text": "approved", "by": "maya"})

        self.hub.on_event = answer
        self.hub.push(tasks=brief())
        r = self.runner(post_interval=0.5)   # the real throttle
        code = self.run_once(r)
        self.assertEqual(code, 0)
        self.assertEqual(r.completed, [("H-2", "done")])

        types = self.hub.types("H-2")
        self.assertEqual(types[0], "claimed")
        self.assertIn("agent_update", types)
        qi, di = types.index("question"), types.index("done")
        self.assertLess(qi, di)
        self.assertEqual(types[-1], "done")
        self.assertEqual(types.count("question"), 1)
        self.assertIn("agent_update", types[1:qi])
        self.assertIn("agent_update", types[qi:di])         # progress after resume

        self.assertTrue(asked["question_id"].startswith("q-"))
        self.assertEqual(asked["options"], ["approved", "needs review"])
        self.assertEqual(asked["for"], "jonas")              # defaults to the assignee
        self.assertIn("Fake agent", asked["question"])

        done = self.hub.events[-1]["data"]
        self.assertIn(NOTE_FILE, done["diff"])
        self.assertIn("Team answer", done["diff"])
        self.assertIn("approved", done["diff"])               # the answer reached the resumed agent
        self.assertEqual(done["files"], [NOTE_FILE])
        self.assertEqual(done["branch"], "agent/H-2")
        self.assertTrue(done["commit"])
        self.assertEqual(done["cost_usd"], 0.0)
        self.assertIsInstance(done["duration_s"], float)
        self.assertIn("Fake agent", done["summary"])
        for key in ("summary", "diff", "files", "branch", "commit", "cost_usd", "duration_s"):
            self.assertIn(key, done)

        # every event text is short
        self.assertTrue(all(len(e["text"]) <= 200 for e in self.hub.events))
        # at most two posts per second
        gaps = [b - a for a, b in zip(self.hub.posts, self.hub.posts[1:])]
        self.assertTrue(all(g >= 0.45 for g in gaps), gaps)

        # the main repo is untouched
        self.assertEqual(git(["rev-parse", "HEAD"], self.repo), head_before)
        self.assertEqual(git(["status", "--porcelain"], self.repo), "")
        self.assertFalse(os.path.exists(os.path.join(self.repo, NOTE_FILE)))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".bridge-work", "H-2")))
        # the agent's commit stays on its branch
        self.assertEqual(git(["rev-parse", "agent/H-2"], self.repo), done["commit"])
        self.assertIn("H-2", git(["log", "-1", "--format=%s", "agent/H-2"], self.repo))
        common = git(["rev-parse", "--git-common-dir"], self.repo)
        with open(os.path.join(self.repo, common, "info", "exclude"), encoding="utf-8") as fh:
            self.assertIn(".bridge-work/", fh.read())
        with open(os.path.join(self.repo, ".gitignore") if os.path.exists(os.path.join(self.repo, ".gitignore"))
                  else os.devnull, encoding="utf-8") as fh:
            self.assertNotIn(".bridge-work", fh.read())

    def test_cli_once_with_env_token(self):
        def answer(hub, ev):
            if ev["type"] == "question":
                hub.push(answers={"task_id": ev["task_id"], "question_id": ev["data"]["question_id"],
                                  "text": "needs review", "by": "lena"})

        self.hub.on_event = answer
        self.hub.push(tasks=brief("H-5"))
        env = {"ONE_CENT_BRIDGE_TOKEN": TOKEN, "ONE_CENT_FAKE_DELAY": "0"}
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = main(["--server", self.hub.url, "--as", "jonas", "--agent", "fake", "--repo", self.repo,
                             "--once", "--poll-wait", "1", "--host", "laptop-j"])
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(self.hub.registered[0]["agent_id"], "fake-jonas")
        self.assertEqual(self.hub.registered[0]["host"], "laptop-j")
        self.assertEqual(self.hub.types("H-5")[-1], "done")
        self.assertIn("needs review", self.hub.events[-1]["data"]["diff"])
        self.assertIn("registered fake-jonas", out.getvalue())

    def test_question_rounds_are_capped(self):
        class AlwaysAsks(FakeDriver):
            def resume(self, session_id, message, cwd, timeout):
                yield DriverEvent(kind="final", session_id=session_id,
                                  final={"status": "question", "summary": "again", "question": "Again?",
                                         "options": ["yes", "no"], "for": "team"})

        def answer(hub, ev):
            if ev["type"] == "question":
                hub.push(answers={"task_id": ev["task_id"], "question_id": ev["data"]["question_id"],
                                  "text": "yes", "by": "lena"})

        self.hub.on_event = answer
        self.hub.push(tasks=brief())
        r = self.runner(AlwaysAsks(step_delay=0.0), max_questions=2)
        self.run_once(r)
        types = self.hub.types("H-2")
        self.assertEqual(types.count("question"), 2)
        self.assertEqual(types[-1], "failed")
        self.assertIn("more than 2 questions", self.hub.events[-1]["data"]["error"])


class TestFailures(BridgeTestCase):
    def test_failed_driver_sends_failed(self):
        self.hub.push(tasks=brief())
        r = self.runner(FakeDriver(step_delay=0.0, fail=True))
        self.run_once(r)
        types = self.hub.types("H-2")
        self.assertEqual(types[0], "claimed")
        self.assertEqual(types[-1], "failed")
        self.assertNotIn("done", types)
        self.assertIn("simulated failure", self.hub.events[-1]["data"]["error"])
        self.assertEqual(git(["status", "--porcelain"], self.repo), "")

    def test_blocked_final_sends_failed(self):
        class Blocked(FakeDriver):
            def start(self, prompt, cwd, timeout):
                yield DriverEvent(kind="final", session_id="s", final={"status": "blocked", "summary": "No access."})

        self.hub.push(tasks=brief())
        self.run_once(self.runner(Blocked()))
        self.assertEqual(self.hub.types("H-2")[-1], "failed")
        self.assertIn("No access.", self.hub.events[-1]["data"]["error"])

    def test_driver_without_final_sends_failed(self):
        class Silent(FakeDriver):
            def start(self, prompt, cwd, timeout):
                yield DriverEvent(kind="update", text="hi")

        self.hub.push(tasks=brief())
        self.run_once(self.runner(Silent()))
        self.assertEqual(self.hub.types("H-2")[-1], "failed")

    def test_wrong_token_is_a_clear_error(self):
        client = BridgeClient(self.hub.url, "wrong", retries=0)
        self.clients.append(client)
        with self.assertRaises(BridgeAuthError) as ctx:
            client.register("fake-jonas", "jonas", "fake", "Fake agent", "h", False)
        self.assertIn("rejected the bridge token", str(ctx.exception))

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--server", self.hub.url, "--token", "wrong", "--as", "jonas", "--agent", "fake",
                         "--repo", self.repo, "--once"])
        self.assertEqual(code, 3)
        self.assertIn("rejected the bridge token", err.getvalue())
        self.assertEqual(self.hub.registered, [])

    def test_not_a_git_repo_is_refused(self):
        plain = os.path.join(self.tmp.name, "plain")
        os.makedirs(plain)
        with self.assertRaises(worktree.WorktreeError) as ctx:
            worktree.repo_root(plain)
        self.assertIn("not a git repository", str(ctx.exception))
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = main(["--server", self.hub.url, "--token", TOKEN, "--as", "jonas", "--agent", "fake",
                         "--repo", plain])
        self.assertEqual(code, 2)
        self.assertEqual(self.hub.registered, [])


class TestCancel(BridgeTestCase):
    def test_cancel_stops_running_task(self):
        def cancel_on_update(hub, ev):
            if ev["type"] == "agent_update":
                hub.push(cancel=ev["task_id"])

        self.hub.on_event = cancel_on_update
        self.hub.push(tasks=brief())
        driver = FakeDriver(step_delay=0.4, steps=40)
        r = self.runner(driver)
        started = time.monotonic()
        self.run_once(r)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(r.completed, [("H-2", "cancelled")])
        types = self.hub.types("H-2")
        self.assertNotIn("done", types)
        self.assertNotIn("question", types)
        self.assertEqual(git(["status", "--porcelain"], self.repo), "")
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".bridge-work", "H-2")))

    def test_cancel_while_waiting_for_answer(self):
        def cancel_on_question(hub, ev):
            if ev["type"] == "question":
                hub.push(cancel=ev["task_id"])

        self.hub.on_event = cancel_on_question
        self.hub.push(tasks=brief())
        r = self.runner()
        self.run_once(r)
        self.assertEqual(r.completed, [("H-2", "cancelled")])
        self.assertNotIn("done", self.hub.types("H-2"))


class TestWorktreeAndProtocol(BridgeTestCase):
    def test_diff_is_capped(self):
        wt = worktree.create(self.repo, "H-9")
        try:
            with open(os.path.join(wt.path, "big.txt"), "w", encoding="utf-8") as fh:
                for i in range(8000):
                    fh.write(f"line {i} " + "x" * 40 + "\n")
            res = worktree.finish(wt, "H-9: big")
            self.assertTrue(res.truncated)
            self.assertLessEqual(len(res.diff.encode("utf-8")), worktree.DIFF_CAP)
            self.assertTrue(res.diff.endswith(worktree.TRUNCATION_NOTE))
            self.assertEqual(res.files, ["big.txt"])
            self.assertTrue(res.commit)
        finally:
            worktree.cleanup(wt, delete_branch=True)
        self.assertEqual(git(["status", "--porcelain"], self.repo), "")
        small, cut = worktree.cap_diff("abc\n", 100)
        self.assertEqual((small, cut), ("abc\n", False))

    def test_no_changes_gives_empty_result(self):
        wt = worktree.create(self.repo, "H-8")
        try:
            res = worktree.finish(wt, "nothing")
            self.assertIsNone(res.commit)
            self.assertEqual((res.diff, res.files), ("", []))
        finally:
            worktree.cleanup(wt, delete_branch=True)

    def test_prompt_contains_brief_and_protocol(self):
        from bridge.drivers.base import AGENT_PROTOCOL
        p = protocol.build_prompt(brief())
        for part in ("Checkout loyalty credit", "Clara Brandt", "Spend a single cent.", "H-2",
                     "Add receipt line", "jonas", AGENT_PROTOCOL):
            self.assertIn(part, p)
        self.assertLessEqual(len(protocol.agent_update("x" * 500)["text"]), 200)
        q = protocol.question({"status": "question", "summary": "s", "question": "Q?",
                               "options": ["a", "b", "c", "d", "e"]}, "q-1", "lena")
        self.assertEqual(q["data"], {"question_id": "q-1", "question": "Q?", "options": ["a", "b", "c", "d"],
                                     "for": "lena"})

    def test_driver_registry(self):
        self.assertIsInstance(drivers.get_driver("fake"), FakeDriver)
        self.assertEqual(drivers.get_driver("fake").name, "Fake agent")
        self.assertFalse(drivers.get_driver("fake").live)
        with self.assertRaises(drivers.DriverNotFound):
            drivers.get_driver("nope")
        saved = dict(drivers.DRIVERS)
        try:
            drivers.DRIVERS["claude-code"] = ("bridge.drivers.no_such_module", "X", "claude")
            with self.assertRaises(drivers.DriverNotFound) as ctx:
                drivers.get_driver("claude-code")
            self.assertIn("not present", str(ctx.exception))
        finally:
            drivers.DRIVERS.clear()
            drivers.DRIVERS.update(saved)


if __name__ == "__main__":
    unittest.main()
