"""Claude Code driver tests. No model calls: recorded real CLI streams and a stub executable."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bridge.drivers.base import AGENT_PROTOCOL, FINAL_SCHEMA  # noqa: E402
from bridge.drivers import claude_code as cc  # noqa: E402

FIX = os.path.join(ROOT, "tests", "bridge", "fixtures")
STUB = os.path.join(FIX, "claude_stub.py")


def fixture(name):
    return os.path.join(FIX, f"claude_{name}.jsonl")


def lines(name):
    with open(fixture(name), encoding="utf-8") as f:
        return f.read().splitlines()


def parse(name, **kw):
    return cc.parse_stream(lines(name), cwd="<cwd>", **kw)


def terminal(events):
    ends = [e for e in events if e.kind in ("final", "error")]
    return ends


def jl(*objs):
    return [json.dumps(o) for o in objs]


def result(**kw):
    base = {"type": "result", "subtype": "success", "is_error": False, "session_id": "s-1",
            "total_cost_usd": 0.5, "result": ""}
    base.update(kw)
    return base


def assistant(*blocks, parent=None):
    return {"type": "assistant", "parent_tool_use_id": parent, "session_id": "s-1",
            "message": {"role": "assistant", "content": list(blocks)}}


def pid_alive(pid):
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class RecordedStreams(unittest.TestCase):
    """Real Claude Code 2.1.352 output (model haiku), sanitized."""

    def test_every_fixture_ends_with_exactly_one_terminal_event(self):
        for name in ("done", "question", "resume", "tests", "badresume"):
            events = parse(name)
            self.assertEqual(len(terminal(events)), 1, name)
            self.assertIn(events[-1].kind, ("final", "error"), name)

    def test_done_run(self):
        events = parse("done")
        updates = [e for e in events if e.kind == "update"]
        self.assertEqual([(e.text, e.tool, e.file) for e in updates], [("Writing hello.txt", "Write", "hello.txt")])
        final = events[-1]
        self.assertEqual(final.kind, "final")
        self.assertEqual(final.final["status"], "done")
        self.assertTrue(final.final["summary"])
        self.assertEqual(final.text, final.final["summary"])
        self.assertEqual(final.session_id, "46a12e94-5072-47ea-9f74-39c2c308b848")
        self.assertAlmostEqual(final.cost_usd, 0.01415921, places=6)

    def test_question_run_and_resume_share_the_session(self):
        q = parse("question")[-1]
        self.assertEqual(q.kind, "final")
        self.assertEqual(q.final["status"], "question")
        self.assertIn("hi", q.final["question"])
        self.assertEqual(q.final["options"], ["hi", "hello"])
        self.assertEqual(q.final["for"], "team")
        r = parse("resume")
        self.assertEqual(r[-1].kind, "final")
        self.assertEqual(r[-1].final["status"], "done")
        self.assertEqual(r[-1].session_id, q.session_id)
        self.assertIn(("Writing hello.txt", "hello.txt"), [(e.text, e.file) for e in r if e.kind == "update"])

    def test_test_run_shows_commands_edits_and_text(self):
        events = parse("tests")
        texts = [e.text for e in events if e.kind == "update"]
        self.assertIn("Editing calc.py", texts)
        self.assertIn("Running: python -m unittest 2>&1 | tail -5", texts)
        self.assertTrue(any(t.startswith("Running: cat calc.py") for t in texts), texts)
        self.assertTrue(any(e.tool is None and "subtracting" in e.text for e in events if e.kind == "update"))
        self.assertFalse(any("Users" in t or ":/" in t for t in texts), texts)
        edit = next(e for e in events if e.text == "Editing calc.py")
        self.assertEqual((edit.tool, edit.file), ("Edit", "calc.py"))
        self.assertEqual(events[-1].final["status"], "done")

    def test_structured_output_tool_is_not_an_update(self):
        for name in ("done", "question", "resume", "tests"):
            self.assertFalse([e for e in parse(name) if e.tool == "StructuredOutput"], name)

    def test_failed_resume_is_one_error(self):
        events = parse("badresume", returncode=1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, "error")
        self.assertIn("No conversation found", events[0].text)


class ParserCases(unittest.TestCase):
    def test_result_text_is_used_when_structured_output_is_missing(self):
        ans = {"status": "blocked", "summary": "No tests exist."}
        for text in (json.dumps(ans), "Here:\n```json\n" + json.dumps(ans) + "\n```"):
            ev = cc.parse_stream(jl(result(result=text)))[-1]
            self.assertEqual(ev.kind, "final", text)
            self.assertEqual(ev.final, ans)

    def test_last_structured_output_tool_call_is_the_fallback(self):
        ans = {"status": "done", "summary": "ok"}
        stream = jl(assistant({"type": "tool_use", "name": "StructuredOutput", "input": ans}),
                    result(result="I finished."))
        ev = cc.parse_stream(stream)
        self.assertEqual([e.kind for e in ev], ["final"])
        self.assertEqual(ev[0].final, ans)

    def test_invalid_final_is_an_error(self):
        for bad in ({"status": "maybe", "summary": "x"}, {"status": "done"}, "not json at all"):
            stream = jl(result(structured_output=bad if isinstance(bad, dict) else None,
                               result=bad if isinstance(bad, str) else json.dumps(bad)))
            ev = cc.parse_stream(stream)
            self.assertEqual([e.kind for e in ev], ["error"], bad)
            self.assertEqual(ev[0].cost_usd, 0.5)

    def test_question_is_normalized(self):
        raw = {"status": "question", "summary": "Need a call.", "options": ["a", "b", "c", "d", "e", ""]}
        ev = cc.parse_stream(jl(result(structured_output=raw)))[-1]
        self.assertEqual(ev.final, {"status": "question", "summary": "Need a call.", "question": "Need a call.",
                                    "options": ["a", "b", "c", "d"], "for": "team"})

    def test_error_result_and_nonzero_exit(self):
        ev = cc.parse_stream(jl(result(subtype="error_max_turns", is_error=True, result="")))[-1]
        self.assertEqual(ev.kind, "error")
        self.assertIn("error_max_turns", ev.text)
        ok = result(structured_output={"status": "done", "summary": "x"})
        ev = cc.parse_stream(jl(ok), returncode=2, stderr="boom")[-1]
        self.assertEqual(ev.kind, "error")
        self.assertIn("code 2", ev.text)

    def test_no_result_line(self):
        ev = cc.parse_stream(["garbage", "", "{not json"], returncode=1, stderr="line1\nInvalid API key\n")
        self.assertEqual([e.kind for e in ev], ["error"])
        self.assertIn("Invalid API key", ev[0].text)

    def test_timeout(self):
        ok = result(structured_output={"status": "done", "summary": "x"})
        ev = cc.parse_stream(jl(ok), timed_out=True)[-1]
        self.assertEqual(ev.kind, "error")
        self.assertIn("timed out", ev.text)

    def test_hidden_blocks(self):
        stream = jl(
            {"type": "system", "subtype": "init", "session_id": "s-9", "cwd": "C:\\w"},
            assistant({"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "\n\n## Plan: fix it\nmore"}),
            assistant({"type": "tool_use", "name": "Read", "input": {"file_path": "C:\\w\\x.py"}}, parent="toolu_1"),
            assistant({"type": "tool_use", "name": "Read", "input": {"file_path": "c:/W/app/x.py"}}),
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "..."}]}},
            result(session_id=None, structured_output={"status": "done", "summary": "ok"}),
        )
        ev = cc.parse_stream(stream)
        self.assertEqual([(e.kind, e.text, e.file) for e in ev[:-1]],
                         [("update", "Plan: fix it", None), ("update", "Reading app/x.py", "app/x.py")])
        self.assertEqual(ev[-1].session_id, "s-9")

    def test_describe_tool(self):
        d = cc.describe_tool
        self.assertEqual(d("MultiEdit", {"file_path": "/r/shop/receipt.py"}, "/r"), ("Editing shop/receipt.py", "shop/receipt.py"))
        self.assertEqual(d("Bash", {"command": 'cd "/r" && python -m unittest -q\necho hi'}, "/r"),
                         ("Running: python -m unittest -q", None))
        self.assertEqual(d("Grep", {"pattern": "loyalty"})[0], "Searching: loyalty")
        self.assertEqual(d("Task", {"description": "review"})[0], "Delegating: review")
        self.assertEqual(d("SomethingNew", {}), ("Using SomethingNew", None))
        self.assertIsNone(d("StructuredOutput", {"status": "done"}))
        self.assertLessEqual(len(d("Bash", {"command": "x" * 500})[0]), cc.MAX_LINE)


class EnvSandbox(unittest.TestCase):
    KEYS = ("BRIDGE_CLAUDE_CMD", "BRIDGE_CLAUDE_MODEL", "BRIDGE_CLAUDE_MAX_BUDGET_USD", "BRIDGE_CLAUDE_ALLOWED_TOOLS",
            "STUB_FIXTURE", "STUB_ARGS_OUT", "STUB_STDERR", "STUB_EXIT", "STUB_SLEEP", "STUB_CHILD_PID_OUT")

    def setUp(self):
        self.saved = {k: os.environ.pop(k) for k in self.KEYS if k in os.environ}
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = self.tmp.name
        self.args_out = os.path.join(self.cwd, "args.json")

    def tearDown(self):
        for k in self.KEYS:
            os.environ.pop(k, None)
        os.environ.update(self.saved)
        self.tmp.cleanup()

    def driver(self, **kw):
        return cc.ClaudeCodeDriver(cmd=[sys.executable, STUB], **kw)

    def received(self):
        with open(self.args_out, encoding="utf-8") as f:
            return json.load(f)


class CommandLine(EnvSandbox):
    def test_start_arguments(self):
        args = cc.ClaudeCodeDriver(cmd=["claude"]).build_args("Do the task")
        self.assertEqual(args[:3], ["claude", "-p", "Do the task"])
        for flag, value in (("--output-format", "stream-json"), ("--permission-mode", "acceptEdits"),
                            ("--append-system-prompt", AGENT_PROTOCOL)):
            self.assertEqual(args[args.index(flag) + 1], value)
        self.assertIn("--verbose", args)
        self.assertEqual(json.loads(args[args.index("--json-schema") + 1]), FINAL_SCHEMA)
        self.assertNotIn("--resume", args)
        self.assertNotIn("--model", args)
        self.assertNotIn("bypassPermissions", args)
        self.assertNotIn("--dangerously-skip-permissions", args)
        i = args.index("--allowedTools")
        self.assertEqual(args[i + 1:], cc.DEFAULT_ALLOWED_TOOLS)  # variadic option stays last

    def test_resume_model_budget_and_env(self):
        os.environ["BRIDGE_CLAUDE_MODEL"] = "haiku"
        os.environ["BRIDGE_CLAUDE_MAX_BUDGET_USD"] = "0.5"
        os.environ["BRIDGE_CLAUDE_ALLOWED_TOOLS"] = "Bash(npm test*), Bash(python *)"
        os.environ["BRIDGE_CLAUDE_CMD"] = STUB
        d = cc.ClaudeCodeDriver()
        self.assertEqual(d.cmd, [STUB])
        args = d.build_args("-answer: hello", resume="sess-1")
        self.assertEqual(args[2], " -answer: hello")
        self.assertEqual(args[args.index("--resume") + 1], "sess-1")
        self.assertEqual(args[args.index("--model") + 1], "haiku")
        self.assertEqual(args[args.index("--max-budget-usd") + 1], "0.5")
        self.assertEqual(args[args.index("--allowedTools") + 1:], ["Bash(npm test*)", "Bash(python *)"])

    def test_command_line_string(self):
        os.environ["BRIDGE_CLAUDE_CMD"] = f'"{sys.executable}" "{STUB}"'
        self.assertEqual(cc.ClaudeCodeDriver().cmd, [sys.executable, STUB])


class StubRuns(EnvSandbox):
    def test_available(self):
        self.assertEqual(self.driver().available(), (True, "9.9.9 (Claude Code stub)"))
        ok, why = cc.ClaudeCodeDriver(cmd=[os.path.join(self.cwd, "no-such-claude.exe")]).available()
        self.assertFalse(ok)
        self.assertIn("not found", why)

    def test_start_end_to_end(self):
        os.environ["STUB_FIXTURE"] = fixture("tests")
        os.environ["STUB_ARGS_OUT"] = self.args_out
        events = list(self.driver(model="haiku").start("Fix calc", self.cwd, 30))
        self.assertEqual(len(terminal(events)), 1)
        self.assertEqual(events[-1].kind, "final")
        self.assertEqual(events[-1].final["status"], "done")
        self.assertIn("Editing calc.py", [e.text for e in events])
        got = self.received()
        self.assertEqual(os.path.realpath(got["cwd"]).lower(), os.path.realpath(self.cwd).lower())
        self.assertEqual(got["argv"][:2], ["-p", "Fix calc"])
        self.assertEqual(json.loads(got["argv"][got["argv"].index("--json-schema") + 1]), FINAL_SCHEMA)
        self.assertEqual(got["argv"][got["argv"].index("--model") + 1], "haiku")

    def test_question_then_resume(self):
        os.environ["STUB_FIXTURE"] = fixture("question")
        q = list(self.driver().start("Ask first", self.cwd, 30))[-1]
        self.assertEqual(q.final["status"], "question")
        os.environ["STUB_FIXTURE"] = fixture("resume")
        os.environ["STUB_ARGS_OUT"] = self.args_out
        r = list(self.driver().resume(q.session_id, "hello", self.cwd, 30))
        self.assertEqual(r[-1].final["status"], "done")
        argv = self.received()["argv"]
        self.assertEqual(argv[argv.index("--resume") + 1], q.session_id)
        self.assertEqual(argv[1], "hello")

    def test_nonzero_exit_without_result(self):
        os.environ["STUB_STDERR"] = "Error: not logged in"
        os.environ["STUB_EXIT"] = "1"
        events = list(self.driver().start("x", self.cwd, 30))
        self.assertEqual([e.kind for e in events], ["error"])
        self.assertIn("not logged in", events[0].text)

    def test_nonzero_exit_after_result(self):
        os.environ["STUB_FIXTURE"] = fixture("done")
        os.environ["STUB_EXIT"] = "3"
        events = list(self.driver().start("x", self.cwd, 30))
        self.assertEqual(events[-1].kind, "error")
        self.assertEqual(len(terminal(events)), 1)

    def test_recorded_failed_resume(self):
        os.environ["STUB_FIXTURE"] = fixture("badresume")
        os.environ["STUB_EXIT"] = "1"
        events = list(self.driver().resume("00000000-0000-4000-8000-000000000000", "go", self.cwd, 30))
        self.assertEqual([e.kind for e in events], ["error"])
        self.assertIn("No conversation found", events[0].text)

    def test_timeout_kills_the_process_tree(self):
        os.environ["STUB_FIXTURE"] = fixture("question")
        os.environ["STUB_SLEEP"] = "60"
        pid_file = os.path.join(self.cwd, "child.pid")
        os.environ["STUB_CHILD_PID_OUT"] = pid_file
        t = time.monotonic()
        events = list(self.driver().start("x", self.cwd, 3))
        elapsed = time.monotonic() - t
        self.assertLess(elapsed, 30)
        self.assertEqual([e.kind for e in events], ["error"])  # the result line alone is not enough: no clean exit
        self.assertIn("timed out after 3 s", events[0].text)
        with open(pid_file) as f:
            child = int(f.read())
        deadline = time.monotonic() + 10
        while pid_alive(child) and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertFalse(pid_alive(child), "grandchild survived the kill")

    def test_closing_the_stream_early_stops_the_agent(self):
        os.environ["STUB_FIXTURE"] = fixture("tests")
        os.environ["STUB_SLEEP"] = "60"
        pid_file = os.path.join(self.cwd, "child.pid")
        os.environ["STUB_CHILD_PID_OUT"] = pid_file
        gen = self.driver().start("x", self.cwd, 120)
        first = next(gen)
        self.assertEqual(first.kind, "update")
        t = time.monotonic()
        gen.close()
        self.assertLess(time.monotonic() - t, 20)
        with open(pid_file) as f:
            child = int(f.read())
        deadline = time.monotonic() + 10
        while pid_alive(child) and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertFalse(pid_alive(child))

    def test_missing_executable_is_an_error_event(self):
        events = list(cc.ClaudeCodeDriver(cmd=[os.path.join(self.cwd, "nope.exe")]).start("x", self.cwd, 5))
        self.assertEqual([e.kind for e in events], ["error"])


if __name__ == "__main__":
    unittest.main()
