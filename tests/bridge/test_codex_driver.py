"""Codex driver tests. No model calls: the parser runs over recorded streams and the driver runs a stub CLI.

Fixtures: codex_hello / codex_question / codex_resume / codex_schema_rejected are sanitized recordings of the
real OpenAI Codex CLI 0.175.0 (`codex exec --json`, one thread: create hello.txt, then a question, then the
answer). codex_schema_rejected is the real API refusal of the raw FINAL_SCHEMA (why codex_schema() exists).
codex_synthetic_* are hand-written in the same shape, for cases a cheap real run cannot produce on demand.
"""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridge.drivers import get_driver, short_name  # noqa: E402
from bridge.drivers.base import FINAL_SCHEMA  # noqa: E402
from bridge.drivers.codex import (  # noqa: E402
    CodexDriver, CodexStreamParser, codex_schema, describe_item, parse_lines,
)

FIX = Path(__file__).resolve().parent / "fixtures"
REPO = r"C:\work\repo"
THREAD = "01a289fc-1e2b-7813-a576-b7c7b5b9f49e"


def fixture_lines(name):
    return (FIX / name).read_text(encoding="utf-8").splitlines(keepends=True)


def terminal(events):
    return [e for e in events if e.kind in ("final", "error")]


class ParserOverRecordings(unittest.TestCase):
    def test_hello_done(self):
        evs = parse_lines(fixture_lines("codex_hello.jsonl"), cwd=REPO)
        self.assertEqual([e.kind for e in evs], ["update", "update", "final"])
        self.assertEqual(evs[0].text, "I\u2019ll create hello.txt containing `hi`.")
        self.assertEqual((evs[1].text, evs[1].tool, evs[1].file), ("Writing hello.txt", "Write", "hello.txt"))
        f = evs[-1]
        self.assertEqual(f.final, {"status": "done", "summary": "Created hello.txt containing hi."})
        self.assertEqual(f.session_id, THREAD)
        self.assertIsNone(f.cost_usd)
        self.assertEqual(f.raw["usage"]["output_tokens"], 116)

    def test_question(self):
        evs = parse_lines(fixture_lines("codex_question.jsonl"), cwd=REPO)
        self.assertEqual(len(terminal(evs)), 1)
        self.assertIn("Running: git status --short --branch", [e.text for e in evs])
        f = evs[-1].final
        self.assertEqual(f["status"], "question")
        self.assertEqual(f["question"], "Should hello.txt say hi or HI?")
        self.assertEqual(f["options"], ["hi", "HI"])
        self.assertEqual(f["for"], "team")
        self.assertEqual(evs[-1].session_id, THREAD)

    def test_resume_done(self):
        evs = parse_lines(fixture_lines("codex_resume.jsonl"), cwd=REPO)
        self.assertEqual(evs[-1].final["status"], "done")
        edits = [e for e in evs if e.tool == "Edit"]
        self.assertEqual([(e.text, e.file) for e in edits], [("Editing hello.txt", "hello.txt")])

    def test_schema_rejected_is_one_error(self):
        evs = parse_lines(fixture_lines("codex_schema_rejected.jsonl"), cwd=REPO, returncode=1)
        self.assertEqual([e.kind for e in evs], ["error"])
        self.assertIn("Invalid schema", evs[0].text)
        self.assertNotIn("{", evs[0].text)  # the nested JSON error is unwrapped
        self.assertEqual(evs[0].session_id, "01a289fb-f9d2-7191-b34a-665fbfa9b150")

    def test_misc_items_and_fenced_final(self):
        evs = parse_lines(fixture_lines("codex_synthetic_misc.jsonl"), cwd=REPO)
        texts = [e.text for e in evs if e.kind == "update"]
        self.assertEqual(texts, ["Updating the plan", "Using docs.search", "Searching the web for loyalty credit rules",
                                 "Warning: command timed out", "Deleting old.txt", "Writing shop/new.py"])
        self.assertEqual(evs[-1].final["status"], "blocked")
        self.assertEqual(evs[-1].session_id, "00000000-0000-4000-8000-0000000000c1")

    def test_no_structured_answer_is_error(self):
        evs = parse_lines(fixture_lines("codex_synthetic_no_answer.jsonl"), cwd=REPO)
        self.assertEqual([e.kind for e in evs], ["update", "update", "error"])
        self.assertEqual(evs[0].text, "Looking at the files.")
        self.assertIn("without a valid final answer", evs[-1].text)

    def test_partial_stream_is_error_with_exit_code(self):
        evs = parse_lines(fixture_lines("codex_synthetic_partial.jsonl"), cwd=REPO, returncode=1,
                          stderr="WARNING: approvals\nError: not logged in\n")
        self.assertEqual([e.kind for e in evs], ["update", "error"])
        self.assertEqual(evs[0].text, "Running: python -m unittest -q")
        self.assertIn("code 1", evs[-1].text)
        self.assertIn("not logged in", evs[-1].text)

    def test_exactly_one_terminal_and_nothing_after(self):
        p = CodexStreamParser(REPO)
        evs = []
        for line in fixture_lines("codex_hello.jsonl") * 2:
            evs += p.feed(line)
        evs += p.finish(0, "")
        self.assertEqual(len(terminal(evs)), 1)

    def test_garbage_lines_ignored(self):
        self.assertEqual([e.kind for e in parse_lines(["nope\n", "[1]\n", "\n"])], ["error"])


class Helpers(unittest.TestCase):
    def test_codex_schema_is_strict(self):
        s = codex_schema()
        self.assertEqual(sorted(s["required"]), sorted(FINAL_SCHEMA["properties"]))
        self.assertEqual(s["properties"]["question"]["type"], ["string", "null"])
        self.assertEqual(s["properties"]["options"]["type"], ["array", "null"])
        self.assertNotIn("maxItems", s["properties"]["options"])
        self.assertEqual(s["properties"]["status"], FINAL_SCHEMA["properties"]["status"])
        self.assertIn("maxItems", FINAL_SCHEMA["properties"]["options"])  # base schema untouched

    def test_describe_item_unwraps_shell(self):
        e = describe_item({"type": "command_execution", "command": "/bin/bash -lc 'pytest -q'"})[0]
        self.assertEqual(e.text, "Running: pytest -q")
        e = describe_item({"type": "command_execution", "command": "git log -1"})[0]
        self.assertEqual(e.text, "Running: git log -1")

    def test_command_lines(self):
        d = CodexDriver(cmd=["codex"], model="gpt-5.5-codex")
        d.cmd = ["codex"]  # on Windows the npm shim is resolved to node + codex.js; keep the test portable
        a = d.build_args(r"C:\w", "s.json")
        self.assertEqual(a[:2], ["codex", "exec"])
        self.assertEqual(a[a.index("--output-schema") + 1], "s.json")
        self.assertEqual(a[a.index("--sandbox") + 1], "workspace-write")
        self.assertEqual(a[a.index("-C") + 1], r"C:\w")
        self.assertIn('approval_policy="never"', a)
        self.assertIn("sandbox_workspace_write.network_access=false", a)
        self.assertEqual(a[a.index("-m") + 1], "gpt-5.5-codex")
        self.assertEqual(a[-1], "-")
        r = d.build_args(r"C:\w", "s.json", resume="abc")
        self.assertEqual(r[:3], ["codex", "exec", "resume"])
        self.assertEqual(r[-2:], ["abc", "-"])
        self.assertIn('sandbox_mode="workspace-write"', r)
        for args in (a, r):
            self.assertIn("--json", args)
            self.assertFalse([x for x in args if "danger" in x])

    def test_env_and_registry(self):
        old = {k: os.environ.get(k) for k in ("BRIDGE_CODEX_CMD", "BRIDGE_CODEX_MODEL")}
        try:
            os.environ["BRIDGE_CODEX_CMD"] = "mycodex --flag"
            os.environ["BRIDGE_CODEX_MODEL"] = "o-test"
            d = get_driver("codex")
            self.assertIsInstance(d, CodexDriver)
            self.assertEqual(d.cmd, ["mycodex", "--flag"])
            self.assertEqual(d.model, "o-test")
            self.assertEqual((d.kind, d.name, d.live), ("codex", "Codex", True))
            self.assertEqual(short_name("codex"), "codex")
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


STUB = textwrap.dedent(r'''
    import json, os, subprocess, sys, time
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    argv = sys.argv[1:]
    if argv == ["--version"]:
        print("codex-cli 0.175.0")
        sys.exit(int(os.environ.get("CODEX_STUB_VERSION_EXIT", "0")))
    prompt = sys.stdin.read()
    rec = os.environ.get("CODEX_STUB_RECORD")
    if rec:
        schema = argv[argv.index("--output-schema") + 1]
        with open(rec, "w", encoding="utf-8") as f:
            json.dump({"argv": argv, "stdin": prompt, "cwd": os.getcwd(),
                       "schema": json.load(open(schema, encoding="utf-8"))}, f)
    child = os.environ.get("CODEX_STUB_CHILD")
    if child:
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        with open(child, "w") as f:
            f.write(str(p.pid))
    fx = os.environ.get("CODEX_STUB_FIXTURE")
    if fx:
        for line in open(fx, encoding="utf-8"):
            sys.stdout.write(line)
            sys.stdout.flush()
    sys.stderr.write(os.environ.get("CODEX_STUB_STDERR", ""))
    sys.stderr.flush()
    time.sleep(float(os.environ.get("CODEX_STUB_SLEEP", "0")))
    sys.exit(int(os.environ.get("CODEX_STUB_EXIT", "0")))
''')


def pid_alive(pid):
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class DriverWithStub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.stub = Path(cls.tmp.name) / "codex_stub.py"
        cls.stub.write_text(STUB, encoding="utf-8")
        cls.work = Path(cls.tmp.name) / "work"
        cls.work.mkdir()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self._env = dict(os.environ)
        for k in list(os.environ):
            if k.startswith("CODEX_STUB_"):
                del os.environ[k]
        self.driver = CodexDriver(cmd=[sys.executable, str(self.stub)], model="stub-model")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_available(self):
        ok, why = self.driver.available()
        self.assertTrue(ok)
        self.assertIn("0.175.0", why)
        os.environ["CODEX_STUB_VERSION_EXIT"] = "2"
        self.assertFalse(self.driver.available()[0])
        ok, why = CodexDriver(cmd=["definitely-not-a-codex-binary-xyz"]).available()
        self.assertFalse(ok)
        self.assertIn("not found", why)

    def test_start_passes_protocol_prompt_schema_and_cwd(self):
        rec = Path(self.tmp.name) / "rec_start.json"
        os.environ["CODEX_STUB_FIXTURE"] = str(FIX / "codex_hello.jsonl")
        os.environ["CODEX_STUB_RECORD"] = str(rec)
        evs = list(self.driver.start("Build it.\nLine two with \"quotes\".", str(self.work), 30))
        self.assertEqual(len(terminal(evs)), 1)
        self.assertEqual(evs[-1].final["status"], "done")
        r = json.loads(rec.read_text(encoding="utf-8"))
        self.assertTrue(r["stdin"].endswith("Build it.\nLine two with \"quotes\"."))
        self.assertIn("project board", r["stdin"])  # AGENT_PROTOCOL is prepended on start
        self.assertEqual(r["schema"], codex_schema())
        self.assertEqual(Path(r["cwd"]).resolve(), self.work.resolve())
        self.assertNotIn("resume", r["argv"])
        schema_file = r["argv"][r["argv"].index("--output-schema") + 1]
        self.assertFalse(os.path.exists(schema_file), "temp schema file not cleaned up")

    def test_resume_uses_session(self):
        rec = Path(self.tmp.name) / "rec_resume.json"
        os.environ["CODEX_STUB_FIXTURE"] = str(FIX / "codex_resume.jsonl")
        os.environ["CODEX_STUB_RECORD"] = str(rec)
        evs = list(self.driver.resume(THREAD, "HI", str(self.work), 30))
        self.assertEqual(evs[-1].final["status"], "done")
        self.assertEqual(evs[-1].session_id, THREAD)
        r = json.loads(rec.read_text(encoding="utf-8"))
        self.assertEqual(r["argv"][:2], ["exec", "resume"])
        self.assertEqual(r["argv"][-2:], [THREAD, "-"])
        self.assertEqual(r["stdin"], "HI")
        self.assertEqual(Path(r["cwd"]).resolve(), self.work.resolve())

    def test_nonzero_exit_without_result(self):
        os.environ["CODEX_STUB_FIXTURE"] = str(FIX / "codex_synthetic_partial.jsonl")
        os.environ["CODEX_STUB_EXIT"] = "3"
        os.environ["CODEX_STUB_STDERR"] = "Error: authentication required\n"
        evs = list(self.driver.start("x", str(self.work), 30))
        self.assertEqual([e.kind for e in evs], ["update", "error"])
        self.assertIn("code 3", evs[-1].text)
        self.assertIn("authentication required", evs[-1].text)
        self.assertEqual(evs[-1].session_id, "00000000-0000-4000-8000-0000000000c3")

    def test_timeout_kills_tree(self):
        childfile = Path(self.tmp.name) / "child.pid"
        os.environ["CODEX_STUB_FIXTURE"] = str(FIX / "codex_synthetic_partial.jsonl")
        os.environ["CODEX_STUB_SLEEP"] = "60"
        os.environ["CODEX_STUB_CHILD"] = str(childfile)
        t = time.monotonic()
        evs = list(self.driver.start("x", str(self.work), 3))
        self.assertLess(time.monotonic() - t, 25)
        self.assertEqual([e.kind for e in evs], ["update", "error"])
        self.assertIn("timed out", evs[-1].text)
        pid = int(childfile.read_text())
        deadline = time.monotonic() + 10
        while pid_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.3)
        self.assertFalse(pid_alive(pid), "grandchild survived the tree kill")

    def test_cli_missing_is_one_error(self):
        evs = list(CodexDriver(cmd=["definitely-not-a-codex-binary-xyz"]).start("x", str(self.work), 5))
        self.assertEqual([e.kind for e in evs], ["error"])
        self.assertIn("Could not start", evs[0].text)


if __name__ == "__main__":
    unittest.main()
