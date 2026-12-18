"""The bridge loop: register, heartbeat, poll for work, run the agent in a worktree, report back.

Flow per task (docs/HUB_CONTRACT.md, "Bridge API" and "Bridge client"):
  claimed -> agent_update* -> [question -> (answer from /work) -> resume -> agent_update*]* -> done | failed
"""
from __future__ import annotations

import argparse
import os
import queue
import socket
import sys
import threading
import time
from typing import Callable, Iterator

from bridge import protocol, worktree
from bridge.client import BridgeAuthError, BridgeClient, BridgeError, BridgeUnknownAgent
from bridge.drivers import DriverNotFound, get_driver, kinds, short_name
from bridge.drivers.base import DriverEvent

MAX_QUESTIONS = 5
POST_INTERVAL = 0.5        # at most two event posts per second
BATCH_MAX = 5              # agent_update events kept per post when the agent is chatty
TIMEOUT_GRACE = 30.0       # the runner's own guard on top of the driver's timeout
CANCEL_WAIT = 10.0         # how long a cancel waits for the driver to stop before the worktree is cleaned up


def _default_log(msg: str) -> None:
    print(f"[bridge {time.strftime('%H:%M:%S')}] {msg}", flush=True)


class _Cancelled(Exception):
    pass


class EventSender:
    """Posts BridgeEvents for one task; batches agent_update and keeps posts at or below 2 per second."""

    def __init__(self, client: BridgeClient, agent_id: str, task_id: str, log: Callable[[str], None],
                 interval: float = POST_INTERVAL, reregister: Callable[[], bool] | None = None):
        self.client, self.agent_id, self.task_id, self.log = client, agent_id, task_id, log
        self.interval = interval
        self.reregister = reregister
        self.pending: list[dict] = []
        self.last_post = 0.0
        self.posts = 0

    def update(self, event: dict) -> None:
        self.pending.append(event)
        if len(self.pending) > BATCH_MAX:
            self.pending = self.pending[-BATCH_MAX:]

    def tick(self) -> None:
        if self.pending and time.monotonic() - self.last_post >= self.interval:
            self._post([], wait=False)

    def send(self, event: dict) -> None:
        """Send event now (after any pending updates), waiting just enough to respect the rate."""
        self._post([event], wait=True)

    def _post(self, extra: list[dict], wait: bool) -> None:
        events = self.pending + extra
        if not events:
            return
        gap = self.interval - (time.monotonic() - self.last_post)
        if gap > 0:
            if not wait:
                return
            time.sleep(gap)
        self.pending = []
        self.last_post = time.monotonic()
        self.posts += 1
        try:
            try:
                self.client.events(self.agent_id, self.task_id, events)
            except BridgeUnknownAgent:
                if not (self.reregister and self.reregister()):
                    raise
                self.client.events(self.agent_id, self.task_id, events)
        except BridgeAuthError:
            raise
        except BridgeError as exc:
            self.log(f"could not report {', '.join(e['type'] for e in events)} for {self.task_id}: {exc}")


class Runner:
    def __init__(self, client: BridgeClient, driver, *, agent_id: str, owner: str, repo: str,
                 host: str | None = None, timeout: float = 900.0, poll_wait: float = 20.0,
                 heartbeat_interval: float = 5.0, max_questions: int = MAX_QUESTIONS,
                 post_interval: float = POST_INTERVAL, keep_worktrees: bool = False,
                 log: Callable[[str], None] | None = None):
        self.client = client
        self.driver = driver
        self.agent_id = agent_id
        self.owner = owner
        self.repo = repo
        self.host = host or socket.gethostname()
        self.timeout = float(timeout)
        self.poll_wait = poll_wait
        self.heartbeat_interval = heartbeat_interval
        self.max_questions = max_questions
        self.post_interval = post_interval
        self.keep_worktrees = keep_worktrees
        self.log = log or _default_log

        self._stop = threading.Event()
        self._lock = threading.Condition()
        self._tasks: "queue.Queue[dict]" = queue.Queue()
        self._queued_ids: set[str] = set()
        self._answers: list[dict] = []
        self._active: str | None = None
        self._transcript: protocol.Transcript | None = None
        self._cancel = threading.Event()
        self._threads: list[threading.Thread] = []
        self.fatal: str | None = None
        self.completed: list[tuple[str, str]] = []   # (task_id, "done" | "failed" | "cancelled")
        self.register_max_delay = 10.0
        self._reg_lock = threading.Lock()
        self._last_register = 0.0
        self.reregistrations = 0
        self.cancel_wait = CANCEL_WAIT
        self._driver_running = False   # True while a driver thread is (still) alive for the active run

    # ---- lifecycle -------------------------------------------------------------------------------------------

    def summary(self) -> str:
        live = "live" if self.driver.live else "not live (offline fake)"
        server = getattr(self.client, "server", "?")
        return (f"agent {self.agent_id} | person {self.owner} | kind {self.driver.kind} ({self.driver.name}) | "
                f"{live} | repo {self.repo} | server {server}")

    def _register_once(self, retries: int | None = None) -> dict:
        res = self.client.register(self.agent_id, self.owner, self.driver.kind, self.driver.name, self.host,
                                   bool(self.driver.live), retries=retries)
        self._last_register = time.monotonic()
        return res

    def register(self) -> dict:
        """Register, retrying with backoff (at most register_max_delay s apart) until it works or we stop.

        A rejected token (403) is fatal. Any other failure (server down, starting up) is retried; the reason
        is logged once each time it changes.
        """
        delay = min(1.0, self.register_max_delay)
        last_reason = None
        while True:
            try:
                res = self._register_once(retries=0)
                break
            except BridgeAuthError:
                raise
            except BridgeError as exc:
                if self._stop.is_set():
                    raise
                reason = str(exc)
                if reason != last_reason:
                    self.log(f"cannot register yet: {reason}; retrying (every {self.register_max_delay:.0f} s at most)")
                    last_reason = reason
                if self._stop.wait(delay):
                    raise BridgeError("stopped before the bridge could register") from None
                delay = min(delay * 2, self.register_max_delay)
        live = "live" if self.driver.live else "NOT live (offline fake)"
        self.log(f"registered {self.agent_id} ({self.driver.name}, {live}) for {self.owner} on {self.host}")
        return res

    def _reregister(self) -> bool:
        """The server answered 404 for this agent (it restarted): register again. True when registered."""
        with self._reg_lock:
            if time.monotonic() - self._last_register < 2.0:
                return True   # another thread just did it
            try:
                self._register_once()
            except BridgeAuthError as exc:
                self._fail_fatal(str(exc))
                return False
            except BridgeError as exc:
                self.log(f"server forgot this agent; registering again failed: {exc}")
                return False
            self.reregistrations += 1
            self.log("server forgot this agent; registered again")
            return True

    def start_background(self) -> None:
        for target, name in ((self._heartbeat_loop, "heartbeat"), (self._poll_loop, "poll")):
            t = threading.Thread(target=target, name=f"bridge-{name}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        self._cancel.set()
        with self._lock:
            self._lock.notify_all()

    def run(self, once: bool = False) -> int:
        """Register, then serve tasks until stopped (or after one task with once=True). Returns an exit code."""
        self.log(self.summary())
        try:
            try:
                self.register()
            except BridgeAuthError:
                raise
            except BridgeError:
                if self._stop.is_set():
                    return 3 if self.fatal else 0
                raise
            self.start_background()
            self.log(f"waiting for tasks assigned to {self.agent_id} (repo {self.repo})")
            while not self._stop.is_set():
                try:
                    brief = self._tasks.get(timeout=0.2)
                except queue.Empty:
                    continue
                tid = str(brief.get("task_id"))
                with self._lock:
                    if tid not in self._queued_ids:   # cancelled while it waited in the queue
                        continue
                    self._queued_ids.discard(tid)
                self.handle_task(brief)
                if once:
                    break
        except KeyboardInterrupt:
            self.log("stopping (Ctrl+C)")
        finally:
            self.stop()
            for t in self._threads:
                t.join(timeout=1.0)
        if self.fatal:
            self.log(self.fatal)
            return 3
        return 0

    # ---- background threads ----------------------------------------------------------------------------------

    def _heartbeat_loop(self) -> None:
        failures = 0
        while not self._stop.wait(self.heartbeat_interval):
            try:
                self.client.heartbeat(self.agent_id)
                if failures:
                    self.log("heartbeat back")
                failures = 0
            except BridgeAuthError as exc:
                self._fail_fatal(str(exc))
                return
            except BridgeUnknownAgent:
                if self._stop.is_set():
                    return
                self._reregister()
            except BridgeError as exc:
                if self._stop.is_set():
                    return
                failures += 1
                if failures in (1, 5) or failures % 20 == 0:
                    self.log(f"heartbeat failed ({failures}x): {exc}")

    def _poll_loop(self) -> None:
        delay = 1.0
        while not self._stop.is_set():
            try:
                work = self.client.work(self.agent_id, wait=self.poll_wait)
                delay = 1.0
            except BridgeAuthError as exc:
                self._fail_fatal(str(exc))
                return
            except BridgeUnknownAgent:
                if self._stop.is_set():
                    return
                if self._reregister():
                    delay = 1.0
                    continue
                self._stop.wait(delay)
                delay = min(delay * 2, 10.0)
                continue
            except BridgeError as exc:
                if self._stop.is_set():
                    return
                self.log(f"polling for work failed: {exc}; retrying in {delay:.0f} s")
                self._stop.wait(delay)
                delay = min(delay * 2, 30.0)
                continue
            self._accept_work(work)

    def _accept_work(self, work: dict) -> None:
        with self._lock:
            for tid in work.get("cancel") or []:
                if tid == self._active:
                    self.log(f"{tid} was cancelled from the board")
                    self._cancel.set()
                elif tid in self._queued_ids:
                    self._queued_ids.discard(tid)
                    self.log(f"{tid} was cancelled before it started")
            for ans in work.get("answers") or []:
                if str(ans.get("task_id")) == self._active:
                    self._answers.append(ans)
                else:
                    self.log(f"ignoring an answer for {ans.get('task_id')}, which is not running here")
            task = work.get("task")
            if task and task.get("task_id"):
                tid = str(task["task_id"])
                # a cancelled run that is still stopping may be restarted (e.g. after a reseed); it gets its own run
                if tid not in self._queued_ids and (tid != self._active or self._cancel.is_set()):
                    self._queued_ids.add(tid)
                    self._tasks.put(task)
            self._lock.notify_all()

    def _fail_fatal(self, message: str) -> None:
        self.fatal = message
        self.log(message)
        self.stop()

    # ---- one task --------------------------------------------------------------------------------------------

    def handle_task(self, brief: dict) -> str:
        tid = str(brief.get("task_id"))
        with self._lock:
            self._active = tid
            self._answers = [a for a in self._answers if str(a.get("task_id")) == tid]
            self._cancel.clear()
        self._transcript = protocol.Transcript()
        sender = EventSender(self.client, self.agent_id, tid, self.log, self.post_interval,
                             reregister=self._reregister)
        started = time.monotonic()
        wt = None
        outcome = "failed"
        run_id = worktree.new_run_id()
        self._driver_running = False
        self.log(f"task {tid}: {brief.get('title', '')}")
        try:
            sender.send(protocol.claimed(f"{self.driver.name} on {self.host} claimed the task"))
            wt = worktree.create(self.repo, tid, run_id)
            self.log(f"worktree {wt.path} on branch {wt.branch}")
            outcome = self._work(brief, tid, wt, sender, started)
        except _Cancelled:
            outcome = "cancelled"
            self.log(f"task {tid} cancelled; stopped the agent")
        except KeyboardInterrupt:
            self._safe_send(sender, self._failed(f"the bridge on {self.host} was stopped during the task"))
            outcome = "failed"
            raise
        except BridgeAuthError as exc:
            self._fail_fatal(str(exc))
            outcome = "failed"
        except (worktree.WorktreeError, BridgeError, OSError) as exc:
            self.log(f"task {tid} failed: {exc}")
            self._safe_send(sender, self._failed(str(exc)))
            outcome = "failed"
        except Exception as exc:  # a crash must still leave the board in a sane state
            self.log(f"task {tid} crashed: {type(exc).__name__}: {exc}")
            self._safe_send(sender, self._failed(f"bridge error: {type(exc).__name__}: {exc}"))
            outcome = "failed"
        finally:
            if wt is not None and self._driver_running:
                # never pull the folder out from under an agent that did not stop; the next run uses its own
                self.log(f"the agent for {tid} did not stop within {self.cancel_wait:.0f} s; keeping {wt.path}")
            elif wt is not None and not self.keep_worktrees:
                try:
                    worktree.cleanup(wt)
                except Exception as exc:
                    self.log(f"could not remove {wt.path}: {exc}")
            with self._lock:
                self._active = None
                self._answers = []
            self.completed.append((tid, outcome))
        self.log(f"task {tid} {outcome}")
        return outcome

    def _failed(self, error: str) -> dict:
        return protocol.failed(error, self._transcript)

    def _safe_send(self, sender: EventSender, event: dict) -> None:
        try:
            sender.send(event)
        except BridgeError as exc:
            self.log(f"could not report {event['type']}: {exc}")

    def _work(self, brief: dict, tid: str, wt, sender: EventSender, started: float) -> str:
        prompt = protocol.build_prompt(brief)
        assignee = brief.get("assignee") or self.owner
        cost: float | None = None
        rounds = 0
        session_id: str | None = None
        run: Callable[[], Iterator[DriverEvent]] = lambda: self.driver.start(prompt, wt.path, self.timeout)

        while True:
            kind, ev = self._drive(run, sender)
            if kind == "error":
                sender.send(self._failed(ev.text or "the agent stopped with an error"))
                return "failed"
            if ev.cost_usd is not None:
                cost = (cost or 0.0) + float(ev.cost_usd)
            session_id = ev.session_id or session_id
            final = ev.final or {}
            status = str(final.get("status") or "")
            summary = str(final.get("summary") or "")

            if status == "question":
                rounds += 1
                if rounds > self.max_questions:
                    sender.send(self._failed(
                        f"the agent asked more than {self.max_questions} questions; stopping. Last: "
                        f"{final.get('question') or summary}"))
                    return "failed"
                if not session_id:
                    sender.send(self._failed("the agent asked a question but gave no session to resume"))
                    return "failed"
                qid = protocol.new_question_id()
                qev = protocol.question(final, qid, assignee)
                sender.send(qev)
                self._transcript.asked(qid, qev["data"]["question"], qev["data"]["options"], qev["data"]["for"])
                self.log(f"question {qid} for {qev['data']['for']}: {qev['data']['question']}")
                answer = self._wait_answer(tid, qid)
                text = str(answer.get("text") or "").strip()
                by = answer.get("by")
                self._transcript.answered(qid, text, by)
                self.log(f"answer from {by or 'the team'}: {protocol.short(text, 120)}")
                sender.send(protocol.agent_update(f"Resuming with the answer from {by or 'the team'}",
                                                  tool="resume"))
                message = protocol.build_resume(text, by)
                sid = session_id
                run = lambda: self.driver.resume(sid, message, wt.path, self.timeout)
                continue

            if status == "done":
                result = worktree.finish(wt, f"{tid}: {brief.get('title', '').strip()}\n\n"
                                             f"{summary}\n\nAgent: {self.agent_id} ({self.driver.name})")
                duration = round(time.monotonic() - started, 1)
                sender.send(protocol.done(summary, result.diff, result.files, wt.branch, result.commit,
                                          round(cost, 4) if cost is not None else None, duration,
                                          self._transcript))
                self.log(f"done: {len(result.files)} file(s) changed on {wt.branch}"
                         + (f" ({result.commit[:8]})" if result.commit else " (no changes)"))
                return "done"

            # blocked, or a final answer that does not follow the schema
            reason = summary or f"the agent finished with status {status or 'missing'}"
            sender.send(self._failed(f"Blocked: {reason}" if status == "blocked" else reason))
            return "failed"

    def _drive(self, make_run: Callable[[], Iterator[DriverEvent]],
               sender: EventSender) -> tuple[str, DriverEvent]:
        """Run one driver call in a worker thread; forward updates; return ('final'|'error', event)."""
        events: "queue.Queue[DriverEvent | None]" = queue.Queue()
        stop_worker = threading.Event()

        def worker() -> None:
            try:
                gen = make_run()
                for ev in gen:
                    events.put(ev)
                    if stop_worker.is_set():
                        try:
                            gen.close()
                        except Exception:
                            pass
                        break
            except Exception as exc:
                events.put(DriverEvent(kind="error", text=f"driver crashed: {type(exc).__name__}: {exc}"))
            finally:
                events.put(None)

        thread = threading.Thread(target=worker, name="bridge-driver", daemon=True)
        self._driver_running = True
        thread.start()
        deadline = time.monotonic() + self.timeout + TIMEOUT_GRACE
        try:
            while True:
                if self._cancel.is_set():
                    raise _Cancelled()
                if time.monotonic() > deadline:
                    return "error", DriverEvent(kind="error", text=f"timed out after {self.timeout:.0f} s")
                try:
                    ev = events.get(timeout=0.1)
                except queue.Empty:
                    sender.tick()
                    continue
                if ev is None:
                    return "error", DriverEvent(kind="error", text="the agent ended without a final answer")
                if ev.kind == "update":
                    if self._transcript is not None:
                        self._transcript.add(ev.text, ev.tool, ev.file)
                    sender.update(protocol.agent_update(ev.text, ev.tool, ev.file))
                    sender.tick()
                elif ev.kind in ("final", "error"):
                    sender.tick()
                    return ev.kind, ev
        finally:
            stop_worker.set()
            if thread.is_alive():
                cancel = getattr(self.driver, "cancel", None)
                if callable(cancel):
                    try:
                        cancel()
                    except Exception:
                        pass
                # bounded wait so cleanup never races a driver that is still writing into the worktree
                thread.join(timeout=self.cancel_wait)
            self._driver_running = thread.is_alive()

    def _wait_answer(self, tid: str, qid: str) -> dict:
        with self._lock:
            while True:
                if self._cancel.is_set():
                    raise _Cancelled()
                for i, ans in enumerate(self._answers):
                    if str(ans.get("task_id")) == tid and (not ans.get("question_id") or ans.get("question_id") == qid):
                        return self._answers.pop(i)
                self._lock.wait(timeout=0.5)


# ---- CLI ---------------------------------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m bridge",
                                description="Connect a coding agent on this laptop to the shared One Cent project.")
    p.add_argument("--server", required=True, help="hub URL, e.g. http://192.168.1.20:8000")
    p.add_argument("--token", default=None, help="bridge token (or env ONE_CENT_BRIDGE_TOKEN)")
    p.add_argument("--as", dest="person", required=True, help="your person id, e.g. jonas")
    p.add_argument("--agent", required=True, choices=kinds(), help="which agent CLI to run")
    p.add_argument("--repo", required=True, help="git repository the agent works in (via worktrees)")
    p.add_argument("--agent-id", default=None, help="defaults to <claude|grok|fake>-<person>")
    p.add_argument("--host", default=None, help="laptop name shown on the board (default: hostname)")
    p.add_argument("--timeout", type=float, default=900.0, help="seconds per agent run (default 900)")
    p.add_argument("--poll-wait", type=float, default=20.0, help=argparse.SUPPRESS)
    p.add_argument("--keep-worktrees", action="store_true", help="keep .bridge-work/<task> after a task")
    p.add_argument("--once", action="store_true", help="exit after one task")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    token = args.token or os.environ.get("ONE_CENT_BRIDGE_TOKEN", "")
    if not token:
        print("bridge: no token. Pass --token or set ONE_CENT_BRIDGE_TOKEN (the server prints "
              "'Bridge token: ...' at start).", file=sys.stderr)
        return 2
    try:
        driver = get_driver(args.agent)
    except DriverNotFound as exc:
        print(f"bridge: {exc}", file=sys.stderr)
        return 2
    ok, reason = driver.available()
    if not ok:
        print(f"bridge: {driver.name} is not available: {reason}", file=sys.stderr)
        return 2
    try:
        repo = worktree.repo_root(args.repo)
    except worktree.WorktreeError as exc:
        print(f"bridge: {exc}", file=sys.stderr)
        return 2
    agent_id = args.agent_id or f"{short_name(args.agent)}-{args.person}"
    _default_log(f"{driver.name}: {reason}")
    client = BridgeClient(args.server, token)
    runner = Runner(client, driver, agent_id=agent_id, owner=args.person, repo=repo, host=args.host,
                    timeout=args.timeout, poll_wait=args.poll_wait, keep_worktrees=args.keep_worktrees)
    try:
        return runner.run(once=args.once)
    except BridgeAuthError as exc:
        print(f"bridge: {exc}", file=sys.stderr)
        return 3
    except BridgeError as exc:
        print(f"bridge: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()
