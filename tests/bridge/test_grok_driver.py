"""Grok Build driver tests. No model calls: the parser runs over recorded streams and the driver runs a stub CLI.

Fixtures: grok_hello / grok_question / grok_resume are sanitized recordings of the real Grok Build CLI 1.0.112
(`--output-format streaming-messages-json`, model grok-4.7-build-fast). grok_synthetic_* are hand-written in the
documented shape, for cases a cheap real run cannot produce on demand.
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

from bridge.drivers.base import FINAL_SCHEMA  # noqa: E402
from bridge.drivers.grok_build import (  # noqa: E402
    GrokBuildDriver, GrokStreamParser, describe_tool, parse_final_text, parse_lines,
)

FIX = Path(__file__).resolve().parent / "fixtures"
REPO = r"C:\work\repo"  # the folder the recordings were sanitized to


def fixture_lines(name):
    return (FIX / name).read_text(encoding="utf-8").splitlines(keepends=True)


def terminal(events):
    return [e for e in events if e.kind in ("final", "error")]


class ParserOverRecordings(unittest.TestCase):
    def test_hello_done(self):
        evs = parse_lines(fixture_lines("grok_hello.jsonl"), cwd=REPO)
        self.assertEqual(len(terminal(evs)), 1)
        self.assertEqual(evs[-1].kind, "final")
        self.assertEqual(evs[-1].final["status"], "done")
        self.assertIn("hello.txt", evs[-1].final["summary"])
        self.assertEqual(evs[-1].session_id, "142dcde2-36e2-4c63-82ec-b65ec33c7bfb")
        self.assertAlmostEqual(evs[-1].cost_usd, 0.11866)
        writes = [e for e in evs if e.tool == "Write"]
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0].text, "Writing hello.txt")
        self.assertEqual(writes[0].file, "hello.txt")
        # the final message's own text is not repeated as a progress line
        self.assertNotIn(evs[-1].final["summary"], [e.text for e in evs[:-1]])

    def test_question(self):
        evs = parse_lines(fixture_lines("grok_question.jsonl"), cwd=REPO)
        self.assertEqual([e.kind for e in evs], ["final"])
        f = evs[0].final
        self.assertEqual(f["status"], "question")
        self.assertEqual(f["options"], ["Loyalty credit", "Store credit"])
        self.assertEqual(f["for"], "lena")
        self.assertTrue(f["question"].endswith("?"))
        self.assertEqual(evs[0].session_id, "7a0cbe9c-6ba9-4b88-8f0c-878516f0f8a6")

    def test_resume_progress_and_done(self):
        evs = parse_lines(fixture_lines("grok_resume.jsonl"), cwd=REPO)
        self.assertEqual(len(terminal(evs)), 1)
        self.assertEqual(evs[-1].final["status"], "done")
        self.assertEqual(evs[-1].session_id, "7a0cbe9c-6ba9-4b88-8f0c-878516f0f8a6")
        texts = [e.text for e in evs if e.kind == "update"]
        self.assertIn("Reading shop/receipt.py", texts)
        self.assertIn("Editing shop/receipt.py", texts)
        self.assertIn("Editing test_receipt.py", texts)
        self.assertIn("Running: python -m unittest", texts)
        self.assertNotIn("placeholder", texts)  # filler interim summaries are dropped
        edits = {e.file for e in evs if e.tool == "Edit"}
        self.assertEqual(edits, {"shop/receipt.py", "test_receipt.py"})
        bash = [e for e in evs if e.tool == "Bash"]
        self.assertEqual(len(bash), 1)
        self.assertIsNone(bash[0].file)
        for e in evs:
            self.assertNotIn("\n", e.text)

    def test_schema_failure_is_error(self):
        evs = parse_lines(fixture_lines("grok_synthetic_schema_error.jsonl"), cwd=REPO)
        self.assertEqual(len(terminal(evs)), 1)
        self.assertEqual(evs[-1].kind, "error")
        self.assertIn("did not match", evs[-1].text)
        self.assertEqual(evs[-1].session_id, "00000000-0000-4000-8000-000000000001")
        self.assertEqual([e.text for e in evs[:-1]], ["Looking at the files."])

    def test_final_parsed_from_text_when_no_structured_output(self):
        evs = parse_lines(fixture_lines("grok_synthetic_text_final.jsonl"), cwd=REPO)
        self.assertEqual(evs[0].text, "Running: python -m pytest -q")
        self.assertEqual(evs[-1].kind, "final")
        self.assertEqual(evs[-1].final["status"], "blocked")
        self.assertIsNone(evs[-1].cost_usd)  # 0 means unknown, never reported as free

    def test_stream_without_result_is_error(self):
        evs = parse_lines(fixture_lines("grok_synthetic_partial.jsonl"), cwd=REPO, returncode=1,
                          stderr="warning: sandbox could not be applied\nError: not signed in\n")
        self.assertEqual([e.kind for e in evs], ["update", "error"])
        self.assertEqual(evs[0].text, "Reading shop/receipt.py")
        self.assertIn("code 1", evs[-1].text)
        self.assertIn("not signed in", evs[-1].text)
        self.assertNotIn("sandbox", evs[-1].text)

    def test_exactly_one_terminal_and_nothing_after(self):
        p = GrokStreamParser(REPO)
        evs = []
        for line in fixture_lines("grok_hello.jsonl") * 2:  # second copy must be ignored
            evs += p.feed(line)
        evs += p.finish(0, "")
        self.assertEqual(len(terminal(evs)), 1)
        self.assertEqual(evs[-1].kind, "final")

    def test_garbage_lines_ignored(self):
        evs = parse_lines(["not json\n", "[1,2]\n", "\n"], returncode=0)
        self.assertEqual([e.kind for e in evs], ["error"])


class Helpers(unittest.TestCase):
    def test_describe_tool(self):
        cwd = r"C:\work\repo"
        e = describe_tool("search_replace", {"file_path": r"C:\work\repo\shop\receipt.py"}, cwd)
        self.assertEqual((e.text, e.tool, e.file), ("Editing shop/receipt.py", "Edit", "shop/receipt.py"))
        e = describe_tool("list_dir", {"target_directory": cwd}, cwd)
        self.assertEqual((e.text, e.file), ("Listing .", None))
        e = describe_tool("grep", {"pattern": "loyalty"}, cwd)
        self.assertEqual(e.text, "Searching for loyalty")
        e = describe_tool("todo_write", {}, cwd)
        self.assertEqual(e.text, "Updating the plan")
        e = describe_tool("image_gen", {}, cwd)
        self.assertEqual((e.text, e.tool), ("Using image_gen", "image_gen"))
        e = describe_tool("read_file", {"target_file": "/elsewhere/x.py"}, "/home/u/repo")
        self.assertEqual(e.file, "/elsewhere/x.py")

    def test_parse_final_text(self):
        self.assertEqual(parse_final_text('noise {"a": 1} {"status":"done","summary":" ok "} tail'),
                         {"status": "done", "summary": "ok"})
        self.assertIsNone(parse_final_text('{"status":"question","summary":"s"}'))  # question needs a question
        q = parse_final_text('{"status":"question","summary":"s","question":"Which?","options":[1,"b","c","d","e"]}')
        self.assertEqual(q["options"], ["1", "b", "c", "d"])
        self.assertEqual(q["for"], "team")
        self.assertIsNone(parse_final_text("no json here"))

    def test_command_line(self):
        d = GrokBuildDriver(cmd=["grok"], model="grok-4.7-build-fast")
        args = d.build_args(r"C:\w", ["-s", "abc"])
        self.assertEqual(args[:2], ["grok", "-p"])
        self.assertEqual(args[args.index("--output-format") + 1], "streaming-messages-json")
        self.assertEqual(json.loads(args[args.index("--json-schema") + 1]), FINAL_SCHEMA)
        self.assertEqual(args[args.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(args[args.index("--cwd") + 1], r"C:\w")
        self.assertIn("Edit(./**)", args)
        self.assertIn("Bash(git push*)", args)
        self.assertNotIn("--always-approve", args)
        self.assertEqual(args[-2:], ["-s", "abc"])
        self.assertEqual(args[args.index("-m") + 1], "grok-4.7-build-fast")

    def test_env_configuration(self):
        old = {k: os.environ.get(k) for k in ("BRIDGE_GROK_CMD", "BRIDGE_GROK_MODEL", "BRIDGE_GROK_ALLOW")}
        try:
            os.environ["BRIDGE_GROK_CMD"] = "mygrok --debug"
            os.environ["BRIDGE_GROK_MODEL"] = "grok-4.6"
            os.environ["BRIDGE_GROK_ALLOW"] = "Bash(npm test*); Bash(node *)"
            d = GrokBuildDriver()
            self.assertEqual(d.cmd, ["mygrok", "--debug"])
            self.assertEqual(d.model, "grok-4.6")
            self.assertIn("Bash(npm test*)", d.allow)
            self.assertIn("Bash(node *)", d.allow)
            self.assertEqual((d.kind, d.name, d.live), ("grok-build", "Grok Build", True))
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
        print("grok 1.0.112 (stub) [stable]")
        sys.exit(int(os.environ.get("GROK_STUB_VERSION_EXIT", "0")))
    prompt = sys.stdin.read()
    rec = os.environ.get("GROK_STUB_RECORD")
    if rec:
        with open(rec, "w", encoding="utf-8") as f:
            json.dump({"argv": argv, "stdin": prompt, "cwd": os.getcwd()}, f)
    child = os.environ.get("GROK_STUB_CHILD")
    if child:  # a grandchild that must die with the tree
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        with open(child, "w") as f:
            f.write(str(p.pid))
    fx = os.environ.get("GROK_STUB_FIXTURE")
    if fx:
        for line in open(fx, encoding="utf-8"):
            sys.stdout.write(line)
            sys.stdout.flush()
    sys.stderr.write(os.environ.get("GROK_STUB_STDERR", ""))
    sys.stderr.flush()
    time.sleep(float(os.environ.get("GROK_STUB_SLEEP", "0")))
    sys.exit(int(os.environ.get("GROK_STUB_EXIT", "0")))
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
        cls.stub = Path(cls.tmp.name) / "grok_stub.py"
        cls.stub.write_text(STUB, encoding="utf-8")
        cls.work = Path(cls.tmp.name) / "work"
        cls.work.mkdir()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self._env = dict(os.environ)
        for k in list(os.environ):
            if k.startswith("GROK_STUB_"):
                del os.environ[k]
        self.driver = GrokBuildDriver(cmd=[sys.executable, str(self.stub)], model="stub-model")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def run_events(self, it):
        return list(it)

    def test_available(self):
        ok, why = self.driver.available()
        self.assertTrue(ok)
        self.assertIn("1.0.112", why)
        os.environ["GROK_STUB_VERSION_EXIT"] = "2"
        self.assertFalse(self.driver.available()[0])
        missing = GrokBuildDriver(cmd=["definitely-not-a-grok-binary-xyz"])
        ok, why = missing.available()
        self.assertFalse(ok)
        self.assertIn("not found", why)

    def test_start_streams_fixture_and_passes_prompt_on_stdin(self):
        rec = Path(self.tmp.name) / "rec_start.json"
        os.environ["GROK_STUB_FIXTURE"] = str(FIX / "grok_resume.jsonl")
        os.environ["GROK_STUB_RECORD"] = str(rec)
        evs = self.run_events(self.driver.start("Build it.\nLine two with \"quotes\".", str(self.work), 30))
        self.assertEqual(len(terminal(evs)), 1)
        self.assertEqual(evs[-1].kind, "final")
        self.assertEqual(evs[-1].final["status"], "done")
        self.assertGreater(len(evs), 3)
        r = json.loads(rec.read_text(encoding="utf-8"))
        self.assertEqual(r["stdin"], "Build it.\nLine two with \"quotes\".")
        self.assertEqual(Path(r["cwd"]).resolve(), self.work.resolve())
        self.assertIn("-s", r["argv"])
        self.assertNotIn("-r", r["argv"])
        self.assertEqual(r["argv"][r["argv"].index("-m") + 1], "stub-model")

    def test_resume_uses_session(self):
        rec = Path(self.tmp.name) / "rec_resume.json"
        os.environ["GROK_STUB_FIXTURE"] = str(FIX / "grok_question.jsonl")
        os.environ["GROK_STUB_RECORD"] = str(rec)
        evs = self.run_events(self.driver.resume("7a0cbe9c-6ba9-4b88-8f0c-878516f0f8a6", "Loyalty credit",
                                                 str(self.work), 30))
        self.assertEqual(evs[-1].final["status"], "question")
        r = json.loads(rec.read_text(encoding="utf-8"))
        self.assertEqual(r["argv"][-2:], ["-r", "7a0cbe9c-6ba9-4b88-8f0c-878516f0f8a6"])
        self.assertEqual(r["stdin"], "Loyalty credit")

    def test_nonzero_exit_without_result(self):
        os.environ["GROK_STUB_FIXTURE"] = str(FIX / "grok_synthetic_partial.jsonl")
        os.environ["GROK_STUB_EXIT"] = "3"
        os.environ["GROK_STUB_STDERR"] = "Error: authentication required\n"
        evs = self.run_events(self.driver.start("x", str(self.work), 30))
        self.assertEqual([e.kind for e in evs], ["update", "error"])
        self.assertIn("code 3", evs[-1].text)
        self.assertIn("authentication required", evs[-1].text)
        self.assertEqual(evs[-1].session_id, "00000000-0000-4000-8000-000000000003")

    def test_nonzero_exit_after_answer_still_final(self):
        os.environ["GROK_STUB_FIXTURE"] = str(FIX / "grok_hello.jsonl")
        os.environ["GROK_STUB_EXIT"] = "1"
        evs = self.run_events(self.driver.start("x", str(self.work), 30))
        self.assertEqual(len(terminal(evs)), 1)
        self.assertEqual(evs[-1].kind, "final")

    def test_timeout_kills_tree(self):
        childfile = Path(self.tmp.name) / "child.pid"
        os.environ["GROK_STUB_FIXTURE"] = str(FIX / "grok_synthetic_partial.jsonl")
        os.environ["GROK_STUB_SLEEP"] = "60"
        os.environ["GROK_STUB_CHILD"] = str(childfile)
        t = time.monotonic()
        evs = self.run_events(self.driver.start("x", str(self.work), 3))
        self.assertLess(time.monotonic() - t, 25)
        self.assertEqual([e.kind for e in evs], ["update", "error"])
        self.assertIn("timed out", evs[-1].text)
        pid = int(childfile.read_text())
        deadline = time.monotonic() + 10
        while pid_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.3)
        self.assertFalse(pid_alive(pid), "grandchild survived the tree kill")

    def test_cli_missing_is_one_error(self):
        d = GrokBuildDriver(cmd=["definitely-not-a-grok-binary-xyz"])
        evs = self.run_events(d.start("x", str(self.work), 5))
        self.assertEqual([e.kind for e in evs], ["error"])
        self.assertIn("Could not start", evs[0].text)


if __name__ == "__main__":
    unittest.main()
