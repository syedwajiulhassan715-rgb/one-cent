"""The project hub: one place where people, their bridge agents and the two server agents run one project.

HUB owns the tasks that bridge agents (Claude Code, Grok Build on a teammate's laptop) and people execute
("H-1", "H-2"...). Tasks of the two server agents stay in app.workspace and are mapped into the same shape here.
Every change is one ordered event log; the browser stream and the bridge long poll both wait on it.

Locking: the hub has its own lock (and a Condition on it). It never calls into the workspace while holding that
lock. The workspace never calls the hub. Snapshots of the workspace are taken first, then the hub lock is taken.
"""
import copy
import os
import secrets
import threading
import time

from .project import ActionError

EVENT_TYPES = ("client_request", "task_created", "task_assigned", "status_changed", "agent_update",
               "question", "answer", "done", "presence")
STATUSES = ("up_next", "in_progress", "needs_input", "done")
TEAM = ("pm", "developer")
KEEP_EVENTS = 500
STATE_EVENTS = 100
ONLINE_WINDOW = 15.0
MAX_WAIT = 25.0
TICK = 0.5

PROJECT_NAME = "Checkout loyalty credit"
CLIENT_NAME = "Clara Brandt"
SEED_REQUEST = ("Let customers spend their remaining loyalty balance at checkout, even a single cent. Keep our "
                "existing delivery rules unless I approve a change.")

# People the contract names. The workspace's MEMBERS are the source; these fill gaps (e.g. sara before IN-APP lands).
CONTRACT_PEOPLE = [
    {"id": "maya", "name": "Maya Okafor", "role": "pm", "title": "Project manager"},
    {"id": "jonas", "name": "Jonas Weber", "role": "developer", "title": "Developer"},
    {"id": "lena", "name": "Lena Hofer", "role": "developer", "title": "Developer"},
    {"id": "sara", "name": "Sara Ilic", "role": "developer", "title": "Developer"},
    {"id": "clara", "name": "Clara Brandt", "role": "client", "title": "Client · shop owner"},
]
AGENT_KINDS = ("claude-code", "grok-build", "codex", "checkout", "content", "fake")
SEED_AGENTS = [
    {"id": "claude-jonas", "name": "Claude Code", "kind": "claude-code", "owner": "jonas", "runtime": "bridge"},
    {"id": "grok-lena", "name": "Grok Build", "kind": "grok-build", "owner": "lena", "runtime": "bridge"},
    {"id": "checkout", "name": "Checkout agent", "kind": "checkout", "owner": "sara", "runtime": "server"},
    {"id": "content", "name": "Content agent", "kind": "content", "owner": "lena", "runtime": "server"},
]
SEED_SEAT = {a["id"]: a for a in SEED_AGENTS if a["runtime"] == "bridge"}
SERVER_AGENT = {"agent": "checkout", "content": "content"}   # workspace task kind -> hub agent id
SERVER_KIND = {v: k for k, v in SERVER_AGENT.items()}         # hub agent id -> workspace task kind
ACTIVE_RUN = ("assigned", "testing", "repairing", "awaiting_answer", "awaiting_decision", "verified")
TOOL_TEXT = {
    "request": "Received the request", "assign": "Starting work",
    "read_project": "Reading the project", "propose_check": "Proposing a check",
    "write_candidate": "Editing shop/pricing.py", "run_checks": "Running the protected checks",
    "request_decision": "Asking the client for a decision", "ask_team": "Asking the team",
    "submit_for_review": "Submitting for review", "decision": "Client decided", "answer": "Got an answer",
    "accept": "Accepted", "cancel": "Cancelled", "failure": "Run failed",
}
DECISIONS = {"keep free delivery": "keep_free_delivery", "keep_free_delivery": "keep_free_delivery",
             "hold release": "hold", "hold": "hold"}


def _clean(text, limit):
    return " ".join(str(text or "").split())[:limit]


class Hub:
    def __init__(self, workspace, clock=time.time, token=None):
        self.ws, self.project, self.clock = workspace, workspace.project, clock
        self.token_generated = not (token or os.environ.get("ONE_CENT_BRIDGE_TOKEN"))
        self.token = token or os.environ.get("ONE_CENT_BRIDGE_TOKEN") or secrets.token_urlsafe(18)
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self._tick_lock = threading.Lock()   # order: _tick_lock -> workspace.lock -> hub lock
        self._thread, self._stop = None, threading.Event()
        self.epoch = 0
        self.reset()

    # ------------------------------------------------------------------ setup
    def reset(self):
        with self.cond:
            self.epoch += 1
            self.seq, self.events = 0, []
            self.tasks, self.order, self.counter = {}, [], 0
            self.outbox, self.cancels, self.polling = {}, {}, {}
            self.asked_questions = set()   # every bridge question id: a closed one answers 409, unknown 404
            previous = getattr(self, "agents", {})
            self.agents = {}
            for seed in SEED_AGENTS:
                agent = {**seed, "host": None, "online": False, "live": False, "status": "offline",
                         "task_id": None, "now": None, "now_at": None, "last_seen": None}
                old = previous.get(seed["id"])
                if old and seed["runtime"] == "bridge":   # a connected bridge stays connected across a seed
                    agent.update({k: old[k] for k in ("host", "live", "last_seen", "owner", "name", "kind")})
                self.agents[agent["id"]] = agent
            for agent_id, old in previous.items():     # bridge-registered extra agents survive too
                if agent_id not in self.agents and old["runtime"] == "bridge":
                    self.agents[agent_id] = {**old, "task_id": None, "now": None, "now_at": None}
            self._seen = {"tasks": {}, "online": None, "agents": {}}
            self.cond.notify_all()

    def start(self):
        """Run the background watcher that turns workspace changes (made in other threads) into events."""
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._watch, name="hub-watcher", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._thread = None

    def _watch(self):
        while not self._stop.wait(TICK):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the watcher must never die; the next tick retries
                pass

    # -------------------------------------------------------------- identities
    def people(self):
        members = {m["id"]: dict(m) for m in self.ws.members.values()}
        for person in CONTRACT_PEOPLE:
            members.setdefault(person["id"], dict(person))
        return members

    def person(self, person_id):
        person = self.people().get(person_id or "")
        if not person:
            raise ActionError(403, "Choose a demo identity first.")
        return person

    def _team(self, person_id, what):
        person = self.person(person_id)
        if person["role"] not in TEAM:
            raise ActionError(403, f"Only the project team can {what}.")
        return person

    def _name(self, who):
        if who == "client":
            return "the client"
        if who == "pm":
            return "the project manager"
        if who == "team":
            return "the team"
        person = self.people().get(who)
        return person["name"].split()[0] if person else str(who)

    # ------------------------------------------------------------------ events
    def _emit(self, type_, task_id=None, agent_id=None, actor="server", text="", data=None):
        """Append one event. Caller holds self.lock."""
        assert type_ in EVENT_TYPES
        self.seq += 1
        event = {"seq": self.seq, "at": self.clock(), "type": type_, "task_id": task_id, "agent_id": agent_id,
                 "actor": actor, "text": str(text)[:400], "data": copy.deepcopy(data or {})}
        self.events.append(event)
        del self.events[:-KEEP_EVENTS]
        self.cond.notify_all()
        return event

    def events_since(self, since, epoch=None):
        with self.lock:
            if epoch is not None and epoch != self.epoch:
                since = 0
            return self.epoch, self.seq, [copy.deepcopy(e) for e in self.events if e["seq"] > since]

    def wait_events(self, since, epoch=None, timeout=1.0):
        """Block up to `timeout` seconds for events after `since`. Returns (epoch, seq, events)."""
        deadline = time.monotonic() + max(0.0, timeout)
        with self.cond:
            while True:
                if (epoch is not None and epoch != self.epoch) or self.seq > since:
                    return self.events_since(since, epoch)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return self.epoch, self.seq, []
                self.cond.wait(remaining)

    # ------------------------------------------------------------ workspace map
    def _snapshot(self):
        ws, project = self.ws, self.project
        with ws.lock:
            wstate = ws.state()
            run = project.run
            decision = None
            if run and run.get("status") == "awaiting_decision" and run.get("decision_request"):
                request = run["decision_request"]
                decision = {"run_id": run["id"], "task_id": run.get("task_id"),
                            "evidence_id": request.get("evidence_id"), "inputs_version": project.inputs_version,
                            "question": request.get("question") or "The agent needs your decision.",
                            "detail": request.get("proposed_policy_change") or "",
                            "options": list(request.get("options") or ["Keep free delivery", "Hold release"]),
                            "asked_at": run.get("clock_since") or self.clock()}
            lane = getattr(ws, "content", None)
            llms = {"checkout": project.llm, "content": getattr(lane, "llm", None) if lane else None}
        return {"ws": wstate, "decision": decision, "llms": llms, "lane": lane is not None}

    @staticmethod
    def _decision_question(decision):
        return {"id": "dec-" + str(decision["evidence_id"]), "task_id": decision["task_id"], "agent_id": "checkout",
                "for": "client", "question": decision["question"], "options": list(decision["options"]),
                "asked_at": decision["asked_at"], "detail": decision["detail"], "link": "/client"}

    def _map_server(self, task, decision):
        agent_id = SERVER_AGENT.get(task.get("kind"))
        q = task.get("question")
        question = None
        if q:
            question = {"id": q.get("id"), "task_id": task["id"], "agent_id": agent_id,
                        "for": q.get("for") or "team", "question": q.get("question") or "",
                        "options": list(q.get("options") or []), "asked_at": q.get("asked_at")}
        if decision and decision["task_id"] == task["id"] and task.get("run_status") == "awaiting_decision":
            question = self._decision_question(decision)
        waiting = task.get("waiting_on")
        if waiting == "team":
            waiting = (question or {}).get("for") or "team"
        elif waiting == "retry":
            waiting = task.get("assignee")
        elif waiting not in (None, "client", "pm"):
            waiting = str(waiting)
        if task.get("status") != "needs_input" and not question:
            waiting = None
        waiting_text = None
        if waiting:
            waiting_text = f"Needs input from {self._name(waiting)}"
            if task.get("blocker"):
                waiting_text += f": {task['blocker']}"
        latest = task.get("latest") or {}
        result = None
        if task.get("status") == "done":
            started, finished = task.get("started_at"), task.get("finished_at")
            result = {"summary": task.get("outcome") or "Done", "diff": (task.get("review") or {}).get("diff") or "",
                      "files": list(task.get("target_files") or []), "branch": None, "commit": None,
                      "cost_usd": None,
                      "duration_s": round(finished - started, 1) if started and finished else None}
        return {
            "id": task["id"], "title": task.get("title", ""), "description": task.get("description", ""),
            "assignee": task.get("assignee"), "agent_id": agent_id,
            "executor": "server" if agent_id else "human",
            "status": task.get("status"), "waiting_on": waiting, "waiting_text": waiting_text,
            "question": question, "files": list(task.get("target_files") or []), "result": result,
            "created_by": task.get("created_by"), "created_at": task.get("created_at"),
            "updated_at": task.get("updated_at"), "started_at": task.get("started_at"),
            "finished_at": task.get("finished_at"),
            "link": ("/client" if question and question["for"] == "client" else f"/workspace?task={task['id']}"),
            "seeded": False, "run_status": task.get("run_status"),
            "latest": ({"text": TOOL_TEXT.get(latest.get("name"), str(latest.get("name") or "").replace("_", " ")),
                        "at": latest.get("at"), "name": latest.get("name")} if latest else None),
        }

    def _server_tasks(self, snap):
        return [self._map_server(t, snap["decision"]) for t in snap["ws"]["tasks"]]

    # --------------------------------------------------------------- the diff
    def tick(self):
        """Turn workspace changes and presence changes into events. Deterministic; the watcher calls it."""
        with self._tick_lock:
            snap = self._snapshot()
            with self.lock:
                self._diff(snap)
            return snap

    def _diff(self, snap):
        seen = self._seen["tasks"]
        for task in self._server_tasks(snap):
            tid, agent_id = task["id"], task["agent_id"]
            q = task["question"]
            key = {"status": task["status"], "assignee": task["assignee"], "question": q and q["id"],
                   "latest": task["latest"] and (task["latest"]["at"], task["latest"]["name"])}
            before = seen.get(tid)
            seen[tid] = key
            if before is None:
                self._emit("task_created", tid, agent_id, task["created_by"] or "server",
                           f"{tid} “{task['title']}” for {self._name(task['assignee'])}",
                           {"executor": task["executor"], "assignee": task["assignee"]})
                before = {"status": "up_next", "assignee": task["assignee"], "question": None, "latest": None}
            if before["assignee"] != key["assignee"]:
                self._emit("task_assigned", tid, agent_id, "server",
                           f"{tid} assigned to {self._name(task['assignee'])}", {"assignee": task["assignee"]})
            if key["latest"] and key["latest"] != before["latest"] and agent_id:
                self._emit("agent_update", tid, agent_id, agent_id, task["latest"]["text"],
                           {"tool": task["latest"]["name"], "file": None})
            if q and q["id"] != before["question"]:
                self._emit("question", tid, agent_id, agent_id or "server", q["question"],
                           {"question_id": q["id"], "for": q["for"], "options": q["options"]})
            if key["status"] != before["status"]:
                if key["status"] == "done":
                    self._emit("done", tid, agent_id, agent_id or "server",
                               f"{tid} done: {(task['result'] or {}).get('summary', '')}", {"result": task["result"]})
                else:
                    text = f"{tid} is {key['status'].replace('_', ' ')}"
                    if task["waiting_text"]:
                        text += f" ({task['waiting_text']})"
                    self._emit("status_changed", tid, agent_id, "server", text,
                               {"status": key["status"], "from": before["status"], "waiting_on": task["waiting_on"]})
        online = set(snap["ws"].get("online") or {})
        previous = self._seen["online"]
        if previous is not None:
            for person in sorted(online - previous):
                self._emit("presence", actor=person, text=f"{self._name(person)} is online",
                           data={"person": person, "online": True})
            for person in sorted(previous - online):
                self._emit("presence", actor=person, text=f"{self._name(person)} went offline",
                           data={"person": person, "online": False})
        self._seen["online"] = online
        self._diff_agents()

    def _diff_agents(self):
        """One presence event per bridge agent online/offline transition. Caller holds self.lock."""
        seen = self._seen.setdefault("agents", {})
        for agent in self.agents.values():
            if agent["runtime"] != "bridge" or agent.get("last_seen") is None:
                continue
            on, before = self._online(agent), seen.get(agent["id"])
            seen[agent["id"]] = on
            if before is None or before == on:
                continue
            owner = self._name(agent.get("owner"))
            if on:
                text = f"{agent['name']} is back online for {owner}"
            else:
                text = f"{agent['name']} went offline (no heartbeat for {int(ONLINE_WINDOW)} s)"
            self._emit("presence", None, agent["id"], agent["id"], text,
                       {"agent": agent["id"], "online": on, "host": agent.get("host")})

    # ---------------------------------------------------------------- agents
    def _online(self, agent):
        if agent["runtime"] == "server":
            return agent.get("_configured", False)
        if self.polling.get(agent["id"]):
            return True
        return agent["last_seen"] is not None and self.clock() - agent["last_seen"] <= ONLINE_WINDOW

    def _current_task(self, agent_id):
        for tid in self.order:
            task = self.tasks[tid]
            if task["agent_id"] == agent_id and task["_active"]:
                return task
        return None

    def _agent_view(self, agent, server_tasks):
        view = {k: v for k, v in agent.items() if not k.startswith("_") and k != "last_seen"}
        view["online"] = self._online(agent)
        seed = SEED_SEAT.get(agent["id"])   # another driver registered under a seeded seat (e.g. fake on claude-jonas)
        view["seat"] = ({"name": seed["name"], "kind": seed["kind"], "owner": seed["owner"]}
                        if seed and agent.get("kind") != seed["kind"] else None)
        if agent["runtime"] == "server":
            current = next((t for t in server_tasks if t["agent_id"] == agent["id"]
                            and t["run_status"] in ACTIVE_RUN and t["status"] != "done"), None)
            view["task_id"] = current and current["id"]
            view["now"] = current and current["latest"] and current["latest"]["text"]
            view["now_at"] = current and current["latest"] and current["latest"]["at"]
        else:
            current = self._current_task(agent["id"])
            view["task_id"] = current and current["id"]
        if not view["online"]:
            view["status"] = "offline"
        elif current and current["status"] == "needs_input":
            view["status"] = "needs_input"
        elif current:
            view["status"] = "working"
        else:
            view["status"] = "idle"
        return view

    # ------------------------------------------------------------------ state
    def state(self, session="", member="", view="project"):
        if session and member:
            self.ws.heartbeat(session, member, view)
        with self._tick_lock:
            snap = self._snapshot()
            with self.lock:
                self._diff(snap)
                return self._state(snap)

    def _state(self, snap):
        wstate = snap["ws"]
        server_tasks = self._server_tasks(snap)
        for agent_id, llm in snap["llms"].items():
            agent = self.agents.get(agent_id)
            if agent:
                agent["_configured"] = llm is not None and (agent_id != "content" or snap["lane"])
                agent["live"] = bool(getattr(llm, "live", False)) if llm is not None else False
        agents = [self._agent_view(a, server_tasks) for a in self.agents.values()]
        hub_tasks = [self._public_task(self.tasks[i]) for i in self.order]
        tasks = hub_tasks + server_tasks
        questions = [t["question"] for t in tasks if t["question"] and t["status"] != "done"]
        decision = snap["decision"]
        if decision and not any(q["id"] == "dec-" + str(decision["evidence_id"]) for q in questions):
            questions.append(self._decision_question(decision))
        people = []
        for person in self.people().values():
            people.append({**person, "agents": [a["id"] for a in agents if a["owner"] == person["id"]]})
        project = wstate.get("project") or {}
        return {
            "project": {"id": project.get("id"), "name": PROJECT_NAME, "client": CLIENT_NAME,
                        "shop": project.get("client"), "request": project.get("request"),
                        "revision": project.get("revision")},
            "people": people, "online": wstate.get("online") or {}, "agents": agents, "tasks": tasks,
            "questions": questions, "events": copy.deepcopy(self.events[-STATE_EVENTS:]), "seq": self.seq,
            "epoch": self.epoch, "now": self.clock(),
        }

    @staticmethod
    def _public_task(task):
        return copy.deepcopy({k: v for k, v in task.items() if not k.startswith("_")})

    # ------------------------------------------------------------------ tasks
    def _task(self, task_id):
        task = self.tasks.get(task_id)
        if not task:
            raise ActionError(404, "Unknown task.")
        return task

    def _is_server_task(self, task_id):
        return str(task_id).startswith("T-")

    def create(self, by, title, description="", assignee=None, agent_id=None, request="", settings=None,
               notes="", seeded=False):
        creator = self._team(by, "create tasks")
        title = _clean(title, 90)
        if not title:
            raise ActionError(400, "Give the task a title.")
        agent_id = agent_id or None
        if agent_id in SERVER_KIND:
            owner = assignee or self.agents[agent_id]["owner"]
            if owner not in self.ws.members:   # the workspace knows its own people; fall back to the creator
                owner = assignee if assignee in self.ws.members else creator["id"]
            task_id = self.ws.create(creator["id"], title, description, owner, SERVER_KIND[agent_id],
                                     request or description or title, settings, notes)
            self.tick()
            return task_id
        with self.lock:
            if agent_id is not None:
                agent = self.agents.get(agent_id)
                if not agent:
                    raise ActionError(400, "Unknown agent.")
            owner = self.person(assignee or (self.agents[agent_id]["owner"] if agent_id else creator["id"]))
            if owner["role"] not in TEAM:
                raise ActionError(400, "Tasks are owned by a project team member.")
            self.counter += 1
            now = self.clock()
            task = {
                "id": f"H-{self.counter}", "title": title, "description": str(description or "").strip()[:2000],
                "assignee": owner["id"], "agent_id": agent_id, "executor": "bridge" if agent_id else "human",
                "status": "up_next", "waiting_on": None, "waiting_text": None, "question": None, "files": [],
                "result": None, "created_by": creator["id"], "created_at": now, "updated_at": now,
                "started_at": None, "finished_at": None, "link": None, "seeded": bool(seeded),
                "cancelled": False, "claimable": False,
                "_active": False, "_handed": False,
            }
            self.tasks[task["id"]] = task
            self.order.append(task["id"])
            self._emit("task_created", task["id"], agent_id, creator["id"],
                       f"{task['id']} “{title}” for {owner['name']}"
                       + (f" with {self.agents[agent_id]['name']}" if agent_id else ""),
                       {"executor": task["executor"], "assignee": owner["id"], "seeded": bool(seeded)})
            return task["id"]

    def assign(self, by, task_id, assignee=None, agent_id=None):
        actor = self._team(by, "assign tasks")
        if self._is_server_task(task_id):
            if agent_id and agent_id not in SERVER_KIND:
                raise ActionError(409, "A server agent task cannot be moved to a bridge agent. Create a new task.")
            if assignee:
                self.ws.assign(actor["id"], task_id, assignee)
            self.tick()
            return
        with self.lock:
            task = self._task(task_id)
            if task["status"] != "up_next" or task["claimable"]:
                raise ActionError(409, "Only a task that is up next and not started can be reassigned.")
            agent_id = agent_id or None
            if agent_id in SERVER_KIND:
                raise ActionError(409, "Create a new task for a server agent; this one runs on a bridge or by hand.")
            if agent_id is not None and agent_id not in self.agents:
                raise ActionError(400, "Unknown agent.")
            owner = self.person(assignee or (self.agents[agent_id]["owner"] if agent_id else task["assignee"]))
            if owner["role"] not in TEAM:
                raise ActionError(400, "Tasks are owned by a project team member.")
            task.update(assignee=owner["id"], agent_id=agent_id, executor="bridge" if agent_id else "human",
                        updated_at=self.clock())
            self._emit("task_assigned", task_id, agent_id, actor["id"],
                       f"{task_id} assigned to {owner['name']}"
                       + (f" with {self.agents[agent_id]['name']}" if agent_id else " (human task)"),
                       {"assignee": owner["id"], "agent_id": agent_id})

    def start_task(self, by, task_id):
        actor = self._team(by, "start tasks")
        if self._is_server_task(task_id):
            self.ws.start(actor["id"], task_id)
            self.tick()
            return
        with self.lock:
            task = self._task(task_id)
            if task["status"] == "done":
                raise ActionError(409, "This task is already done.")
            if task["executor"] == "human":
                if task["status"] == "in_progress":
                    raise ActionError(409, "This task is already in progress.")
                return self._move(task, actor, "in_progress", "")
            if task["_active"] or task["status"] == "in_progress" or task["question"]:
                raise ActionError(409, f"{task_id} is already {task['status'].replace('_', ' ')}.")
            if task["claimable"] and task["status"] == "up_next":
                raise ActionError(409, f"{task_id} is already started and waiting for its agent.")
            now = self.clock()
            # A seeded task that a person starts becomes real work: it is no longer labelled as seeded.
            task.update(claimable=True, status="up_next", waiting_on=None, waiting_text=None, updated_at=now,
                        seeded=False)
            agent = self.agents[task["agent_id"]]
            self._emit("status_changed", task_id, agent["id"], actor["id"],
                       f"{actor['name']} started {task_id}; waiting for {agent['name']} to pick it up",
                       {"status": "up_next", "claimable": True})

    def move(self, by, task_id, status, note=""):
        actor = self._team(by, "update tasks")
        if self._is_server_task(task_id):
            self.ws.move(actor["id"], task_id, status, note)
            self.tick()
            return
        with self.lock:
            task = self._task(task_id)
            if task["executor"] != "human":
                raise ActionError(409, "This task follows its agent. Its status cannot be set by hand.")
            if status not in STATUSES:
                raise ActionError(400, "Unknown status.")
            self._move(task, actor, status, note)

    def _move(self, task, actor, status, note):
        now, previous = self.clock(), task["status"]
        note = _clean(note, 200)
        task.update(status=status, updated_at=now,
                    waiting_on=task["assignee"] if status == "needs_input" else None,
                    waiting_text=(f"Needs input from {self._name(task['assignee'])}" + (f": {note}" if note else ""))
                    if status == "needs_input" else None)
        if status == "in_progress" and not task["started_at"]:
            task["started_at"] = now
        task["finished_at"] = now if status == "done" else None
        if status == "done":
            task["result"] = {"summary": note or f"Completed by {actor['name']}", "diff": "", "files": [],
                              "branch": None, "commit": None, "cost_usd": None,
                              "duration_s": round(now - task["started_at"], 1) if task["started_at"] else None}
            self._emit("done", task["id"], None, actor["id"], f"{task['id']} done by {actor['name']}",
                       {"result": task["result"]})
        else:
            self._emit("status_changed", task["id"], None, actor["id"],
                       f"{actor['name']} moved {task['id']} to {status.replace('_', ' ')}" + (f": {note}" if note else ""),
                       {"status": status, "from": previous})

    def cancel(self, by, task_id):
        actor = self._team(by, "cancel tasks")
        if self._is_server_task(task_id):
            self.ws.cancel(actor["id"], task_id)
            self.tick()
            return
        with self.lock:
            task = self._task(task_id)
            if task["status"] == "done":
                raise ActionError(409, "This task is already done.")
            if task["agent_id"] and (task["_active"] or task["_handed"]):
                self.cancels.setdefault(task["agent_id"], []).append(task_id)
            now = self.clock()
            task.update(status="done", cancelled=True, claimable=False, question=None, waiting_on=None,
                        waiting_text=None, finished_at=now, updated_at=now, _active=False, _handed=False,
                        result={"summary": f"Cancelled by {actor['name']}. Nothing was applied.", "diff": "",
                                "files": list(task["files"]), "branch": None, "commit": None, "cost_usd": None,
                                "duration_s": None})
            self._emit("status_changed", task_id, task["agent_id"], actor["id"],
                       f"{actor['name']} cancelled {task_id}", {"status": "done", "cancelled": True})

    # -------------------------------------------------------------- questions
    def answer(self, by, question_id, text):
        person = self.person(by)
        text = _clean(text, 2000)
        if not text:
            raise ActionError(400, "Write an answer first.")
        with self.lock:
            for task in self.tasks.values():
                q = task["question"]
                if q and q["id"] == question_id and task["status"] != "done":
                    self._check_answerer(person, q)
                    agent_id = task["agent_id"]
                    self.outbox.setdefault(agent_id, []).append(
                        {"task_id": task["id"], "question_id": question_id, "text": text, "by": person["id"]})
                    task.update(question=None, status="in_progress", waiting_on=None, waiting_text=None,
                                updated_at=self.clock())
                    self._emit("answer", task["id"], agent_id, person["id"], f"{person['name']}: {text}",
                               {"question_id": question_id, "text": text, "by": person["id"]})
                    return
        # Not a bridge question: route to the server agents.
        snap = self.tick()
        decision = snap["decision"]
        if decision and question_id == "dec-" + str(decision["evidence_id"]):
            self._check_answerer(person, {"for": "client"})
            choice = DECISIONS.get(text.strip().lower())
            if not choice:
                raise ActionError(400, "Choose one of the options: " + ", ".join(decision["options"]) + ".")
            self.project.decide(decision["run_id"], decision["evidence_id"], decision["inputs_version"], choice)
            self.ws.state()
            with self.lock:
                self._emit("answer", decision["task_id"], "checkout", person["id"], f"{person['name']}: {text}",
                           {"question_id": question_id, "text": text, "by": person["id"], "decision": choice})
            self.tick()
            return
        for task in self._server_tasks(snap):
            q = task["question"]
            if q and q["id"] == question_id:
                self._check_answerer(person, q)
                self.ws.answer(person["id"], task["id"], question_id, text)
                with self.lock:
                    self._emit("answer", task["id"], task["agent_id"], person["id"], f"{person['name']}: {text}",
                               {"question_id": question_id, "text": text, "by": person["id"]})
                self.tick()
                return
        with self.lock:
            if question_id in self.asked_questions:
                raise ActionError(409, "This question is no longer open.")
        raise ActionError(404, "Unknown question.")

    @staticmethod
    def _check_answerer(person, question):
        if question.get("for") == "client":
            if person["role"] != "client":
                raise ActionError(403, "Only the client can answer this question.")
        elif person["role"] not in TEAM:
            raise ActionError(403, "Only the project team can answer this question.")

    # ----------------------------------------------------------------- client
    def client_request(self, by, request):
        person = self.person(by)
        if person["role"] != "client":
            raise ActionError(403, "Only the client can send a request here.")
        request = " ".join(str(request or "").split())
        if not request or len(request) > 600:
            raise ActionError(400, "Write the request in one to 600 characters.")
        with self.ws.lock:
            self.project.request = request
        with self.lock:
            self._emit("client_request", actor=person["id"], text=request, data={"request": request})

    # ------------------------------------------------------------------- seed
    def busy(self):
        """Name of work a seed would destroy, or None."""
        with self.lock:
            for tid in self.order:
                task = self.tasks[tid]
                if task["_active"] or task["_handed"] or task["status"] == "in_progress":
                    return tid
        return self.ws.protected_work()

    def seed(self, by):
        self._team(by, "load the demo project")
        with self._tick_lock:
            with self.ws.lock:
                active = self.busy()
                if active:
                    raise ActionError(409, f"{active} is being worked on. Cancel it before loading the demo project.")
                self.project.reset()
                self.ws.reset()
                self.project.request = SEED_REQUEST
            self.reset()
            with self.lock:
                self._seen["online"] = None
                self._emit("client_request", actor="clara", text=SEED_REQUEST,
                           data={"request": SEED_REQUEST, "seeded": True})
        h1 = self.create("maya", "Show the loyalty balance on the checkout page",
                         "Display the customer's remaining loyalty balance next to the order total.",
                         "lena", "grok-lena", seeded=True)
        self.create("maya", "Add receipt line for loyalty credit",
                    "Add a receipt line that shows how much loyalty credit was applied to the order. "
                    "The receipt is also used in the order confirmation email. Clara has not decided whether "
                    "a receipt with no credit applied should show the line as €0.00 or leave it out, and the "
                    "customer-facing label is not settled either.",
                    "jonas", "claude-jonas", seeded=True)
        self.create("maya", "Test checkout with 50 sample baskets",
                    "Try 50 sample baskets by hand, including a balance of a single cent.", "lena", None, seeded=True)
        with self.lock:
            task, now = self.tasks[h1], self.clock()
            task.update(status="done", started_at=now, finished_at=now, updated_at=now,
                        files=["shop/templates/checkout.html"],
                        result={"summary": "Seeded example: the checkout page shows the loyalty balance. "
                                           "Not a live run.", "diff": "", "files": ["shop/templates/checkout.html"],
                                "branch": None, "commit": None, "cost_usd": None, "duration_s": None})
            self._emit("done", h1, "grok-lena", "grok-lena", f"{h1} done (seeded example, not a live run)",
                       {"result": task["result"], "seeded": True})
        owner = "sara" if "sara" in self.ws.members else "maya"
        server_task = self.ws.create("maya", "Spend loyalty credit at checkout (pricing)", SEED_REQUEST, owner,
                                     "agent", SEED_REQUEST)
        self.tick()
        return {"ok": True, "tasks": [t for t in self.order] + [server_task]}

    # ------------------------------------------------------------------ bridge
    def check_token(self, token):
        if not token or not secrets.compare_digest(str(token), self.token):
            raise ActionError(403, "Wrong bridge token.")

    def register(self, agent_id, owner, kind, name="", host="", live=False):
        agent_id = _clean(agent_id, 64)
        if not agent_id:
            raise ActionError(400, "agent_id is required.")
        if kind not in AGENT_KINDS or kind in ("checkout", "content"):
            raise ActionError(400, "Unknown bridge agent kind.")
        person = self.person(owner)
        if person["role"] not in TEAM:
            raise ActionError(400, "A bridge agent belongs to a project team member.")
        with self.lock:
            agent = self.agents.get(agent_id)
            if agent and agent["runtime"] == "server":
                raise ActionError(409, "That agent id belongs to a server agent.")
            if not agent:
                agent = self.agents[agent_id] = {"id": agent_id, "runtime": "bridge", "status": "offline",
                                                 "task_id": None, "now": None, "now_at": None, "online": False}
            agent.update(owner=person["id"], kind=kind, name=_clean(name, 60) or agent.get("name") or kind,
                         host=_clean(host, 80) or None, live=bool(live), last_seen=self.clock())
            now = self.clock()
            for task in self.tasks.values():   # a restarted bridge gets its unclaimed hand-off again
                if task["agent_id"] != agent_id or task["status"] == "done":
                    continue
                if task["status"] == "up_next":
                    if task["_handed"] or task["_active"]:
                        task.update(_handed=False, _active=False)
                elif task["_active"] or task["_handed"] or task["status"] == "in_progress" or (
                        task["status"] == "needs_input" and task["question"]):
                    # Claimed by the previous bridge process: its CLI session is gone. Fail it so the agent is
                    # idle again and the owner can start it once more.
                    error = "The bridge restarted; this run stopped. Start the task again."
                    task.update(status="needs_input", question=None, waiting_on=task["assignee"],
                                waiting_text=f"Needs input from {self._name(task['assignee'])}: {error}",
                                _active=False, _handed=False, claimable=False, updated_at=now)
                    self._emit("status_changed", task["id"], agent_id, agent_id, f"{task['id']} failed: {error}",
                               {"status": "needs_input", "error": error, "waiting_on": task["assignee"]})
            self.outbox.pop(agent_id, None)
            self.cancels.pop(agent_id, None)
            agent.update(now=None, now_at=None)
            seen = self._seen.setdefault("agents", {})
            back = seen.get(agent_id) is False
            seen[agent_id] = True
            self._emit("presence", None, agent_id, agent_id,
                       f"{agent['name']} {'is back online' if back else 'connected'} for {person['name']}"
                       + (f" on {agent['host']}" if agent["host"] else ""),
                       {"agent": agent_id, "online": True, "host": agent["host"], "live": agent["live"]})
            return self._agent_view(agent, [])

    def _bridge_agent(self, agent_id):
        agent = self.agents.get(agent_id or "")
        if not agent or agent["runtime"] != "bridge" or agent.get("last_seen") is None:
            raise ActionError(404, "Unknown agent. Register the bridge first.")
        return agent

    def heartbeat(self, agent_id):
        with self.lock:
            agent = self._bridge_agent(agent_id)
            agent["last_seen"] = self.clock()

    def _brief(self, task):
        return {"task_id": task["id"], "title": task["title"], "description": task["description"],
                "client_request": self.project.request or None, "assignee": task["assignee"],
                "project": {"name": PROJECT_NAME, "client": CLIENT_NAME}}

    def work(self, agent_id, wait=20.0):
        """Long poll: a task to start, answers to deliver once, and tasks to cancel."""
        try:
            wait = min(max(float(wait), 0.0), MAX_WAIT)
        except (TypeError, ValueError):
            wait = 20.0
        request = self.project.request   # read outside the hub lock (no workspace call under it)
        deadline = time.monotonic() + wait
        with self.cond:
            agent = self._bridge_agent(agent_id)
            agent["last_seen"] = self.clock()
            self.polling[agent_id] = self.polling.get(agent_id, 0) + 1
            try:
                while True:
                    out = self._collect(agent_id, request)
                    remaining = deadline - time.monotonic()
                    if out["task"] or out["answers"] or out["cancel"] or remaining <= 0:
                        return out
                    self.cond.wait(remaining)
            finally:
                # A seed during the poll resets self.polling and replaces the agent record: never raise here,
                # or a brief handed out by _collect is lost and the task stays "waiting for its agent" forever.
                self.polling[agent_id] = max(0, self.polling.get(agent_id, 0) - 1)
                current = self.agents.get(agent_id)
                if current is not None:
                    current["last_seen"] = self.clock()

    def _collect(self, agent_id, request):
        answers = self.outbox.pop(agent_id, [])
        cancel = self.cancels.pop(agent_id, [])
        brief = None
        now = self.clock()
        for tid in self.order:   # a hand-off never claimed (lost response) is offered again after 30 s
            task = self.tasks[tid]
            if (task["agent_id"] == agent_id and task["_handed"] and task["status"] == "up_next"
                    and now - task.get("_handed_at", now) > 30):
                task.update(_handed=False, _active=False)
        if not self._current_task(agent_id):
            for tid in self.order:
                task = self.tasks[tid]
                if (task["agent_id"] == agent_id and task["claimable"] and not task["_handed"]
                        and task["status"] == "up_next"):
                    task.update(_handed=True, _active=True, _handed_at=now, updated_at=now)
                    brief = self._brief(task)
                    brief["client_request"] = request or None
                    break
        return {"task": brief, "answers": answers, "cancel": cancel}

    def bridge_events(self, agent_id, task_id, events):
        if not isinstance(events, list):
            raise ActionError(400, "events must be a list.")
        with self.lock:
            agent = self._bridge_agent(agent_id)
            agent["last_seen"] = self.clock()
            task = self._task(task_id)
            if task["agent_id"] != agent_id:
                raise ActionError(409, "This task is not assigned to this agent.")
            claimed = task["status"] != "up_next"
            for event in events:   # validate the whole batch first: a refused batch changes nothing
                if not isinstance(event, dict):
                    raise ActionError(400, "Each event must be an object.")
                if event.get("type") == "claimed":
                    claimed = True
                elif event.get("type") == "done" and not claimed:
                    raise ActionError(409, "Claim the task before reporting it done.")
            for event in events:
                self._bridge_event(agent, task, event.get("type"), _clean(event.get("text"), 400),
                                   event.get("data") if isinstance(event.get("data"), dict) else {})

    def _bridge_event(self, agent, task, type_, text, data):
        now, aid, tid = self.clock(), agent["id"], task["id"]
        if task["status"] == "done" and type_ != "agent_update":
            return  # cancelled or finished: late events change nothing
        task["updated_at"] = now
        if type_ == "claimed":
            task.update(status="in_progress", started_at=task["started_at"] or now, _active=True, _handed=True,
                        waiting_on=None, waiting_text=None)
            agent.update(now=text or "Picked up the task", now_at=now)
            self._emit("status_changed", tid, aid, aid, text or f"{agent['name']} picked up {tid}",
                       {"status": "in_progress", "claimed": True})
        elif type_ == "agent_update":
            agent.update(now=text or agent.get("now"), now_at=now)
            path = data.get("file")
            if path and isinstance(path, str) and path not in task["files"]:
                task["files"].append(path[:200])
            self._emit("agent_update", tid, aid, aid, text, {"tool": data.get("tool"), "file": path})
        elif type_ == "question":
            asked = _clean(data.get("question") or text, 1000)
            if not asked:
                raise ActionError(400, "A question needs text.")
            target = data.get("for") or "team"
            if target not in ("team", "client") and target not in self.people():
                target = "team"
            options = [_clean(o, 120) for o in (data.get("options") or []) if _clean(o, 120)][:6]
            question = {"id": _clean(data.get("question_id"), 64) or f"q-{tid}-{self.seq + 1}", "task_id": tid,
                        "agent_id": aid, "for": target, "question": asked, "options": options, "asked_at": now}
            self.asked_questions.add(question["id"])
            task.update(status="needs_input", question=question, waiting_on=target,
                        waiting_text=f"Needs input from {self._name(target)}")
            agent.update(now="Waiting: " + asked[:120], now_at=now)
            self._emit("question", tid, aid, aid, asked,
                       {"question_id": question["id"], "for": target, "options": options})
        elif type_ == "done":
            result = {"summary": _clean(data.get("summary") or text or "Done", 2000),
                      "diff": str(data.get("diff") or "")[:60000],
                      "files": [str(f)[:200] for f in (data.get("files") or [])][:200],
                      "branch": data.get("branch"), "commit": data.get("commit"),
                      "cost_usd": data.get("cost_usd"), "duration_s": data.get("duration_s"),
                      "transcript": list(data.get("transcript") or [])[:200],
                      "questions": list(data.get("questions") or [])[:10]}
            for path in result["files"]:
                if path not in task["files"]:
                    task["files"].append(path)
            task.update(status="done", result=result, finished_at=now, question=None, waiting_on=None,
                        waiting_text=None, _active=False, _handed=False, claimable=False)
            agent.update(now="Finished " + tid, now_at=now)
            self._emit("done", tid, aid, aid, f"{tid} done: {result['summary'][:200]}", {"result": result})
        elif type_ == "failed":
            error = _clean(data.get("error") or text or "The agent stopped.", 400)
            task.update(status="needs_input", question=None, waiting_on=task["assignee"],
                        waiting_text=f"Needs input from {self._name(task['assignee'])}: {error}",
                        _active=False, _handed=False, claimable=False,
                      transcript=list(data.get("transcript") or [])[:200])
            agent.update(now="Failed: " + error[:120], now_at=now)
            self._emit("status_changed", tid, aid, aid, f"{tid} failed: {error}",
                       {"status": "needs_input", "error": error, "waiting_on": task["assignee"]})
        else:
            raise ActionError(400, "Unknown bridge event type.")
