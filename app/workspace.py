"""The shared project workspace: tasks, owners, presence and file-level coordination.

Everything here is server-side state shared by every browser session. Task status for the coding
workflow is derived from the real run in app.project; nothing is animated or simulated.
Coordination is file-level only: two tasks that write the same protected file cannot run at once.
It does not detect semantic conflicts.
"""
import copy
import time

from .project import ActionError, DEFAULTS, PROTECTED

PROJECT_ID = "prj-checkout"
PRICING_FILE = "shop/pricing.py"
PRESENCE_TTL = 8.0  # seconds without a heartbeat before a session counts as gone

# Named demo identities. They are labels for the demo, not authenticated accounts.
MEMBERS = [
    {"id": "maya", "name": "Maya Okafor", "role": "pm", "title": "Project manager"},
    {"id": "jonas", "name": "Jonas Weber", "role": "developer", "title": "Developer"},
    {"id": "lena", "name": "Lena Hofer", "role": "developer", "title": "Developer"},
    {"id": "clara", "name": "Clara Brandt", "role": "client", "title": "Client · shop owner"},
]
TEAM = ("pm", "developer")
KINDS = {
    "agent": "Coding agent",   # the real supported workflow: a checkout pricing change on shop/pricing.py
    "human": "Human only",     # tracked work with no automated execution
}
STATUSES = ("up_next", "in_progress", "needs_input", "done")
RUN_STATUS = {
    "requested": ("up_next", None),
    "assigned": ("in_progress", None), "testing": ("in_progress", None), "repairing": ("in_progress", None),
    "awaiting_answer": ("needs_input", "team"), "awaiting_decision": ("needs_input", "client"),
    "verified": ("needs_input", "pm"),
    "accepted": ("done", None), "closed": ("done", None),
    "failed": ("needs_input", "retry"), "stopped": ("needs_input", "retry"), "held": ("needs_input", "retry"),
}
HOLDS_FILE = ("assigned", "testing", "repairing", "awaiting_answer", "awaiting_decision", "verified")


class Conflict(ActionError):
    """Raised when a task would write a file another active task is writing."""

    def __init__(self, detail):
        super().__init__(409, detail["reason"])
        self.detail = detail


class Workspace:
    def __init__(self, project, clock=time.time, presence_ttl=PRESENCE_TTL):
        self.project, self.clock, self.presence_ttl = project, clock, presence_ttl
        self.lock = project.lock  # one lock for run and task state, so starts are atomic
        self.members = {m["id"]: m for m in MEMBERS}
        self.reset()

    def reset(self):
        with self.lock:
            self.tasks, self.order, self.feed = {}, [], []
            self.writers = {}   # file path -> task id of the active writer
            self.queue = []     # task ids waiting for a file, first in first out
            self.sessions = getattr(self, "sessions", {})
            self.counter = 0

    # ------------------------------------------------------------ identities
    def member(self, member_id):
        member = self.members.get(member_id)
        if not member:
            raise ActionError(403, "Choose a demo identity first.")
        return member

    def _team(self, member_id, what):
        member = self.member(member_id)
        if member["role"] not in TEAM:
            raise ActionError(403, f"Only the project team can {what}.")
        return member

    def heartbeat(self, session, member_id, view=""):
        member = self.member(member_id)
        if not session or len(session) > 64:
            raise ActionError(400, "Missing session id.")
        with self.lock:
            now = self.clock()
            known = self.sessions.get(session)
            self.sessions[session] = {"member": member["id"], "view": str(view)[:20], "last_seen": now,
                                      "since": known["since"] if known and known["member"] == member["id"] else now}

    def leave(self, session):
        with self.lock:
            self.sessions.pop(session, None)

    def presence(self):
        """Members with at least one session that sent a heartbeat inside the expiry window."""
        with self.lock:
            now = self.clock()
            for key in [k for k, s in self.sessions.items() if now - s["last_seen"] > self.presence_ttl]:
                del self.sessions[key]
            online = {}
            for s in self.sessions.values():
                entry = online.setdefault(s["member"], {"sessions": 0, "views": [], "since": s["since"]})
                entry["sessions"] += 1
                entry["since"] = min(entry["since"], s["since"])
                if s["view"] and s["view"] not in entry["views"]:
                    entry["views"].append(s["view"])
            return online

    # ------------------------------------------------------------------ tasks
    def _log(self, task, actor, text):
        entry = {"at": self.clock(), "task": task["id"] if task else None, "actor": actor, "text": text}
        self.feed.append(entry)
        del self.feed[:-60]
        if task:
            task["log"].append(entry)
            task["updated_at"] = entry["at"]

    def _task(self, task_id):
        task = self.tasks.get(task_id)
        if not task:
            raise ActionError(404, "Unknown task.")
        return task

    def create(self, by, title, description="", assignee=None, kind="human", request="", settings=None,
               notes="", origin="team"):
        creator = self.member(by)
        title = " ".join(str(title or "").split())[:90]
        if not title:
            raise ActionError(400, "Give the task a title.")
        if kind not in KINDS:
            raise ActionError(400, "Unsupported task type. Choose a human task or the checkout coding agent.")
        if origin == "team" and creator["role"] not in TEAM:
            raise ActionError(403, "Only the project team can create tasks here.")
        owner = self.member(assignee or by)
        if owner["role"] not in TEAM:
            raise ActionError(400, "Tasks are owned by a project team member.")
        settings = {k: (settings or {}).get(k, DEFAULTS[k]) for k in ("threshold", "balance", "fee")}
        if kind == "agent":
            request = " ".join(str(request or "").split())
            if not request or len(request) > 600:
                raise ActionError(400, "A coding task needs the client request it implements (up to 600 characters).")
            for name, value in settings.items():
                if type(value) is not int or not 0 <= value <= 10000 or (name == "threshold" and value < 1):
                    raise ActionError(400, f"{name} must be an amount up to €100.00.")
        with self.lock:
            self.counter += 1
            now = self.clock()
            task = {
                "id": f"T-{self.counter}", "project_id": PROJECT_ID, "title": title,
                "description": str(description or "").strip()[:600], "assignee": owner["id"], "kind": kind,
                "agent": "Checkout coding agent" if kind == "agent" else None,
                "status": "up_next", "waiting_on": None, "blocker": None,
                "target_files": [PRICING_FILE] if kind == "agent" else [], "writes": kind == "agent",
                "request": request if kind == "agent" else "", "settings": settings if kind == "agent" else None,
                "notes": str(notes or "").strip()[:600] if kind == "agent" else "",
                "run_id": None, "run_ids": [], "run_status": None, "trace": None, "latest": None, "question": None,
                "queued": None, "base_revision": None, "no_change": False, "declined": False, "created_by": creator["id"], "origin": origin,
                "created_at": now, "updated_at": now, "started_at": None, "finished_at": None, "outcome": None,
                "log": [],
            }
            self.tasks[task["id"]] = task
            self.order.append(task["id"])
            self._log(task, creator["name"], f"created {task['id']} “{title}” for {owner['name']}")
            return task["id"]

    def assign(self, by, task_id, assignee):
        actor = self._team(by, "assign tasks")
        owner = self.member(assignee)
        if owner["role"] not in TEAM:
            raise ActionError(400, "Tasks are owned by a project team member.")
        with self.lock:
            task = self._task(task_id)
            if task["status"] == "done":
                raise ActionError(409, "This task is already done.")
            task["assignee"] = owner["id"]
            self._log(task, actor["name"], f"assigned {task_id} to {owner['name']}")

    def move(self, by, task_id, status, note=""):
        """Human-only tasks are moved by people. Coding tasks follow their real run instead."""
        actor = self._team(by, "update tasks")
        with self.lock:
            task = self._task(task_id)
            if task["kind"] != "human":
                raise ActionError(409, "This task follows its agent run. Its status cannot be set by hand.")
            if status not in STATUSES:
                raise ActionError(400, "Unknown status.")
            now = self.clock()
            task.update(status=status, waiting_on="team" if status == "needs_input" else None,
                        blocker=" ".join(str(note).split())[:200] if status == "needs_input" else None)
            if status == "in_progress" and not task["started_at"]:
                task["started_at"] = now
            task["finished_at"] = now if status == "done" else None
            task["outcome"] = "Completed by " + actor["name"] if status == "done" else None
            self._log(task, actor["name"], f"moved {task_id} to {status.replace('_', ' ')}"
                      + (f": {task['blocker']}" if task["blocker"] else ""))

    # ----------------------------------------------------------- coordination
    def _conflict(self, task):
        for path in task["target_files"]:
            holder = self.tasks.get(self.writers.get(path))
            if holder and holder["id"] != task["id"]:
                owner = self.members[holder["assignee"]]
                return {
                    "task": task["id"], "file": path, "existing_task": holder["id"],
                    "existing_title": holder["title"], "existing_owner": owner["name"],
                    "existing_agent": holder["agent"], "existing_status": holder["status"],
                    "existing_run": holder["run_id"], "revision": self.project.revision,
                    "reason": (f"{holder['id']} is already changing {path} (accepted revision "
                               f"{self.project.revision}). Starting {task['id']} now would have two writers on the "
                               "same file, and one result would overwrite the other."),
                    "scope": "File-level check only. It does not judge whether the two changes agree in meaning.",
                }
        return None

    def start(self, by, task_id):
        """Start the coding agent on a task. The overlap check and the claim on the file are one atomic step."""
        actor = self._team(by, "start tasks")
        with self.lock:
            self._sync()
            task = self._task(task_id)
            if task["kind"] != "agent":
                raise ActionError(409, "Only coding tasks start an agent. Move a human task by hand.")
            if task["status"] == "done" or task["run_status"] in HOLDS_FILE:
                raise ActionError(409, f"{task_id} is already {task['status'].replace('_', ' ')}.")
            conflict = self._conflict(task)
            if conflict:
                self._log(task, "Server", f"blocked {task_id}: {conflict['existing_task']} is writing {conflict['file']}")
                raise Conflict(conflict)
            self._launch(task, actor["name"])

    def _launch(self, task, actor):
        project = self.project
        if project.verify is None or project.llm is None:
            # Same refusals the run itself would give; checked first so no file is claimed for nothing.
            raise ActionError(409, "The protected verifier is not installed yet, so the agent cannot run checks."
                              if project.verify is None else
                              "No model credentials are configured (XAI_API_KEY). No run was started.")
        run = project.run
        if not (run and run.get("task_id") == task["id"] and run["status"] == "requested"):
            project.submit_request(task["request"], task["settings"]["threshold"], task["settings"]["balance"],
                                   task["settings"]["fee"], notes=task["notes"], task_id=task["id"])
        project.run["task"] = self._brief(task)  # the model is handed this task, never a default request
        task["declined"] = False
        for path in task["target_files"]:
            self.writers[path] = task["id"]
        if task["id"] in self.queue:
            self.queue.remove(task["id"])
        now = self.clock()
        task.update(queued=None, started_at=task["started_at"] or now, base_revision=project.revision,
                    outcome=None, finished_at=None)
        self._log(task, actor, f"started the coding agent on {task['id']} (base revision {project.revision})")
        try:
            project.assign(project.run["id"])
        except ActionError:
            self._release(task)
            raise
        self._sync()

    @staticmethod
    def _brief(task):
        described = task["description"] if task["description"] and task["description"] != task["request"] else None
        return {"id": task["id"], "title": task["title"], "description": described,
                "origin": "client view" if task["origin"] == "client" else "team task",
                "queued_at_revision": (task["queued"] or {}).get("revision")}

    def close_no_change(self, by, task_id):
        """The project manager acknowledges a verified run that produced no source change. No revision is created."""
        actor = self.member(by)
        if actor["role"] != "pm":
            raise ActionError(403, "Only the project manager can close a task.")
        with self.lock:
            self._sync()
            task, run = self._task(task_id), self.project.run
            if not run or run.get("task_id") != task_id:
                raise ActionError(409, "This task has no current run to close.")
            self.project.close_no_change(run["id"], actor["name"])
            self._sync()

    def enqueue(self, by, task_id):
        actor = self._team(by, "queue tasks")
        with self.lock:
            self._sync()
            task = self._task(task_id)
            conflict = self._conflict(task)
            if not conflict:
                raise ActionError(409, "Nothing is blocking this task any more. Start it directly.")
            if task_id not in self.queue:
                self.queue.append(task_id)
            task["queued"] = {"behind": conflict["existing_task"], "file": conflict["file"], "at": self.clock(),
                              "revision": self.project.revision, "by": actor["id"]}
            self._log(task, actor["name"], f"queued {task_id} behind {conflict['existing_task']} "
                                           f"(waiting for {conflict['file']})")

    def cancel(self, by, task_id):
        actor = self._team(by, "cancel tasks")
        with self.lock:
            self._sync()
            task = self._task(task_id)
            if task["status"] == "done":
                raise ActionError(409, "This task is already done.")
            run = self.project.run
            if run and run.get("task_id") == task_id and run["status"] not in self.project.ENDED:
                self.project.cancel(run["id"], actor["name"])
            if task_id in self.queue:
                self.queue.remove(task_id)
            self._release(task)
            task.update(status="done", waiting_on=None, blocker=None, queued=None, question=None,
                        outcome="Cancelled by " + actor["name"] + ". Nothing was applied.",
                        finished_at=self.clock())
            self._log(task, actor["name"], f"cancelled {task_id}; nothing was applied")
            self._sync()

    def answer(self, by, task_id, question_id, text):
        actor = self._team(by, "answer engineering questions")
        with self.lock:
            task = self._task(task_id)
            run = self.project.run
            if not run or run.get("task_id") != task_id:
                raise ActionError(409, "This question is no longer open.")
            self.project.answer(run["id"], question_id, text, actor["name"])
            self._log(task, actor["name"], f"answered the agent on {task_id}: “{' '.join(str(text).split())[:120]}”")
            self._sync()

    def _release(self, task):
        for path, holder in list(self.writers.items()):
            if holder == task["id"]:
                del self.writers[path]

    # ------------------------------------------------------------------- sync
    def client_request(self, request, threshold, balance, fee):
        """A request from the client view becomes a task owned by the project manager.

        It never touches active work. While another coding task is active, or queued ahead, the request is kept
        as its own pending task. Only the client's own unstarted request is revised in place."""
        with self.lock:
            self._sync()
            project, run = self.project, self.project.run
            pm = next(m for m in MEMBERS if m["role"] == "pm")
            client = next(m for m in MEMBERS if m["role"] == "client")
            settings = {"threshold": threshold, "balance": balance, "fee": fee}
            title = "Client request: " + (request.strip() if len(request.strip()) <= 44 else request.strip()[:43].rstrip() + "…")
            busy = (run is not None and run["status"] in PROTECTED) or bool(self.writers) or bool(self.queue)
            if busy:
                task_id = self.create(client["id"], title, request, pm["id"], "agent", request, settings, origin="client")
                holder = self.tasks.get(next(iter(self.writers.values()), None)) or (self.tasks.get(self.queue[0]) if self.queue else None)
                behind = holder["id"] if holder else "the current work"
                self._log(self.tasks[task_id], "Server", f"kept {task_id} as a separate pending task; {behind} was not touched")
                project._notice("client", f"Your new request is saved as {task_id}. The team is still working on "
                                          f"{behind}, which was not changed.")
                return {"task_id": task_id, "run_id": None, "pending": True,
                        "message": f"Saved as {task_id}. The work already in progress ({behind}) was not changed."}
            previous = self.tasks.get(run.get("task_id")) if run and run["status"] == "requested" else None
            run_id = project.submit_request(request, threshold, balance, fee)
            if previous and previous["origin"] == "client" and previous["status"] == "up_next":
                previous.update(title=title, description=request.strip(), request=" ".join(request.split()), settings=settings)
                task_id = previous["id"]
                self._log(previous, client["name"], f"revised the unstarted request {task_id}")
            else:
                task_id = self.create(client["id"], title, request, pm["id"], "agent", request, settings, origin="client")
            project.run["task_id"] = task_id
            project.run["task"] = self._brief(self.tasks[task_id])
            self._sync()
            return {"task_id": task_id, "run_id": run_id, "pending": False, "message": "Request sent to the project team."}

    def active_task(self):
        with self.lock:
            self._sync()
            return self.tasks.get(next(iter(self.writers.values()), None))

    def _sync(self):
        """Derive task state from the real run, release finished claims and start the next queued task."""
        project, run, now = self.project, self.project.run, self.clock()
        for task in self.tasks.values():
            if task["kind"] != "agent" or task["status"] == "done":
                continue
            mine = run is not None and run.get("task_id") == task["id"]
            if mine:
                if run["id"] not in task["run_ids"]:
                    task["run_ids"].append(run["id"])
                previous = task["run_status"]
                status, waiting = RUN_STATUS[run["status"]]
                task.update(run_id=run["id"], run_status=run["status"], status=status, waiting_on=waiting,
                            trace=project.trace(run), question=copy.deepcopy(run["question"]), blocker=None)
                last = run["events"][-1]
                task["latest"] = {"at": last["at"], "actor": last["actor"], "name": last["name"], "ok": last["ok"]}
                if waiting == "retry":
                    task["blocker"] = run["error"] or run["message"] or "The client put the release on hold."
                    task["declined"] = bool(run.get("declined"))
                if task["trace"]["no_change"]:
                    task["no_change"] = True  # the staged source is byte-identical to the accepted revision
                if run["status"] != previous:
                    self._run_changed(task, run, now)
            elif task["run_status"] == "requested":
                task.update(run_status=None, run_id=None, status="up_next", waiting_on=None)  # unstarted; still startable
            elif task["run_status"] in HOLDS_FILE:
                # The run this task pointed at was replaced; it no longer owns anything.
                task.update(run_status="replaced", status="needs_input", waiting_on="retry", question=None,
                            blocker="Its run was replaced by a newer request. Start it again when the file is free.")
                self._log(task, "Server", f"{task['id']} lost its run to a newer request")
            if task["run_status"] not in HOLDS_FILE:
                self._release(task)
        while self.queue and not self.writers:
            task = self.tasks[self.queue[0]]
            queued = task["queued"] or {}
            moved = queued.get("revision") != project.revision
            self._log(task, "Server", f"revalidated {task['id']} against accepted revision {project.revision}"
                      + (f" (was {queued.get('revision')} when queued); the agent starts from the new code" if moved
                         else " (unchanged since it was queued)"))
            try:
                self._launch(task, "Queue")
            except ActionError as exc:
                self.queue.remove(task["id"]) if task["id"] in self.queue else None
                task.update(queued=None, status="needs_input", waiting_on="retry", blocker=exc.reason)
                self._log(task, "Server", f"could not start {task['id']}: {exc.reason}")

    def _run_changed(self, task, run, now):
        status = run["status"]
        text = {
            "awaiting_answer": "the agent asked the team: “{q}”",
            "awaiting_decision": "the agent found a conflict and needs the client's decision",
            "verified": "independent checks passed; waiting for project manager acceptance",
            "accepted": "accepted as revision {rev}; {file} released",
            "closed": "closed with no source change; revision {rev} kept; {file} released",
            "failed": "run failed; {file} released. {why}",
            "stopped": "run stopped; {file} released. {why}",
            "held": "client put the release on hold; {file} released",
        }.get(status)
        if status in self.project.ENDED:
            task["finished_at"] = now
        if status == "accepted":
            task["outcome"] = f"Accepted as revision {self.project.revision}"
        if status == "closed":
            task["no_change"] = True
            task["outcome"] = (f"Closed with no source change. The checks pass on accepted revision "
                               f"{self.project.revision}, which was kept.")
        if text:
            self._log(task, "Server" if status != "awaiting_answer" else task["agent"], f"{task['id']}: " + text.format(
                q=(run["question"] or {}).get("question", ""), rev=self.project.revision, file=PRICING_FILE,
                why=(run["error"] or run["message"] or "")[:160]))

    # ------------------------------------------------------------------- view
    def state(self):
        with self.lock:
            self._sync()
            project, run = self.project, self.project.run
            tasks = [copy.deepcopy(self.tasks[i]) for i in self.order]
            for task in tasks:
                task["queue_position"] = self.queue.index(task["id"]) + 1 if task["id"] in self.queue else None
            return {
                "project": {"id": PROJECT_ID, "name": "Checkout loyalty credit", "client": "Synthetic shop",
                            "request": project.request or None, "revision": project.revision,
                            "accepted_hash": project.public_state()["accepted_hash"][:8]},
                "members": MEMBERS, "online": self.presence(), "tasks": tasks, "kinds": KINDS,
                "writers": dict(self.writers), "queue": list(self.queue), "feed": list(self.feed[-25:]),
                "engine": {"model": getattr(project.llm, "label", None),
                           "live": bool(getattr(project.llm, "live", False)),
                           "verifier": project.verifier_label,
                           "pricing_configured": bool(getattr(project.llm, "pricing", None))},
                "current_run": run and {"id": run["id"], "task_id": run.get("task_id"), "status": run["status"],
                                        "waiting_since": run.get("waiting_since")},
                "defaults": {k: DEFAULTS[k] for k in ("threshold", "balance", "fee")},
                "now": self.clock(),
            }
