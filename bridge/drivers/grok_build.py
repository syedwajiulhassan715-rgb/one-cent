"""Grok Build driver: runs the installed `grok` CLI headless and yields normalized DriverEvents.

Command line (one session turn):

    grok -p --output-format streaming-messages-json --json-schema <FINAL_SCHEMA> --rules <AGENT_PROTOCOL>
         --cwd <cwd> --sandbox workspace --permission-mode dontAsk --allow <rule>... --deny <rule>...
         --no-memory --disable-web-search --no-subagents --max-turns N [-m MODEL]
         (-s <new uuid> | -r <session id>)

The prompt goes to stdin (`-p` with no words reads stdin), so long multi-line briefs need no shell quoting.

Output format: `streaming-messages-json` (NDJSON in the Messages API shape). It is the only format that
carries all three things the bridge needs: incremental `assistant` lines with `tool_use` blocks (progress),
the schema answer as `structured_output` on the terminal `result` line, and `total_cost_usd`.
(`stream-json` has no cost; `json` is one object at the end with no progress.)

Permissions: `--permission-mode dontAsk` plus a narrow allowlist. Nobody can answer a prompt in a headless
run, so anything not allowed is refused rather than hanging: reads/searches anywhere, edits and writes under
the working folder only (`Edit(./**)`, `Write(./**)`), and shell commands for running Python tests and
read-only git. `git push`, `rm -rf`, `curl` and `Invoke-WebRequest` are denied outright. `--sandbox workspace`
is also passed: it confines writes to the working folder on Linux and macOS; Grok 1.0.112 on Windows prints
"sandbox could not be applied" and continues, so on Windows the allowlist is the boundary. We do NOT use
`--always-approve`: it would approve any command, and on Windows Grok locks it off under a sandbox profile.
Extra allow rules: env `BRIDGE_GROK_ALLOW` (rules separated by `;`), for example `Bash(npm test*)`.

Env: `BRIDGE_GROK_CMD` (CLI command, default `grok`), `BRIDGE_GROK_MODEL` (model id, default the CLI's).
"""
from __future__ import annotations

import json
import os
import queue
import shlex
import subprocess
import threading
import time
import uuid
from typing import Iterable, Iterator

from bridge.drivers.base import AGENT_PROTOCOL, FINAL_SCHEMA, DriverEvent

OUTPUT_FORMAT = "streaming-messages-json"
MAX_TURNS = 60

ALLOW_RULES = [
    "Read", "Grep",
    "Edit(./**)", "Write(./**)",
    "Bash(python *)", "Bash(python3 *)", "Bash(py *)", "Bash(pytest*)",
    "Bash(git status*)", "Bash(git diff*)", "Bash(git log*)", "Bash(git show*)",
]
DENY_RULES = ["Bash(git push*)", "Bash(rm -rf*)", "Bash(curl*)", "Bash(Invoke-WebRequest*)"]

# Grok tool name -> (normalized tool, verb, input key holding the target)
_TOOLS = {
    "write": ("Write", "Writing", "file_path"),
    "search_replace": ("Edit", "Editing", "file_path"),
    "edit": ("Edit", "Editing", "file_path"),
    "read_file": ("Read", "Reading", "target_file"),
    "list_dir": ("List", "Listing", "target_directory"),
    "grep": ("Grep", "Searching for", "pattern"),
    "run_terminal_command": ("Bash", "Running:", "command"),
    "todo_write": ("Plan", "Updating the plan", None),
}
_FILE_TOOLS = {"Write", "Edit", "Read"}
_STATUSES = ("done", "question", "blocked")
_FILLER = {"placeholder", "", "tbd", "todo", "n/a", "none", "working", "-", "..."}


def _first_line(text: str, limit: int = 160) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line if len(line) <= limit else line[: limit - 1] + "\u2026"
    return ""


def _rel(path: str | None, cwd: str | None) -> str | None:
    if not path:
        return None
    p = str(path).replace("\\", "/")
    if cwd:
        base = str(cwd).replace("\\", "/").rstrip("/")
        fold = (lambda s: s.lower()) if (os.name == "nt" or base[1:2] == ":") else (lambda s: s)
        if fold(p.rstrip("/")) == fold(base):
            return "."
        if fold(p).startswith(fold(base) + "/"):
            return p[len(base) + 1:]
    return p[2:] if p.startswith("./") else p


def describe_tool(name: str, args: dict | None, cwd: str | None = None) -> DriverEvent:
    """One tool_use block -> an 'update' event with a short human line."""
    args = args if isinstance(args, dict) else {}
    tool, verb, key = _TOOLS.get(name, (name, None, None))
    target = args.get(key) if key else None
    if tool == "Bash":
        text = f"Running: {_first_line(str(target or ''), 100)}".rstrip()
        return DriverEvent("update", text=text, tool=tool, raw={"name": name, "input": args})
    if key in ("file_path", "target_file", "target_directory"):
        rel = _rel(target, cwd)
        file = rel if tool in _FILE_TOOLS else None
        text = f"{verb} {rel or '.'}"
        return DriverEvent("update", text=text, tool=tool, file=file, raw={"name": name, "input": args})
    if tool == "Grep":
        return DriverEvent("update", text=f"Searching for {_first_line(str(target or ''), 80)}", tool=tool,
                           raw={"name": name, "input": args})
    if verb:
        return DriverEvent("update", text=verb, tool=tool, raw={"name": name, "input": args})
    return DriverEvent("update", text=f"Using {name}", tool=name, raw={"name": name, "input": args})


def _json_objects(text: str) -> list:
    """All top-level JSON objects embedded in text (code fences and prose tolerated), in order."""
    dec, out, i = json.JSONDecoder(), [], 0
    while True:
        i = text.find("{", i)
        if i < 0:
            return out
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        out.append(obj)
        i = end


def normalize_final(obj) -> dict | None:
    """Validate a FINAL_SCHEMA answer; returns a clean dict or None."""
    if not isinstance(obj, dict) or obj.get("status") not in _STATUSES:
        return None
    summary = obj.get("summary")
    if not isinstance(summary, str):
        return None
    final = {"status": obj["status"], "summary": summary.strip()}
    if obj["status"] == "question":
        q = obj.get("question")
        if not isinstance(q, str) or not q.strip():
            return None
        final["question"] = q.strip()
        opts = obj.get("options")
        final["options"] = [str(o).strip() for o in opts if str(o).strip()][:4] if isinstance(opts, list) else []
        final["for"] = str(obj.get("for") or "team").strip() or "team"
    return final


def parse_final_text(text: str) -> dict | None:
    """Last valid FINAL_SCHEMA object found in free text, or None."""
    for obj in reversed(_json_objects(text or "")):
        final = normalize_final(obj)
        if final:
            return final
    return None


def _text_update(text: str) -> DriverEvent | None:
    # With --json-schema Grok writes every interim message as schema JSON; show its summary.
    # Interim messages sometimes carry a filler summary ("placeholder"); those are skipped.
    objs = _json_objects(text) if text.lstrip().startswith("{") else []
    if objs and isinstance(objs[0], dict) and isinstance(objs[0].get("summary"), str):
        line = _first_line(objs[0]["summary"])
        if line.strip(" .").lower() in _FILLER or len(line) < 4:
            return None
    else:
        line = _first_line(text)
    return DriverEvent("update", text=line) if line else None


class GrokStreamParser:
    """Pure parser for `--output-format streaming-messages-json`. Feed lines, then call finish().

    Guarantees exactly one terminal event ('final' or 'error') across feed()+finish().
    """

    def __init__(self, cwd: str | None = None, session_id: str | None = None):
        self.cwd = cwd
        self.session_id = session_id
        self.done = False
        self._pending: DriverEvent | None = None  # last assistant text, dropped if it turns out to be the answer

    def _flush(self) -> list[DriverEvent]:
        ev, self._pending = self._pending, None
        return [ev] if ev else []

    def feed(self, line: str) -> list[DriverEvent]:
        if self.done:
            return []
        line = line.strip()
        if not line:
            return []
        try:
            msg = json.loads(line)
        except ValueError:
            return []  # stray non-JSON output (warnings) is ignored
        if not isinstance(msg, dict):
            return []
        if msg.get("session_id"):
            self.session_id = msg["session_id"]
        kind = msg.get("type")
        if kind == "assistant":
            if msg.get("parent_tool_use_id"):
                return []
            out: list[DriverEvent] = []
            content = (msg.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text":
                    ev = _text_update(block.get("text") or "")
                    if ev:
                        out += self._flush()
                        self._pending = ev
                elif block.get("type") == "tool_use":
                    out += self._flush()
                    out.append(describe_tool(block.get("name") or "tool", block.get("input"), self.cwd))
            return out
        if kind == "result":
            self.done = True
            ev = self._result(msg)
            if ev.kind == "final":
                self._pending = None  # that text was the answer itself
                return [ev]
            return self._flush() + [ev]
        if kind == "error":
            self.done = True
            return self._flush() + [DriverEvent("error", text=f"Grok Build error: {_first_line(str(msg.get('message') or msg.get('error') or line), 300)}",
                                                session_id=self.session_id, raw=msg)]
        return []

    def _result(self, msg: dict) -> DriverEvent:
        cost = msg.get("total_cost_usd")
        cost = float(cost) if isinstance(cost, (int, float)) and cost > 0 else None
        final = normalize_final(msg.get("structured_output"))
        if final is None and not msg.get("is_error"):
            final = parse_final_text(msg.get("result") or "")
        if final is None:
            errors = msg.get("errors") or []
            reason = "; ".join(str(e) for e in errors) if errors else (msg.get("subtype") or "no structured answer")
            return DriverEvent("error", text=f"Grok Build ended without a valid final answer ({_first_line(reason, 300)})",
                               session_id=self.session_id, cost_usd=cost, raw=msg)
        return DriverEvent("final", text=final["summary"], final=final, session_id=self.session_id,
                           cost_usd=cost, raw=msg)

    def finish(self, returncode: int | None = 0, stderr: str = "", timed_out: bool = False,
               timeout: float | None = None) -> list[DriverEvent]:
        if self.done:
            return []
        self.done = True
        out = self._flush()
        if timed_out:
            text = f"Grok Build timed out after {timeout:.0f} s and was stopped" if timeout else "Grok Build timed out"
        else:
            tail = _first_line("\n".join(l for l in (stderr or "").splitlines()
                                         if l.strip() and not l.lower().startswith(("warning:", "hooks loaded")))[-600:]
                               or "", 300)
            text = f"Grok Build exited with code {returncode} before a final answer" + (f": {tail}" if tail else "")
        out.append(DriverEvent("error", text=text, session_id=self.session_id))
        return out


def parse_lines(lines: Iterable[str], cwd: str | None = None, returncode: int = 0, stderr: str = "") -> list[DriverEvent]:
    """Parse a whole recorded stream (pure; used by tests)."""
    p = GrokStreamParser(cwd)
    out: list[DriverEvent] = []
    for line in lines:
        out += p.feed(line)
    return out + p.finish(returncode, stderr)


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=15)
        else:
            import signal
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


class GrokBuildDriver:
    kind = "grok-build"
    name = "Grok Build"
    live = True

    def __init__(self, cmd: str | list[str] | None = None, model: str | None = None,
                 extra_allow: list[str] | None = None, max_turns: int = MAX_TURNS):
        cmd = cmd if cmd is not None else os.environ.get("BRIDGE_GROK_CMD") or "grok"
        if isinstance(cmd, str):
            cmd = [cmd] if os.path.exists(cmd) else shlex.split(cmd, posix=os.name != "nt")
        self.cmd = list(cmd)
        self.model = model if model is not None else (os.environ.get("BRIDGE_GROK_MODEL") or None)
        env_allow = [r.strip() for r in os.environ.get("BRIDGE_GROK_ALLOW", "").split(";") if r.strip()]
        self.allow = ALLOW_RULES + env_allow + list(extra_allow or [])
        self.max_turns = max_turns
        self._procs: set[subprocess.Popen] = set()
        self._procs_lock = threading.Lock()

    def cancel(self) -> None:
        """Stop every running Grok Build process (and its children) at once, e.g. on a cancel from the board."""
        with self._procs_lock:
            procs = list(self._procs)
        for proc in procs:
            _kill_tree(proc)

    # -- Driver protocol ---------------------------------------------------------------------------------

    def available(self) -> tuple[bool, str]:
        try:
            p = subprocess.run(self.cmd + ["--version"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=30, stdin=subprocess.DEVNULL)
        except FileNotFoundError:
            return False, f"Grok Build CLI not found ({self.cmd[0]}); install it or set BRIDGE_GROK_CMD"
        except (OSError, subprocess.SubprocessError) as e:
            return False, f"Grok Build CLI could not run: {e}"
        out = (p.stdout or p.stderr or "").strip()
        if p.returncode != 0:
            return False, f"`grok --version` exited {p.returncode}: {_first_line(out)}"
        return True, _first_line(out) or "grok"

    def start(self, prompt: str, cwd: str, timeout: float) -> Iterator[DriverEvent]:
        sid = str(uuid.uuid4())
        return self._run(self.build_args(cwd, ["-s", sid]), prompt, cwd, timeout, sid)

    def resume(self, session_id: str, message: str, cwd: str, timeout: float) -> Iterator[DriverEvent]:
        return self._run(self.build_args(cwd, ["-r", session_id]), message, cwd, timeout, session_id)

    # -- internals ---------------------------------------------------------------------------------------

    def build_args(self, cwd: str, session_args: list[str]) -> list[str]:
        args = self.cmd + ["-p", "--output-format", OUTPUT_FORMAT,
                           "--json-schema", json.dumps(FINAL_SCHEMA, separators=(",", ":")),
                           "--rules", AGENT_PROTOCOL, "--cwd", cwd,
                           "--sandbox", "workspace", "--permission-mode", "dontAsk"]
        for rule in self.allow:
            args += ["--allow", rule]
        for rule in DENY_RULES:
            args += ["--deny", rule]
        args += ["--no-memory", "--disable-web-search", "--no-subagents", "--max-turns", str(self.max_turns)]
        if self.model:
            args += ["-m", self.model]
        return args + session_args

    def _run(self, args: list[str], prompt: str, cwd: str, timeout: float, session_id: str) -> Iterator[DriverEvent]:
        parser = GrokStreamParser(cwd, session_id)
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                    bufsize=1, **kwargs)
        except (OSError, ValueError) as e:
            yield DriverEvent("error", text=f"Could not start Grok Build: {e}", session_id=session_id)
            return
        with self._procs_lock:
            self._procs.add(proc)

        stderr_lines: list[str] = []
        lines: "queue.Queue[str | None]" = queue.Queue()

        def pump_stdin():
            try:
                proc.stdin.write(prompt)
                proc.stdin.close()
            except (OSError, ValueError):
                pass

        def drain(stream, sink):
            try:
                for ln in stream:
                    sink(ln)
            except (OSError, ValueError):
                pass

        threading.Thread(target=pump_stdin, daemon=True).start()
        threading.Thread(target=drain, args=(proc.stderr, lambda l: stderr_lines.append(l) if len(stderr_lines) < 2000 else None),
                         daemon=True).start()
        reader = threading.Thread(target=lambda: (drain(proc.stdout, lines.put), lines.put(None)), daemon=True)
        reader.start()

        deadline = time.monotonic() + timeout
        timed_out = False
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    _kill_tree(proc)
                    break
                try:
                    line = lines.get(timeout=min(remaining, 0.5))
                except queue.Empty:
                    continue
                if line is None:
                    break
                for ev in parser.feed(line):
                    yield ev
                if parser.done:
                    break
            if parser.done:
                # Answer received; let the CLI flush and exit, but never wait past the deadline.
                try:
                    proc.wait(timeout=max(0.1, min(15.0, deadline - time.monotonic())))
                except subprocess.TimeoutExpired:
                    _kill_tree(proc)
                return
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                _kill_tree(proc)
            reader.join(timeout=2)
            for ev in parser.finish(proc.returncode, "".join(stderr_lines), timed_out=timed_out, timeout=timeout):
                yield ev
        finally:
            _kill_tree(proc)
            with self._procs_lock:
                self._procs.discard(proc)
