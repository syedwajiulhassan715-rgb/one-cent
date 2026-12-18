"""The shared project workspace: tasks, owners, presence and file-level coordination.

Everything here is server-side state shared by every browser session. Task status for the coding
workflow is derived from the real run in app.project; nothing is animated or simulated.
Coordination is file-level only: two tasks that write the same protected file cannot run at once.
It does not detect semantic conflicts.
"""
import copy
import json
import time

from .content_agent import CONTENT_FILE, PROTECTED as CONTENT_HOLDS
from .content_validate import content_hash
from .money import fmt
from .project import ActionError, DEFAULTS, PROTECTED

PROJECT_ID = "prj-checkout"
PRICING_FILE = "shop/pricing.py"
PRESENCE_TTL = 8.0  # seconds without a heartbeat before a session counts as gone

# Named demo identities. They are labels for the demo, not authenticated accounts.
MEMBERS = [
    {"id": "maya", "name": "Maya Okafor", "role": "pm", "title": "Project manager"},
    {"id": "jonas", "name": "Jonas Weber", "role": "developer", "title": "Developer"},
    {"id": "lena", "name": "Lena Hofer", "role": "developer", "title": "Developer"},
    {"id": "sara", "name": "Sara Ilic", "role": "developer", "title": "Developer"},
    {"id": "clara", "name": "Clara Brandt", "role": "client", "title": "Client · shop owner"},
]
TEAM = ("pm", "developer")
CHECKOUT_OWNER = "sara"  # default owner of tasks created from client requests; falls back to the PM if absent
KINDS = {
    "agent": "Coding agent",   # the real supported workflow: a checkout pricing change on shop/pricing.py
    "content": "Content agent",  # a second, independent lane: delivery wording in shop/delivery.json
    "human": "Human only",     # tracked work with no automated execution
}
AGENT_KINDS = ("agent", "content")
AGENT_NAME = {"agent": "Checkout coding agent", "content": "Delivery content agent"}
LANE = {"agent": "pricing", "content": "content"}  # one lane per protected file
TARGET = {"agent": PRICING_FILE, "content": CONTENT_FILE}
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
CONTENT_ENDED = ("accepted", "failed", "stopped")


class Conflict(ActionError):
    """Raised when a task would write a file another active task is writing."""

    def __init__(self, detail):
        super().__init__(409, detail["reason"])
        self.detail = detail


class Workspace:
    def __init__(self, project, clock=time.time, presence_ttl=PRESENCE_TTL, content=None):
        self.project, self.clock, self.presence_ttl = project, clock, presence_ttl
        self.content = content  # the content lane, or None when this workspace runs the pricing lane only
        self.lock = project.lock  # one lock for run and task state, so starts are atomic
        self.members = {m["id"]: m for m in MEMBERS}
        self.checkout_owner = CHECKOUT_OWNER  # configurable: the hub pairs this person with the checkout agent
        self.reset()

    def reset(self):
        with self.lock:
            self.tasks, self.order, self.feed = {}, [], []
            self.writers = {}   # file path -> task id of the active writer
            self.queue = []     # task ids waiting for a file, first in first out
            self.sessions = getattr(self, "sessions", {})
            self.counter = 0
            if self.content is not None:
                self.content.reset()  # delivery wording starts again from the shop's file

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
        if kind not in KINDS or (kind == "content" and self.content is None):
            raise ActionError(400, "Unsupported task type. Choose a human task, the checkout coding agent or the "
                                   "delivery content agent.")
        if origin == "team" and creator["role"] not in TEAM:
            raise ActionError(403, "Only the project team can create tasks here.")
        owner = self.member(assignee or by)
        if owner["role"] not in TEAM:
            raise ActionError(400, "Tasks are owned by a project team member.")
        settings = {k: (settings or {}).get(k, DEFAULTS[k]) for k in ("threshold", "balance", "fee")}
        automated = kind in AGENT_KINDS
        if automated:
            request = " ".join(str(request or "").split())
            if not request or len(request) > 600:
                raise ActionError(400, "An agent task needs the request it implements (up to 600 characters).")
        if kind == "agent":
            for name, value in settings.items():
                if type(value) is not int or not 0 <= value <= 10000 or (name == "threshold" and value < 1):
                    raise ActionError(400, f"{name} must be an amount up to €100.00.")
        with self.lock:
            self.counter += 1
            now = self.clock()
            task = {
                "id": f"T-{self.counter}", "project_id": PROJECT_ID, "title": title,
                "description": str(description or "").strip()[:600], "assignee": owner["id"], "kind": kind,
                "agent": AGENT_NAME.get(kind), "lane": LANE.get(kind),
                "status": "up_next", "waiting_on": None, "waiting_for": None, "blocker": None,
                "target_files": [TARGET[kind]] if automated else [], "writes": automated,
                "request": request if automated else "", "settings": settings if kind == "agent" else None,
                "notes": str(notes or "").strip()[:600] if automated else "",
                "run_id": None, "run_ids": [], "run_status": None, "trace": None, "latest": None, "question": None,
                "review": None,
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
            run = self.project.run
            if task["kind"] == "agent" and run and run.get("task_id") == task_id and run.get("task"):
                run["task"]["assignee"] = owner["id"]  # the agent's questions now default to the new owner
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
    def _revision(self, path):
        """Accepted revision of one protected file. Pricing and delivery wording are counted separately."""
        return self.content.content_revision if path == CONTENT_FILE and self.content else self.project.revision

    def _conflict(self, task):
        for path in task["target_files"]:
            holder = self.tasks.get(self.writers.get(path))
            if holder and holder["id"] != task["id"]:
                owner, revision = self.members[holder["assignee"]], self._revision(path)
                return {
                    "task": task["id"], "file": path, "existing_task": holder["id"],
                    "existing_title": holder["title"], "existing_owner": owner["name"],
                    "existing_agent": holder["agent"], "existing_status": holder["status"],
                    "existing_run": holder["run_id"], "revision": revision,
                    "reason": (f"{holder['id']} is already changing {path} (accepted revision "
                               f"{revision}). Starting {task['id']} now would have two writers on the "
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
            if task["kind"] not in AGENT_KINDS:
                raise ActionError(409, "Only coding tasks start an agent. Move a human task by hand.")
            if task["status"] == "done" or task["run_status"] in HOLDS_FILE:
                raise ActionError(409, f"{task_id} is already {task['status'].replace('_', ' ')}.")
            conflict = self._conflict(task)
            if conflict:
                self._log(task, "Server", f"blocked {task_id}: {conflict['existing_task']} is writing {conflict['file']}")
                raise Conflict(conflict)
            self._launch(task, actor["name"])

    def _launch(self, task, actor):
        if task["kind"] == "content":
            return self._launch_content(task, actor)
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

    def _launch_content(self, task, actor):
        """Start the content agent. Its run, model client and revision counter are separate from the pricing lane."""
        lane = self.content
        if lane is None:
            raise ActionError(409, "The content agent is not available on this server. No run was started.")
        revision = lane.content_revision
        # The lane refuses first (no model, or protected work of its own), so no file is claimed for nothing.
        lane.start({"id": task["id"], "title": task["title"], "description": task["description"],
                    "request": task["request"], "notes": task["notes"]})
        self.writers[CONTENT_FILE] = task["id"]
        if task["id"] in self.queue:
            self.queue.remove(task["id"])
        task.update(queued=None, started_at=task["started_at"] or self.clock(), base_revision=revision,
                    outcome=None, finished_at=None, declined=False, review=None)
        self._log(task, actor, f"started the content agent on {task['id']} (delivery wording revision {revision})")
        self._sync()

    def accept_content(self, by, task_id, run_id, candidate_hash):
        """The project manager accepts reviewed delivery wording. Bound to this task, this run and this candidate."""
        actor = self.member(by)
        if actor["role"] != "pm":
            raise ActionError(403, "Only the project manager can accept a change.")
        with self.lock:
            self._sync()
            task, lane = self._task(task_id), self.content
            run = lane.run if lane else None
            if task["kind"] != "content":
                raise ActionError(409, "This task is not a delivery wording task. Accept pricing changes in the "
                                       "checkout task view.")
            if not run or run.get("task_id") != task_id or run["id"] != run_id:
                raise ActionError(409, "Stale: this review belongs to an earlier run of the task. Nothing was changed.")
            try:
                revision = lane.accept(run_id, candidate_hash, actor["name"])
            finally:
                self._sync()  # a failed recheck ends the run; the task must show that at once
            return revision

    @staticmethod
    def _brief(task):
        described = task["description"] if task["description"] and task["description"] != task["request"] else None
        return {"id": task["id"], "title": task["title"], "description": described,
                "origin": "client view" if task["origin"] == "client" else "team task", "assignee": task["assignee"],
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
            if task["kind"] != "agent":
                raise ActionError(409, "Only a checkout coding task can be closed without a source change.")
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
                              "revision": self._revision(conflict["file"]), "by": actor["id"]}
            self._log(task, actor["name"], f"queued {task_id} behind {conflict['existing_task']} "
                                           f"(waiting for {conflict['file']})")

    def cancel(self, by, task_id):
        actor = self._team(by, "cancel tasks")
        with self.lock:
            self._sync()
            task = self._task(task_id)
            if task["status"] == "done":
                raise ActionError(409, "This task is already done.")
            if task["kind"] == "content":
                run = self.content.run if self.content else None
                if run and run.get("task_id") == task_id and run["status"] not in CONTENT_ENDED:
                    self.content.cancel(run["id"], actor["name"])
            else:
                run = self.project.run
                if run and run.get("task_id") == task_id and run["status"] not in self.project.ENDED:
                    self.project.cancel(run["id"], actor["name"])
            if task_id in self.queue:
                self.queue.remove(task_id)
            self._release(task)
            task.update(status="done", waiting_on=None, waiting_for=None, blocker=None, queued=None, question=None,
                        outcome="Cancelled by " + actor["name"] + ". Nothing was applied.",
                        finished_at=self.clock())
            self._log(task, actor["name"], f"cancelled {task_id}; nothing was applied")
            self._sync()

    def answer(self, by, task_id, question_id, text):
        """Any team member may answer, whoever the question was addressed to. The answer records who gave it."""
        actor = self._team(by, "answer engineering questions")
        with self.lock:
            task = self._task(task_id)
            run = self.project.run
            if not run or run.get("task_id") != task_id:
                raise ActionError(409, "This question is no longer open.")
            asked = (run.get("question") or {}).get("for")
            self.project.answer(run["id"], question_id, text, actor["name"], actor["id"])
            addressed = self.members.get(asked)
            note = f" (asked {addressed['name']})" if addressed and addressed["id"] != actor["id"] else ""
            self._log(task, actor["name"], f"answered the agent on {task_id}{note}: "
                                           f"“{' '.join(str(text).split())[:120]}”")
            self._sync()

    def _release(self, task):
        for path, holder in list(self.writers.items()):
            if holder == task["id"]:
                del self.writers[path]

    # ------------------------------------------------------------------- sync
    def client_request_owner(self):
        """Who owns a task created from a client request: CHECKOUT_OWNER when that member is on the team (the
        person paired with the checkout agent), otherwise the project manager as before."""
        owner = self.members.get(self.checkout_owner)
        if owner and owner["role"] in TEAM:
            return owner
        return next(m for m in self.members.values() if m["role"] == "pm")

    def client_request(self, request, threshold, balance, fee):
        """A request from the client view becomes a task owned by the checkout agent's owner (Sara when she is a
        team member, otherwise the project manager).

        It never touches active work. While another coding task is active, or queued ahead, the request is kept
        as its own pending task. Only the client's own unstarted request is revised in place."""
        with self.lock:
            self._sync()
            project, run = self.project, self.project.run
            owner = self.client_request_owner()
            client = next(m for m in MEMBERS if m["role"] == "client")
            settings = {"threshold": threshold, "balance": balance, "fee": fee}
            title = "Client request: " + (request.strip() if len(request.strip()) <= 44 else request.strip()[:43].rstrip() + "…")
            # Only work on the pricing file can hold a pricing request back. Delivery wording is a separate file.
            waiting = [i for i in self.queue if PRICING_FILE in self.tasks[i]["target_files"]]
            busy = (run is not None and run["status"] in PROTECTED) or PRICING_FILE in self.writers or bool(waiting)
            if busy:
                task_id = self.create(client["id"], title, request, owner["id"], "agent", request, settings, origin="client")
                holder = self.tasks.get(self.writers.get(PRICING_FILE)) or (self.tasks.get(waiting[0]) if waiting else None)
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
                task_id = self.create(client["id"], title, request, owner["id"], "agent", request, settings, origin="client")
            project.run["task_id"] = task_id
            project.run["task"] = self._brief(self.tasks[task_id])
            self._sync()
            return {"task_id": task_id, "run_id": run_id, "pending": False, "message": "Request sent to the project team."}

    def active_task(self):
        with self.lock:
            self._sync()
            return self.tasks.get(next(iter(self.writers.values()), None))

    def _sync(self):
        """Derive task state from the real runs, release finished claims and start the next queued task."""
        project, now = self.project, self.clock()
        for task in self.tasks.values():
            if task["kind"] not in AGENT_KINDS or task["status"] == "done":
                continue
            content = task["kind"] == "content"
            run = (self.content.run if self.content else None) if content else project.run
            mine = run is not None and run.get("task_id") == task["id"]
            if mine:
                if run["id"] not in task["run_ids"]:
                    task["run_ids"].append(run["id"])
                previous = task["run_status"]
                asked_before = (task["question"] or {}).get("id")
                status, waiting = RUN_STATUS[run["status"]]
                question = None if content else copy.deepcopy(run["question"])
                task.update(run_id=run["id"], run_status=run["status"], status=status, waiting_on=waiting,
                            waiting_for=question.get("for") if question and waiting == "team" else None,
                            trace=self._content_trace(run) if content else project.trace(run),
                            question=question, blocker=None)
                if question and run["status"] == "awaiting_answer" and question["id"] != asked_before:
                    self._log_question(task, question)  # every new question, also one right after an answer
                if content and run["status"] != "accepted":
                    task["review"] = self._review(run)  # kept as reviewed once the run is accepted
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
                task.update(run_status="replaced", status="needs_input", waiting_on="retry", waiting_for=None, question=None,
                            blocker="Its run was replaced by a newer request. Start it again when the file is free.")
                self._log(task, "Server", f"{task['id']} lost its run to a newer request")
            if task["run_status"] not in HOLDS_FILE:
                self._release(task)
        # Each file has its own queue order: the first waiting task whose file is free starts next.
        ready = True
        while ready:
            ready = next((self.tasks[i] for i in self.queue if not self._conflict(self.tasks[i])), None)
            if not ready:
                break
            task, queued = ready, ready["queued"] or {}
            revision = self._revision(task["target_files"][0])
            moved = queued.get("revision") != revision
            self._log(task, "Server", f"revalidated {task['id']} against accepted revision {revision}"
                      + (f" (was {queued.get('revision')} when queued); the agent starts from the new "
                         f"{'wording' if task['kind'] == 'content' else 'code'}" if moved
                         else " (unchanged since it was queued)"))
            try:
                self._launch(task, "Queue")
            except ActionError as exc:
                self.queue.remove(task["id"]) if task["id"] in self.queue else None
                task.update(queued=None, status="needs_input", waiting_on="retry", blocker=exc.reason)
                self._log(task, "Server", f"could not start {task['id']}: {exc.reason}")

    def _content_hash(self):
        try:
            return content_hash(self.content.accepted_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None  # shown as unavailable

    def delivery(self):
        """The delivery wording the customer sees: the ACCEPTED texts only, never a staged or unverified candidate.
        Placeholders are filled here from the settings the checkout prices with, so the model never supplies an
        amount. Returns None when the content lane is off."""
        lane = self.content
        if lane is None:
            return None
        with self.lock:
            settings = self.project.settings
            amounts = {"{threshold}": fmt(settings["threshold"]), "{fee}": fmt(settings["fee"])}
            view = {"revision": lane.content_revision, "hash": self._content_hash(), "file": CONTENT_FILE,
                    "texts": None}
            try:
                entries = json.loads(lane.accepted_path.read_text(encoding="utf-8"))["entries"]
                texts = {}
                for key, text in entries.items():
                    for name, amount in amounts.items():
                        text = text.replace(name, amount)
                    texts[key] = text
                view["texts"] = texts
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass  # unreadable wording is shown as unavailable, never guessed
            return view

    def protected_work(self):
        """Name of a task or run, in either lane, that a reset would silently destroy. None when a reset is safe."""
        with self.lock:
            active = self.active_task()
            if active:
                return active["id"]
            crun = self.content.run if self.content else None
            if crun and crun["status"] in CONTENT_HOLDS:
                return f"Content run {crun['id']}"
            return None

    def _content_trace(self, run):
        """The content lane's trace in the shape the task views expect. It has no client or team waits."""
        return {"waiting_client_seconds": 0.0, "waiting_team_seconds": 0.0, "agent_declared_no_change": False,
                **self.content.trace(run)}

    def _review(self, run):
        """What the project manager reviews: the staged wording next to the accepted wording, entry by entry.
        Staged text is review material only. It is never what the checkout shows."""
        candidate, validation = run["candidate"], run["validation"] or {}
        if not candidate:
            return None
        changes = []
        try:
            before = json.loads(self.content.accepted_path.read_text(encoding="utf-8"))["entries"]
            after = json.loads(candidate["text"])["entries"]
            changes = [{"key": str(key), "before": before.get(key), "after": after.get(key)}
                       for key in sorted(set(before) | set(after), key=str)
                       if before.get(key) != after.get(key)]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # the unified diff below is still shown
        checked = validation.get("hash") == candidate["hash"]
        return {"run_id": run["id"], "candidate_hash": candidate["hash"], "diff": candidate["diff"],
                "rationale": run["rationale"], "changes": changes,
                # The check result is shown only when it is for exactly this candidate.
                "validation": {"passed": validation.get("passed") is True if checked else None,
                               "failures": list(validation.get("failures") or []) if checked else []},
                "base_revision": run["base_revision"]}

    def _run_changed(self, task, run, now):
        status, content = run["status"], task["kind"] == "content"
        path = task["target_files"][0]
        text = {  # a question is logged by _log_question, once per question
            "awaiting_decision": "the agent found a conflict and needs the client's decision",
            "verified": ("content check passed (structure and rules, not meaning); waiting for project manager review"
                         if content else "independent checks passed; waiting for project manager acceptance"),
            "accepted": ("accepted as delivery wording revision {rev}; {file} released" if content
                         else "accepted as revision {rev}; {file} released"),
            "closed": "closed with no source change; revision {rev} kept; {file} released",
            "failed": "run failed; {file} released. {why}",
            "stopped": "run stopped; {file} released. {why}",
            "held": "client put the release on hold; {file} released",
        }.get(status)
        if status in (CONTENT_ENDED if content else self.project.ENDED):
            task["finished_at"] = now
        if status == "accepted":
            task["outcome"] = (f"Accepted as delivery wording revision {self._revision(path)}" if content
                               else f"Accepted as revision {self.project.revision}")
        if status == "closed":
            task["no_change"] = True
            task["outcome"] = (f"Closed with no source change. The checks pass on accepted revision "
                               f"{self.project.revision}, which was kept.")
        if text:
            self._log(task, "Server", f"{task['id']}: " + text.format(
                rev=self._revision(path), file=path, why=(run["error"] or run["message"] or "")[:160]))

    def _log_question(self, task, question):
        member = self.members.get(question.get("for"))
        who = member["name"].split()[0] if member else "the team"
        self._log(task, task["agent"], f"{task['id']}: the agent asked {who}: “{question.get('question', '')}”")

    # ------------------------------------------------------------------- view
    def state(self):
        with self.lock:
            self._sync()
            project, run = self.project, self.project.run
            lane = self.content
            crun = lane.run if lane else None
            tasks = [copy.deepcopy(self.tasks[i]) for i in self.order]
            for task in tasks:
                task["queue_position"] = self.queue.index(task["id"]) + 1 if task["id"] in self.queue else None
            return {
                "project": {"id": PROJECT_ID, "name": "Checkout loyalty credit", "client": "Synthetic shop",
                            "request": project.request or None, "revision": project.revision,
                            "accepted_hash": project.public_state()["accepted_hash"][:8]},
                "members": MEMBERS, "online": self.presence(), "tasks": tasks,
                "kinds": {k: v for k, v in KINDS.items() if k != "content" or lane},
                "writers": dict(self.writers), "queue": list(self.queue), "feed": list(self.feed[-25:]),
                "engine": {"model": getattr(project.llm, "label", None),
                           "live": bool(getattr(project.llm, "live", False)),
                           "verifier": project.verifier_label,
                           "pricing_configured": bool(getattr(project.llm, "pricing", None))},
                "current_run": run and {"id": run["id"], "task_id": run.get("task_id"), "status": run["status"],
                                        "waiting_since": run.get("waiting_since")},
                "content_run": crun and {"id": crun["id"], "task_id": crun.get("task_id"), "status": crun["status"],
                                         "waiting_since": crun.get("waiting_since")},
                "content": lane and {"file": CONTENT_FILE, "revision": lane.content_revision,
                                     "accepted_hash": self._content_hash(),
                                     "model": getattr(lane.llm, "label", None),
                                     "live": bool(getattr(lane.llm, "live", False))},
                # One entry per agent that exists on this server, and one per run that is current in its lane.
                "agents": [{"kind": "pricing", "label": AGENT_NAME["agent"], "target_files": [PRICING_FILE],
                            "model": getattr(project.llm, "label", None),
                            "live": bool(getattr(project.llm, "live", False))}]
                          + ([{"kind": "content", "label": AGENT_NAME["content"], "target_files": [CONTENT_FILE],
                               "model": getattr(lane.llm, "label", None),
                               "live": bool(getattr(lane.llm, "live", False))}] if lane else []),
                "runs": [{"id": r["id"], "task_id": r.get("task_id"), "lane": name, "status": r["status"],
                          "waiting_since": r.get("waiting_since")}
                         for name, r in (("pricing", run), ("content", crun)) if r],
                "defaults": {k: DEFAULTS[k] for k in ("threshold", "balance", "fee")},
                "now": self.clock(),
            }
