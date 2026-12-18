"""Bridge robustness: re-register after a server restart, wait for a server that is down, cancel kills the CLI."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bridge.client import BridgeClient  # noqa: E402
from bridge.drivers.claude_code import ClaudeCodeDriver  # noqa: E402
from bridge.drivers.fake import FakeDriver  # noqa: E402
from bridge.drivers.grok_build import GrokBuildDriver  # noqa: E402
from bridge.runner import Runner  # noqa: E402

TOKEN = "t"


class MiniHub:
    """register / heartbeat / work. `forget()` drops the agent like a restarted server; register can fail N times."""

    def __init__(self, register_failures: int = 0):
        self.lock = threading.Lock()
        self.known: set[str] = set()
        self.registered = 0
        self.register_failures = register_failures
        self.work_ok = 0
        hub = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                q = dict(p.split("=", 1) for p in urlparse(self.path).query.split("&") if "=" in p)
                with hub.lock:
                    known = q.get("agent_id") in hub.known
                    if known:
                        hub.work_ok += 1
                if not known:
                    return self._send(404, {"error": "Unknown agent. Register the bridge first."})
                time.sleep(0.05)
                self._send(200, {"task": None, "answers": [], "cancel": []})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                path = urlparse(self.path).path
                with hub.lock:
                    if path == "/api/bridge/register":
                        if hub.register_failures > 0:
                            hub.register_failures -= 1
                            return self._send(503, {"error": "starting"})
                        hub.known.add(body["agent_id"])
                        hub.registered += 1
                        return self._send(200, {"ok": True})
                    known = body.get("agent_id") in hub.known
                if not known:
                    return self._send(404, {"error": "Unknown agent. Register the bridge first."})
                self._send(200, {"ok": True})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def forget(self):
        with self.lock:
            self.known.clear()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def wait_for(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


class TestRobust(unittest.TestCase):
    def _runner(self, hub):
        client = BridgeClient(hub.url, TOKEN, retries=0, backoff=0.05)
        self.addCleanup(client.close)
        self.logs: list[str] = []
        r = Runner(client, FakeDriver(step_delay=0.0), agent_id="fake-jonas", owner="jonas",
                   repo=tempfile.gettempdir(), host="laptop", poll_wait=0, heartbeat_interval=0.1,
                   log=self.logs.append)
        r.register_max_delay = 0.1
        return r

    def _start(self, r):
        t = threading.Thread(target=r.run, daemon=True)
        t.start()
        self.addCleanup(lambda: (r.stop(), t.join(5)))
        return t

    def test_reregisters_after_server_forgets_agent(self):
        hub = MiniHub()
        self.addCleanup(hub.close)
        r = self._runner(hub)
        self._start(r)
        self.assertTrue(wait_for(lambda: hub.registered == 1 and hub.work_ok > 0))
        hub.forget()
        self.assertTrue(wait_for(lambda: hub.registered >= 2), "\n".join(self.logs))
        seen = hub.work_ok
        self.assertTrue(wait_for(lambda: hub.work_ok > seen + 2), "polling did not continue")
        self.assertIn("server forgot this agent; registered again", self.logs)
        self.assertIsNone(r.fatal)

    def test_waits_for_server_at_start(self):
        hub = MiniHub(register_failures=3)
        self.addCleanup(hub.close)
        r = self._runner(hub)
        self._start(r)
        self.assertTrue(wait_for(lambda: hub.registered == 1 and hub.work_ok > 0), "\n".join(self.logs))
        waits = [l for l in self.logs if l.startswith("cannot register yet")]
        self.assertEqual(len(waits), 1, "reason should print once while it does not change")

    def test_summary_line(self):
        hub = MiniHub()
        self.addCleanup(hub.close)
        r = self._runner(hub)
        line = r.summary()
        for part in ("fake-jonas", "jonas", "fake", "not live", hub.url):
            self.assertIn(part, line)


SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


class TestCancel(unittest.TestCase):
    def _check(self, driver):
        out = {}

        def consume():
            out["events"] = list(driver.start("hi", tempfile.gettempdir(), 120))

        t = threading.Thread(target=consume, daemon=True)
        t.start()
        self.assertTrue(wait_for(lambda: bool(driver._procs), 10), "process never started")
        started = time.monotonic()
        driver.cancel()
        t.join(20)
        self.assertFalse(t.is_alive(), "cancel did not stop the CLI")
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(driver._procs, set())

    def test_claude_cancel(self):
        self._check(ClaudeCodeDriver(cmd=SLEEPER))

    def test_grok_cancel(self):
        self._check(GrokBuildDriver(cmd=SLEEPER))


if __name__ == "__main__":
    unittest.main()
