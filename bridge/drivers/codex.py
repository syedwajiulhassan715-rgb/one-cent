"""Codex driver: runs the installed OpenAI Codex CLI (`codex exec`) headless and yields normalized DriverEvents.

Command lines (one session turn each; the prompt always goes to stdin via the `-` argument):

    codex exec --json --output-schema <schema file> --sandbox workspace-write
               -c approval_policy="never" -c sandbox_workspace_write.network_access=false
               -C <cwd> [-m MODEL] -
    codex exec resume --json --output-schema <schema file> -c sandbox_mode="workspace-write"
               -c approval_policy="never" -c sandbox_workspace_write.network_access=false
               [-m MODEL] <session id> -           (run with the process cwd set to <cwd>)

`codex exec resume` has no `--sandbox` or `-C` option, so the sandbox is set with `-c sandbox_mode=...` and the
working folder is the process cwd. Never `danger-full-access`, never `--dangerously-bypass-...`.
`approval_policy="never"`: nobody can approve anything in a headless run; without it Codex 0.175 warns that it
rejects approval requests anyway. The sandbox (writes limited to the working folder, no network) is the boundary.

Output (`--json`, JSONL, Codex 0.175): `thread.started` {thread_id} -> `turn.started` -> `item.started` /
`item.completed` {item: {id, type, ...}} -> `turn.completed` {usage} | `turn.failed` {error}; `error` {message}
may come before `turn.failed`. Item types: agent_message {text}, reasoning, command_execution {command,
aggregated_output, exit_code, status}, file_change {changes: [{path, kind: add|update|delete}]}, mcp_tool_call
{server, tool}, web_search {query}, todo_list, error {message}. The final answer is the text of the last
agent_message, which `--output-schema` forces to FINAL_SCHEMA JSON. Codex reports token usage, not money:
cost_usd is always None (usage is kept in `raw`).

Structured output: OpenAI strict schemas require every property in `required`, so `codex_schema()` turns the
optional FINAL_SCHEMA fields into required nullable ones (the model writes null for them) and drops keywords
strict mode refuses (maxItems). The rule set is also written into the first prompt (AGENT_PROTOCOL), because
`codex exec` has no system-prompt option.

Env: `BRIDGE_CODEX_CMD` (CLI command, default `codex`), `BRIDGE_CODEX_MODEL` (model id, default the CLI's).
On Windows an npm `codex.cmd` shim is resolved to `node .../@openai/codex/bin/codex.js`, so arguments never pass
through cmd.exe quoting.
"""
from __future__ import annotations

import copy
import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Iterable, Iterator

from bridge.drivers.base import AGENT_PROTOCOL, FINAL_SCHEMA, DriverEvent
from bridge.drivers.grok_build import _first_line, _json_objects, _kill_tree, _rel, normalize_final, parse_final_text

_FILLER = {"placeholder", "", "tbd", "todo", "n/a", "none", "working", "-", "..."}
_CHANGE = {"add": ("Write", "Writing"), "update": ("Edit", "Editing"), "delete": ("Delete", "Deleting")}
# PowerShell / cmd wrappers Codex puts around shell commands on Windows; the inner command is what people read.
_WRAPPED = re.compile(r"""^\s*"?[^"]*?(?:powershell|pwsh|cmd|bash|sh)(?:\.exe)?"?\s+(?:-NoProfile\s+)?(?:-Command|/c|-lc|-c)\s+(.*)$""",
                      re.IGNORECASE | re.DOTALL)


def codex_schema(schema: dict | None = None) -> dict:
    """FINAL_SCHEMA in the shape OpenAI strict structured output accepts."""
    s = copy.deepcopy(schema or FINAL_SCHEMA)
    required = set(s.get("required") or [])
    for key, prop in s.get("properties", {}).items():
        prop.pop("maxItems", None)
        if key not in required:
            t = prop.get("type")
            prop["type"] = [t, "null"] if isinstance(t, str) else list(t or []) + ["null"]
    s["required"] = list(s.get("properties", {}))
    s["additionalProperties"] = False
    return s


def _unwrap_command(cmd: str) -> str:
    m = _WRAPPED.match(cmd or "")
    inner = m.group(1).strip() if m else (cmd or "").strip()
    if len(inner) >= 2 and inner[0] == inner[-1] and inner[0] in "'\"":
        inner = inner[1:-1]
    return inner


def describe_item(item: dict, cwd: str | None = None) -> list[DriverEvent]:
    """One started/completed tool-like item -> 'update' events with short human lines."""
    kind = item.get("type")
    raw = {"item": item}
    if kind == "command_execution":
        text = f"Running: {_first_line(_unwrap_command(str(item.get('command') or '')), 100)}".rstrip()
        return [DriverEvent("update", text=text, tool="Bash", raw=raw)]
    if kind == "file_change":
        out = []
        for ch in item.get("changes") or []:
            if not isinstance(ch, dict):
                continue
            tool, verb = _CHANGE.get(ch.get("kind"), ("Edit", "Changing"))
            rel = _rel(ch.get("path"), cwd)
            out.append(DriverEvent("update", text=f"{verb} {rel or '.'}", tool=tool, file=rel, raw=raw))
        return out
    if kind == "mcp_tool_call":
        name = ".".join(str(x) for x in (item.get("server"), item.get("tool")) if x) or "a tool"
        return [DriverEvent("update", text=f"Using {name}", tool=str(item.get("tool") or "mcp"), raw=raw)]
    if kind == "web_search":
        return [DriverEvent("update", text=f"Searching the web for {_first_line(str(item.get('query') or ''), 80)}".rstrip(),
                            tool="WebSearch", raw=raw)]
    if kind == "todo_list":
        return [DriverEvent("update", text="Updating the plan", tool="Plan", raw=raw)]
    return []


def _message_update(text: str) -> DriverEvent | None:
    objs = _json_objects(text) if text.lstrip().startswith("{") else []
    if objs and isinstance(objs[0], dict) and isinstance(objs[0].get("summary"), str):
        line = _first_line(objs[0]["summary"])
        if line.strip(" .").lower() in _FILLER or len(line) < 4:
            return None
    else:
        line = _first_line(text)
    return DriverEvent("update", text=line) if line else None


def _error_text(err) -> str:
    """Codex nests the API error as a JSON string inside `message`; dig out the readable part."""
    if isinstance(err, dict):
        err = err.get("message") or err.get("error") or json.dumps(err)
    text = str(err or "")
    for _ in range(3):
        try:
            obj = json.loads(text)
        except ValueError:
            break
        if isinstance(obj, dict):
            inner = obj.get("error", obj.get("message"))
            if isinstance(inner, dict):
                inner = inner.get("message") or json.dumps(inner)
            if not inner:
                break
            text = str(inner)
        else:
            break
    return text


class CodexStreamParser:
    """Pure parser for `codex exec --json`. Feed lines, then call finish().

    Guarantees exactly one terminal event ('final' or 'error') across feed()+finish().
    """

    def __init__(self, cwd: str | None = None, session_id: str | None = None):
        self.cwd = cwd
        self.session_id = session_id
        self.done = False
        self.usage: dict | None = None
        self._last_message: str | None = None
        self._last_error: str | None = None
        self._pending: DriverEvent | None = None  # last agent message, dropped if it turns out to be the answer
        self._seen: set[str] = set()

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
            return []
        if not isinstance(msg, dict):
            return []
        kind = msg.get("type")
        if kind == "thread.started":
            if msg.get("thread_id"):
                self.session_id = msg["thread_id"]
            return []
        if kind in ("item.started", "item.updated", "item.completed"):
            return self._item(kind, msg.get("item"))
        if kind == "turn.completed":
            self.done = True
            self.usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else None
            final = parse_final_text(self._last_message or "")
            if final is None:
                out = self._flush()
                reason = _first_line(self._last_message or "", 200) or "no final message"
                return out + [DriverEvent("error", text=f"Codex ended without a valid final answer ({reason})",
                                          session_id=self.session_id, raw=msg)]
            self._pending = None  # that message was the answer itself
            return [DriverEvent("final", text=final["summary"], final=final, session_id=self.session_id,
                                cost_usd=None, raw=msg)]
        if kind == "turn.failed":
            self.done = True
            reason = _error_text(msg.get("error")) or self._last_error or "turn failed"
            return self._flush() + [DriverEvent("error", text=f"Codex error: {_first_line(reason, 300)}",
                                                session_id=self.session_id, raw=msg)]
        if kind == "error":
            # Not always fatal (Codex also reports retries this way); turn.failed or the exit decides.
            self._last_error = _error_text(msg.get("message") or msg)
            return []
        return []

    def _item(self, kind: str, item) -> list[DriverEvent]:
        if not isinstance(item, dict):
            return []
        itype, iid = item.get("type"), str(item.get("id") or "")
        if itype == "agent_message":
            if kind != "item.completed":
                return []
            text = item.get("text") or ""
            self._last_message = text
            ev = _message_update(text)
            if not ev:
                return []
            out = self._flush()
            self._pending = ev
            return out
        if itype == "error":
            if kind != "item.completed":
                return []
            text = _first_line(_error_text(item.get("message")), 200)
            return self._flush() + ([DriverEvent("update", text=f"Warning: {text}", raw={"item": item})] if text else [])
        if itype in ("reasoning",) or kind == "item.updated":
            return []
        # tool-like items: report once, when first seen
        if iid and iid in self._seen:
            return []
        if iid:
            self._seen.add(iid)
        evs = describe_item(item, self.cwd)
        return self._flush() + evs if evs else []

    def finish(self, returncode: int | None = 0, stderr: str = "", timed_out: bool = False,
               timeout: float | None = None) -> list[DriverEvent]:
        if self.done:
            return []
        self.done = True
        out = self._flush()
        if timed_out:
            text = f"Codex timed out after {timeout:.0f} s and was stopped" if timeout else "Codex timed out"
        else:
            lines = [l for l in (stderr or "").splitlines()
                     if l.strip() and not l.lstrip().startswith(("WARNING", "- ", "warning:"))]
            tail = _first_line(self._last_error or (lines[-1] if lines else ""), 300)
            text = f"Codex exited with code {returncode} before a final answer" + (f": {tail}" if tail else "")
        out.append(DriverEvent("error", text=text, session_id=self.session_id))
        return out


def parse_lines(lines: Iterable[str], cwd: str | None = None, returncode: int = 0, stderr: str = "") -> list[DriverEvent]:
    """Parse a whole recorded stream (pure; used by tests)."""
    p = CodexStreamParser(cwd)
    out: list[DriverEvent] = []
    for line in lines:
        out += p.feed(line)
    return out + p.finish(returncode, stderr)


def resolve_cmd(cmd: list[str]) -> list[str]:
    """Make a bare `codex` runnable by CreateProcess: npm .cmd shims become `node <codex.js>`."""
    if len(cmd) != 1 or os.name != "nt":
        return cmd
    found = cmd[0] if os.path.exists(cmd[0]) else shutil.which(cmd[0])
    if not found:
        return cmd
    if found.lower().endswith((".cmd", ".bat")):
        base = os.path.dirname(found)
        js = os.path.join(base, "node_modules", "@openai", "codex", "bin", "codex.js")
        node = os.path.join(base, "node.exe")
        node = node if os.path.exists(node) else shutil.which("node")
        if os.path.exists(js) and node:
            return [node, js]
    return [found]


class CodexDriver:
    kind = "codex"
    name = "Codex"
    live = True

    def __init__(self, cmd: str | list[str] | None = None, model: str | None = None):
        cmd = cmd if cmd is not None else os.environ.get("BRIDGE_CODEX_CMD") or "codex"
        if isinstance(cmd, str):
            cmd = [cmd] if os.path.exists(cmd) else shlex.split(cmd, posix=os.name != "nt")
        self.cmd = resolve_cmd(list(cmd))
        self.model = model if model is not None else (os.environ.get("BRIDGE_CODEX_MODEL") or None)

    # -- Driver protocol ---------------------------------------------------------------------------------

    def available(self) -> tuple[bool, str]:
        try:
            p = subprocess.run(self.cmd + ["--version"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=30, stdin=subprocess.DEVNULL)
        except FileNotFoundError:
            return False, f"Codex CLI not found ({self.cmd[0]}); install it or set BRIDGE_CODEX_CMD"
        except (OSError, subprocess.SubprocessError) as e:
            return False, f"Codex CLI could not run: {e}"
        out = (p.stdout or p.stderr or "").strip()
        if p.returncode != 0:
            return False, f"`codex --version` exited {p.returncode}: {_first_line(out)}"
        return True, _first_line(out) or "codex"

    def start(self, prompt: str, cwd: str, timeout: float) -> Iterator[DriverEvent]:
        text = f"{AGENT_PROTOCOL}\n\n{prompt}"
        return self._run(lambda schema: self.build_args(cwd, schema), text, cwd, timeout, None)

    def resume(self, session_id: str, message: str, cwd: str, timeout: float) -> Iterator[DriverEvent]:
        return self._run(lambda schema: self.build_args(cwd, schema, resume=session_id), message, cwd, timeout,
                         session_id)

    # -- internals ---------------------------------------------------------------------------------------

    def build_args(self, cwd: str, schema_path: str, resume: str | None = None) -> list[str]:
        common = ["--json", "--output-schema", schema_path,
                  "-c", 'approval_policy="never"', "-c", "sandbox_workspace_write.network_access=false"]
        if self.model:
            common += ["-m", self.model]
        if resume:
            return self.cmd + ["exec", "resume"] + common + ["-c", 'sandbox_mode="workspace-write"', resume, "-"]
        return self.cmd + ["exec"] + common + ["--sandbox", "workspace-write", "-C", cwd, "-"]

    def _run(self, make_args, prompt: str, cwd: str, timeout: float, session_id: str | None) -> Iterator[DriverEvent]:
        parser = CodexStreamParser(cwd, session_id)
        fd, schema_path = tempfile.mkstemp(prefix="codex_schema_", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(codex_schema(), f)
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(make_args(schema_path), cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                    bufsize=1, **kwargs)
        except (OSError, ValueError) as e:
            _unlink(schema_path)
            yield DriverEvent("error", text=f"Could not start Codex: {e}", session_id=session_id)
            return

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
            _unlink(schema_path)


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass
