"""Claude Code driver: runs the installed `claude` CLI headless and normalizes its stream-json output.

Command line (start):
    claude -p <prompt> --output-format stream-json --verbose
           --json-schema <FINAL_SCHEMA> --append-system-prompt <AGENT_PROTOCOL>
           --permission-mode acceptEdits --allowedTools <test/read-only shell commands...>
           [--model <BRIDGE_CLAUDE_MODEL>] [--max-budget-usd <BRIDGE_CLAUDE_MAX_BUDGET_USD>]
Resume adds `--resume <session_id>` and passes the team's answer as the prompt.

Permission choice: `acceptEdits` lets the agent create and edit files inside its working folder without a
prompt. Shell commands are not auto-accepted in that mode, so `--allowedTools` whitelists the commands an
agent needs to check its work (python/py/pytest test runs, read-only git). Anything else that would need a
permission prompt is denied automatically in print mode (nobody can answer it). We never use
`bypassPermissions` / `--dangerously-skip-permissions`. Override the whitelist with
BRIDGE_CLAUDE_ALLOWED_TOOLS (comma separated, e.g. "Bash(python *),Bash(npm test*)").

Where the structured answer lives (measured on Claude Code 2.1.x): the CLI implements --json-schema with a
`StructuredOutput` tool. The final `{"type": "result"}` line carries it as `structured_output` (a dict) and
also as `result` (the same object as a JSON string). We read `structured_output`, then `result` parsed as JSON
(fenced or bare), then the last `StructuredOutput` tool_use input seen in the stream.

Environment:
    BRIDGE_CLAUDE_CMD    command to run instead of `claude` (a path, or a command line such as `py -3 stub.py`)
    BRIDGE_CLAUDE_MODEL  model alias or id passed as --model (e.g. "haiku"); unset = the CLI default
    BRIDGE_CLAUDE_MAX_BUDGET_USD  optional --max-budget-usd cap per run
    BRIDGE_CLAUDE_ALLOWED_TOOLS   optional comma-separated --allowedTools override
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
from typing import Iterable, Iterator

from bridge.drivers.base import AGENT_PROTOCOL, FINAL_SCHEMA, DriverEvent

DEFAULT_ALLOWED_TOOLS = [
    "Bash(python *)",
    "Bash(python3 *)",
    "Bash(py *)",
    "Bash(pytest *)",
    "Bash(git status*)",
    "Bash(git diff*)",
    "Bash(git log*)",
    "Bash(ls *)",
]

FINAL_STATUSES = ("done", "question", "blocked")
MAX_LINE = 160

# --------------------------------------------------------------------------------------------- parsing


def _short(text: str, limit: int = MAX_LINE) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def _first_line(text: str) -> str:
    for line in text.splitlines():
        line = line.strip().lstrip("#>*- ").strip()
        if line:
            return _short(line)
    return ""


def rel_path(path: str | None, cwd) -> str | None:
    """Show a file relative to the working folder (a path or a list of equivalent paths), forward slashes."""
    if not path:
        return None
    p = str(path).replace("\\", "/")
    roots = cwd if isinstance(cwd, (list, tuple)) else [cwd]
    for root in roots:
        c = str(root or "").replace("\\", "/").rstrip("/")
        if c and p.lower().startswith(c.lower() + "/"):
            return p[len(c) + 1:]
    return p


_CD_PREFIX = re.compile(r'^\s*(?:cd|Set-Location)\s+(?:"[^"]*"|\'[^\']*\'|\S+)\s*(?:&&|;)\s*', re.I)


def _strip_cd(command: str) -> str:
    """Drop a leading `cd <folder> &&` so the line shows the command, not the absolute path."""
    return _CD_PREFIX.sub("", command, count=1)


def describe_tool(name: str, inp: dict, cwd=None) -> tuple[str, str | None] | None:
    """(human line, file) for a tool call, or None when it should not be shown."""
    inp = inp if isinstance(inp, dict) else {}
    if name == "StructuredOutput":
        return None  # the final answer itself; reported as the final event
    path = inp.get("file_path") or inp.get("notebook_path") or inp.get("path")
    f = rel_path(path, cwd) if name not in ("Glob", "Grep", "LS") else None
    if name in ("Edit", "MultiEdit", "NotebookEdit"):
        return f"Editing {f}", f
    if name == "Write":
        return f"Writing {f}", f
    if name == "Read":
        return f"Reading {f}", f
    if name in ("Bash", "PowerShell"):
        cmd = _first_line(_strip_cd(str(inp.get("command", "")))) or (inp.get("description") or "")
        return _short(f"Running: {cmd}"), None
    if name in ("Glob", "Grep"):
        return _short(f"Searching: {inp.get('pattern', '')}"), None
    if name == "LS":
        return f"Listing {rel_path(path, cwd) or '.'}", None
    if name in ("TodoWrite", "TaskCreate", "TaskUpdate"):
        return "Updating its plan", None
    if name in ("Task", "Agent"):
        return _short(f"Delegating: {inp.get('description') or inp.get('prompt') or 'subtask'}"), None
    if name == "WebFetch":
        return _short(f"Fetching {inp.get('url', '')}"), None
    if name == "WebSearch":
        return _short(f"Searching the web: {inp.get('query', '')}"), None
    return f"Using {name}", f


def _parse_json_text(text) -> dict | None:
    if isinstance(text, dict):
        return text
    if not isinstance(text, str) or not text.strip():
        return None
    s = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", s, re.S)
    if m:
        s = m.group(1)
    try:
        v = json.loads(s)
        return v if isinstance(v, dict) else None
    except ValueError:
        pass
    i, j = s.find("{"), s.rfind("}")
    if 0 <= i < j:
        try:
            v = json.loads(s[i: j + 1])
            return v if isinstance(v, dict) else None
        except ValueError:
            return None
    return None


def normalize_final(obj) -> dict | None:
    """Validate a FINAL_SCHEMA answer; return a clean dict or None."""
    if not isinstance(obj, dict) or obj.get("status") not in FINAL_STATUSES:
        return None
    summary = obj.get("summary")
    if not isinstance(summary, str):
        return None
    out = {"status": obj["status"], "summary": summary.strip()}
    if obj["status"] == "question":
        q = obj.get("question")
        out["question"] = q.strip() if isinstance(q, str) and q.strip() else out["summary"]
        opts = obj.get("options") or []
        out["options"] = [str(o).strip() for o in opts if str(o).strip()][:4] if isinstance(opts, list) else []
        target = obj.get("for")
        out["for"] = target.strip() if isinstance(target, str) and target.strip() else "team"
    return out


class StreamParser:
    """Turns stream-json lines into DriverEvents. Pure: no process, no clock.

    feed(line) returns the update events for that line. finish(returncode, stderr, timed_out) returns the
    single terminal event ('final' or 'error').
    """

    def __init__(self, cwd: str | None = None):
        # the folder we started in, plus the cwd the CLI reports (it may spell the same folder differently)
        self.roots: list[str] = []
        if cwd:
            self.roots.append(cwd)
            real = os.path.realpath(cwd)
            if real != cwd:
                self.roots.append(real)
        self.session_id: str | None = None
        self.result: dict | None = None
        self.last_structured: dict | None = None
        self.bad_lines = 0

    def feed(self, line: str) -> list[DriverEvent]:
        line = line.strip()
        if not line:
            return []
        try:
            msg = json.loads(line)
        except ValueError:
            self.bad_lines += 1
            return []
        if not isinstance(msg, dict):
            return []
        if msg.get("session_id") and not self.session_id:
            self.session_id = msg["session_id"]
        kind = msg.get("type")
        if kind == "system" and msg.get("subtype") == "init":
            self.session_id = msg.get("session_id") or self.session_id
            if msg.get("cwd") and msg["cwd"] not in self.roots:
                self.roots.append(msg["cwd"])
            return []
        if kind == "result":
            self.result = msg
            return []
        if kind != "assistant" or msg.get("parent_tool_use_id"):
            return []  # subagent chatter and tool results are not shown
        events = []
        content = (msg.get("message") or {}).get("content") or []
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "tool_use":
                name = block.get("name") or "tool"
                inp = block.get("input") or {}
                if name == "StructuredOutput" and isinstance(inp, dict):
                    self.last_structured = inp
                shown = describe_tool(name, inp, self.roots)
                if shown:
                    text, f = shown
                    events.append(DriverEvent(kind="update", text=text, tool=name, file=f, raw=block))
            elif btype == "text":
                text = _first_line(block.get("text") or "")
                if text:
                    events.append(DriverEvent(kind="update", text=text, raw=block))
        return events

    def finish(self, returncode: int | None = 0, stderr: str = "", timed_out: bool = False,
               timeout: float | None = None) -> DriverEvent:
        res = self.result or {}
        sid = res.get("session_id") or self.session_id
        cost = res.get("total_cost_usd")
        cost = float(cost) if isinstance(cost, (int, float)) else None
        tail = _short(stderr.strip().splitlines()[-1], 300) if stderr and stderr.strip() else ""
        if timed_out:
            secs = f" after {timeout:g} s" if timeout else ""
            return DriverEvent(kind="error", text=f"Claude Code timed out{secs} and was stopped.",
                               session_id=sid, cost_usd=cost, raw=res)
        if not self.result:
            why = tail or f"exit code {returncode}"
            return DriverEvent(kind="error", text=f"Claude Code ended without a result ({why}).",
                               session_id=sid, raw={"returncode": returncode, "stderr": stderr[-2000:]})
        if res.get("is_error") or res.get("subtype") not in (None, "success"):
            errs = res.get("errors")
            detail = "; ".join(str(e) for e in errs) if isinstance(errs, list) and errs else ""
            detail = detail or (res.get("result") if isinstance(res.get("result"), str) else "") or tail
            detail = detail or str(res.get("subtype") or "error")
            return DriverEvent(kind="error", text=_short(f"Claude Code failed: {detail}", 400),
                               session_id=sid, cost_usd=cost, raw=res)
        if returncode not in (0, None):
            return DriverEvent(kind="error", text=_short(f"Claude Code exited with code {returncode}. {tail}", 400),
                               session_id=sid, cost_usd=cost, raw=res)
        final = None
        for candidate in (res.get("structured_output"), _parse_json_text(res.get("result")), self.last_structured):
            final = normalize_final(candidate)
            if final:
                break
        if not final:
            got = res.get("result") if isinstance(res.get("result"), str) else ""
            return DriverEvent(kind="error",
                               text=_short("Claude Code finished without a valid final answer. " + got, 400),
                               session_id=sid, cost_usd=cost, raw=res)
        return DriverEvent(kind="final", text=final["summary"], final=final, session_id=sid, cost_usd=cost,
                           raw=res)


def parse_stream(lines: Iterable[str], cwd: str | None = None, returncode: int | None = 0, stderr: str = "",
                 timed_out: bool = False) -> list[DriverEvent]:
    """All events for a finished stream: updates then exactly one terminal event."""
    p = StreamParser(cwd)
    out: list[DriverEvent] = []
    for line in lines:
        out.extend(p.feed(line))
    out.append(p.finish(returncode, stderr, timed_out))
    return out


# --------------------------------------------------------------------------------------------- process


def _split_cmd(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    value = str(value).strip()
    if os.path.exists(value):
        return [value]
    parts = shlex.split(value, posix=(os.name != "nt"))
    return [p[1:-1] if len(p) >= 2 and p[0] == p[-1] == '"' else p for p in parts]


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop the process and everything it started."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


class ClaudeCodeDriver:
    kind = "claude-code"
    name = "Claude Code"
    live = True

    def __init__(self, cmd=None, model: str | None = None, allowed_tools: list[str] | None = None,
                 max_budget_usd: float | None = None):
        env_cmd = os.environ.get("BRIDGE_CLAUDE_CMD")
        if cmd is not None:
            self.cmd = _split_cmd(cmd)
        elif env_cmd:
            self.cmd = _split_cmd(env_cmd)
        else:
            self.cmd = [shutil.which("claude") or "claude"]
        self.model = model if model is not None else (os.environ.get("BRIDGE_CLAUDE_MODEL") or None)
        env_tools = os.environ.get("BRIDGE_CLAUDE_ALLOWED_TOOLS")
        if allowed_tools is not None:
            self.allowed_tools = list(allowed_tools)
        elif env_tools:
            self.allowed_tools = [t.strip() for t in env_tools.split(",") if t.strip()]
        else:
            self.allowed_tools = list(DEFAULT_ALLOWED_TOOLS)
        budget = max_budget_usd if max_budget_usd is not None else os.environ.get("BRIDGE_CLAUDE_MAX_BUDGET_USD")
        self.max_budget_usd = float(budget) if budget not in (None, "") else None
        self._procs: set[subprocess.Popen] = set()
        self._procs_lock = threading.Lock()

    def cancel(self) -> None:
        """Stop every running Claude Code process (and its children) at once, e.g. on a cancel from the board."""
        with self._procs_lock:
            procs = list(self._procs)
        for proc in procs:
            kill_tree(proc)

    # -- Driver protocol

    def available(self) -> tuple[bool, str]:
        try:
            p = subprocess.run(self.cmd + ["--version"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", stdin=subprocess.DEVNULL, timeout=30)
        except FileNotFoundError:
            return False, "Claude Code CLI not found (install it or set BRIDGE_CLAUDE_CMD)."
        except subprocess.TimeoutExpired:
            return False, "`claude --version` did not answer within 30 s."
        except OSError as e:
            return False, f"Claude Code CLI could not start: {e}"
        if p.returncode != 0:
            return False, _short(f"`claude --version` failed: {(p.stderr or p.stdout).strip()}", 300)
        return True, (p.stdout.strip().splitlines() or ["claude"])[0]

    def start(self, prompt: str, cwd: str, timeout: float) -> Iterator[DriverEvent]:
        return self._run(self.build_args(prompt), cwd, timeout)

    def resume(self, session_id: str, message: str, cwd: str, timeout: float) -> Iterator[DriverEvent]:
        return self._run(self.build_args(message, resume=session_id), cwd, timeout)

    # -- internals

    def build_args(self, prompt: str, resume: str | None = None) -> list[str]:
        if prompt.startswith("-"):
            prompt = " " + prompt  # never let the prompt be read as an option
        args = list(self.cmd) + [
            "-p", prompt,
            "--output-format", "stream-json",
            "--verbose",
            "--json-schema", json.dumps(FINAL_SCHEMA, separators=(",", ":")),
            "--append-system-prompt", AGENT_PROTOCOL,
            "--permission-mode", "acceptEdits",
        ]
        if self.model:
            args += ["--model", self.model]
        if self.max_budget_usd is not None:
            args += ["--max-budget-usd", f"{self.max_budget_usd:g}"]
        if resume:
            args += ["--resume", resume]
        if self.allowed_tools:
            # variadic option: keep it last so nothing after it is read as a tool name
            args += ["--allowedTools", *self.allowed_tools]
        return args

    def _run(self, args: list[str], cwd: str, timeout: float) -> Iterator[DriverEvent]:
        parser = StreamParser(cwd)
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            kwargs["start_new_session"] = True
        env = dict(os.environ)
        env.pop("CLAUDECODE", None)  # a bridge started from inside Claude Code must still run a fresh session
        try:
            proc = subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                    bufsize=1, env=env, **kwargs)
        except (OSError, ValueError) as e:
            yield DriverEvent(kind="error", text=f"Could not start Claude Code: {e}")
            return
        with self._procs_lock:
            self._procs.add(proc)

        timed_out = threading.Event()
        done = threading.Event()

        def watchdog():
            if not done.wait(timeout) and proc.poll() is None:
                timed_out.set()
                kill_tree(proc)

        err_chunks: list[str] = []

        def drain_err():
            try:
                for chunk in iter(proc.stderr.readline, ""):
                    err_chunks.append(chunk)
                    if len(err_chunks) > 400:
                        del err_chunks[:200]
            except Exception:
                pass

        threads = [threading.Thread(target=watchdog, daemon=True), threading.Thread(target=drain_err, daemon=True)]
        for t in threads:
            t.start()
        finished = False
        try:
            for line in iter(proc.stdout.readline, ""):
                for ev in parser.feed(line):
                    yield ev
            try:
                rc = proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                kill_tree(proc)
                rc = proc.wait()
            done.set()
            threads[1].join(timeout=5)
            finished = True
            yield parser.finish(rc, "".join(err_chunks), timed_out.is_set(), timeout)
        finally:
            done.set()
            if not finished:  # consumer stopped early (cancel): do not leave the agent running
                kill_tree(proc)
            with self._procs_lock:
                self._procs.discard(proc)
            for stream in (proc.stdout, proc.stderr):
                try:
                    stream.close()
                except Exception:
                    pass


if __name__ == "__main__":  # manual check: python -m bridge.drivers.claude_code
    ok, why = ClaudeCodeDriver().available()
    print("available:", ok, why)
    sys.exit(0 if ok else 1)
