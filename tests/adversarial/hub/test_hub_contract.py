"""Black-box attacks against the frozen hub contract in docs/HUB_CONTRACT.md.

Calls go through app.server.create_app() and fastapi.testclient.TestClient.
Neither import runs until setUpClass. If app.hub_routes is not on this branch,
every test in this module is skipped: the hub and the bridge belong to other
owners and are attacked only once they exist.
"""
import importlib
import os
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TOKEN = "one-cent-bridge-test-token"
MISSING = (
    "app.hub_routes cannot be imported; the hub implementation is not on this "
    "branch. These tests attack only the frozen contract and run when the hub lands."
)

# docs/HUB_CONTRACT.md lines 48-61, 73-91, 97-100.
AGENT_FIELDS = (
    "id", "name", "kind", "owner", "runtime", "host", "online", "live",
    "status", "task_id", "now", "now_at",
)
TASK_FIELDS = (
    "id", "title", "description", "assignee", "agent_id", "executor", "status",
    "waiting_on", "waiting_text", "question", "files", "result", "created_by",
    "created_at", "updated_at", "started_at", "finished_at", "link",
)
QUESTION_FIELDS = ("id", "task_id", "agent_id", "for", "question", "options", "asked_at")
EVENT_FIELDS = ("seq", "at", "type", "task_id", "agent_id", "actor", "text", "data")
RESULT_FIELDS = ("summary", "diff", "files", "branch", "commit", "cost_usd", "duration_s")
EVENT_TYPES = {
    "client_request", "task_created", "task_assigned", "status_changed",
    "agent_update", "question", "answer", "done", "presence",
}
AGENT_KINDS = {"claude-code", "grok-build", "codex", "checkout", "content", "fake"}
TASK_STATUSES = {"up_next", "in_progress", "needs_input", "done"}
AGENT_STATUSES = {"idle", "working", "needs_input", "offline"}
PEOPLE = {"maya", "jonas", "lena", "sara", "clara"}
WAITING_ON = PEOPLE | {"client", "pm"}
QUESTION_FOR = PEOPLE | {"team", "client"}


def _number(value):
    return type(value) in (int, float)


class HubContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Lazy on purpose: this branch does not contain the hub. Importing the
        # app at module scope would error instead of skipping the module.
        cls._missing = None
        previous = os.environ.get("ONE_CENT_BRIDGE_TOKEN")
        os.environ["ONE_CENT_BRIDGE_TOKEN"] = TOKEN
        cls.addClassCleanup(restore_token, previous)
        try:
            importlib.import_module("app.hub_routes")
        except ModuleNotFoundError as exc:
            if exc.name != "app.hub_routes":
                raise
            cls._missing = MISSING
            return
        from app.server import create_app
        from fastapi.testclient import TestClient

        cls._create_app = staticmethod(create_app)
        cls._Client = TestClient

    def setUp(self):
        if self._missing:
            self.skipTest(self._missing)
        os.environ["ONE_CENT_BRIDGE_TOKEN"] = TOKEN
        self._close_client = True
        self.http = self._Client(self._create_app())
        # In-process long polls ignore httpx timeouts. The cap test bounds wait=999 itself.
        self.http.timeout = None
        self.addCleanup(self._close_http)

    def _close_http(self):
        if self._close_client and getattr(self, "http", None) is not None:
            self.http.close()

    def _abandon_hung_client(self):
        # A server that honors wait=999 would block the portal thread for the
        # rest of that wait. Detach it so the suite still finishes.
        self._close_client = False
        self.http = None
        for thread in threading.enumerate():
            if thread is not threading.main_thread():
                thread.daemon = True

    def _headers(self, person):
        return {"X-Demo-User": person}

    def _bridge(self, token=TOKEN):
        return {} if token is None else {"X-Bridge-Token": token}

    def _assert_error(self, response, status):
        # docs/HUB_CONTRACT.md line 122: {"error": str} with 400/403/404/409.
        self.assertEqual(response.status_code, status, response.text)
        body = response.json()
        self.assertIsInstance(body.get("error"), str, body)
        self.assertTrue(body["error"].strip())
        return body

    def _assert_refused(self, response):
        # docs/HUB_CONTRACT.md line 122. The contract names no single status for this refusal.
        self.assertIn(response.status_code, (400, 403, 404, 409), response.text)
        body = response.json()
        self.assertIsInstance(body.get("error"), str, body)
        self.assertTrue(body["error"].strip())
        return body

    def _require(self, obj, fields):
        missing = [field for field in fields if field not in obj]
        self.assertEqual(missing, [], obj)

    def _state(self, member="maya", session="adv-session"):
        response = self.http.get(
            "/api/hub/state",
            params={"session": session, "member": member},
            headers=self._headers(member),
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _find(self, state, task_id):
        matches = [task for task in state["tasks"] if task.get("id") == task_id]
        self.assertEqual(len(matches), 1, task_id)
        return matches[0]

    def _register(self, agent_id, owner, kind, name, host="adversary-laptop", live=False):
        response = self.http.post(
            "/api/bridge/register",
            headers=self._bridge(),
            json={
                "agent_id": agent_id,
                "owner": owner,
                "kind": kind,
                "name": name,
                "host": host,
                "live": live,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body.get("ok"))
        self.assertIn("agent", body)
        return body["agent"]

    def _create(self, title, assignee, agent_id, description="Tracked on the hub.", user="maya"):
        response = self.http.post(
            "/api/hub/tasks",
            headers=self._headers(user),
            json={
                "title": title,
                "description": description,
                "assignee": assignee,
                "agent_id": agent_id,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        task_id = response.json().get("task_id")
        self.assertIsInstance(task_id, str)
        self.assertTrue(task_id)
        return task_id

    def _start(self, task_id, user="maya"):
        response = self.http.post(f"/api/hub/tasks/{task_id}/start", headers=self._headers(user))
        self.assertEqual(response.status_code, 200, response.text)

    def _events(self, agent_id, task_id, events, token=TOKEN):
        return self.http.post(
            "/api/bridge/events",
            headers=self._bridge(token),
            json={"agent_id": agent_id, "task_id": task_id, "events": events},
        )

    def _work(self, agent_id):
        # docs/HUB_CONTRACT.md line 132. wait=1 everywhere except the cap test.
        return self.http.get(
            "/api/bridge/work",
            params={"agent_id": agent_id, "wait": 1},
            headers=self._bridge(),
        )

    def _expect_handed(self, agent_id, task_id):
        # docs/HUB_CONTRACT.md lines 133 and 137. An idle assigned agent receives the brief.
        response = self._work(agent_id)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self._require(body, ("task", "answers", "cancel"))
        brief = body["task"]
        self.assertIsInstance(brief, dict, body)
        self.assertEqual(brief.get("task_id"), task_id)
        self._require(brief, ("title", "description", "client_request", "assignee", "project"))
        self.assertIsInstance(brief["project"], dict)
        self._require(brief["project"], ("name", "client"))
        return brief

    def _claim(self, agent_id, task_id):
        # docs/HUB_CONTRACT.md line 139: claimed -> task in_progress.
        response = self._events(agent_id, task_id, [
            {"type": "claimed", "text": "Started on the task.", "data": {}},
        ])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json().get("ok"))
        task = self._find(self._state(), task_id)
        self.assertEqual(task["status"], "in_progress")
        return task

    def _claimed(self, agent_id, owner, kind, name, title, register=True, host="adversary-laptop"):
        if register:
            self._register(agent_id, owner, kind, name, host=host)
        task_id = self._create(title, owner, agent_id)
        self._start(task_id)
        self._expect_handed(agent_id, task_id)
        self._claim(agent_id, task_id)
        return task_id

    def _ask(self, agent_id, task_id, audience, question):
        # docs/HUB_CONTRACT.md lines 90-91 and 141: a question addresses a person, the team, or the client.
        response = self._events(agent_id, task_id, [{
            "type": "question",
            "text": question,
            "data": {
                "question_id": "q-" + audience,
                "question": question,
                "options": ["Short", "Full"],
                "for": audience,
            },
        }])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json().get("ok"))
        task = self._find(self._state(), task_id)
        self.assertEqual(task["status"], "needs_input")
        self.assertIsInstance(task["question"], dict)
        self.assertEqual(task["question"]["for"], audience)
        return task["question"]["id"]

    def _answer(self, question_id, person, text):
        return self.http.post(
            f"/api/hub/questions/{question_id}/answer",
            headers=self._headers(person),
            json={"text": text},
        )

    def _assert_seq(self, state):
        # docs/HUB_CONTRACT.md line 102: seq increases by one, starting at 1. Line 111 keeps the last 100.
        self.assertIs(type(state.get("seq")), int)
        events = state["events"]
        self.assertIsInstance(events, list)
        self.assertLessEqual(len(events), 100)
        seqs = []
        for event in events:
            self.assertIs(type(event.get("seq")), int, event)
            seqs.append(event["seq"])
        self.assertEqual(seqs, sorted(seqs))
        for earlier, later in zip(seqs, seqs[1:]):
            self.assertEqual(later, earlier + 1, seqs)
        if not seqs:
            self.assertEqual(state["seq"], 0)
            return
        self.assertEqual(seqs[-1], state["seq"])
        if state["seq"] <= 100:
            self.assertEqual(seqs, list(range(1, state["seq"] + 1)))

    def _assert_agent(self, agent):
        self._require(agent, AGENT_FIELDS)
        self.assertIsInstance(agent["id"], str)
        self.assertIsInstance(agent["name"], str)
        self.assertIn(agent["kind"], AGENT_KINDS)
        self.assertIn(agent["owner"], PEOPLE)
        self.assertIn(agent["runtime"], ("bridge", "server"))
        self.assertTrue(agent["host"] is None or isinstance(agent["host"], str))
        self.assertIs(type(agent["online"]), bool)
        self.assertIs(type(agent["live"]), bool)
        self.assertIn(agent["status"], AGENT_STATUSES)
        self.assertTrue(agent["task_id"] is None or isinstance(agent["task_id"], str))
        self.assertTrue(agent["now"] is None or isinstance(agent["now"], str))
        self.assertTrue(agent["now_at"] is None or _number(agent["now_at"]))

    def _assert_question(self, question):
        self._require(question, QUESTION_FIELDS)
        self.assertIsInstance(question["id"], str)
        self.assertIsInstance(question["task_id"], str)
        self.assertIsInstance(question["agent_id"], str)
        self.assertIn(question["for"], QUESTION_FOR)
        self.assertIsInstance(question["question"], str)
        self.assertIsInstance(question["options"], list)
        for option in question["options"]:
            self.assertIsInstance(option, str)
        self.assertTrue(_number(question["asked_at"]))

    def _assert_result(self, result):
        self.assertIsInstance(result, dict)
        self._require(result, RESULT_FIELDS)
        self.assertIsInstance(result["summary"], str)
        self.assertIsInstance(result["diff"], str)
        self.assertIsInstance(result["files"], list)
        for path in result["files"]:
            self.assertIsInstance(path, str)
        self.assertTrue(result["branch"] is None or isinstance(result["branch"], str))
        self.assertTrue(result["commit"] is None or isinstance(result["commit"], str))
        self.assertTrue(result["cost_usd"] is None or _number(result["cost_usd"]))
        self.assertTrue(result["duration_s"] is None or _number(result["duration_s"]))

    def _assert_task(self, task):
        self._require(task, TASK_FIELDS)
        self.assertIsInstance(task["id"], str)
        self.assertIsInstance(task["title"], str)
        self.assertIsInstance(task["description"], str)
        self.assertIn(task["assignee"], PEOPLE)
        self.assertTrue(task["agent_id"] is None or isinstance(task["agent_id"], str))
        self.assertIn(task["executor"], ("bridge", "server", "human"))
        self.assertIn(task["status"], TASK_STATUSES)
        self.assertTrue(task["waiting_on"] is None or task["waiting_on"] in WAITING_ON)
        self.assertTrue(task["waiting_text"] is None or isinstance(task["waiting_text"], str))
        if task["question"] is not None:
            self._assert_question(task["question"])
        self.assertIsInstance(task["files"], list)
        for path in task["files"]:
            self.assertIsInstance(path, str)
        if task["result"] is not None:
            self._assert_result(task["result"])
        self.assertIn(task["created_by"], PEOPLE)
        self.assertTrue(_number(task["created_at"]))
        self.assertTrue(_number(task["updated_at"]))
        self.assertTrue(task["started_at"] is None or _number(task["started_at"]))
        self.assertTrue(task["finished_at"] is None or _number(task["finished_at"]))
        self.assertTrue(task["link"] is None or isinstance(task["link"], str))

    def _assert_event(self, event):
        self._require(event, EVENT_FIELDS)
        self.assertIs(type(event["seq"]), int)
        self.assertTrue(_number(event["at"]))
        self.assertIn(event["type"], EVENT_TYPES)
        self.assertTrue(event["task_id"] is None or isinstance(event["task_id"], str))
        self.assertTrue(event["agent_id"] is None or isinstance(event["agent_id"], str))
        self.assertIsInstance(event["actor"], str)
        self.assertIsInstance(event["text"], str)
        self.assertIsInstance(event["data"], dict)

    def test_missing_or_wrong_bridge_token_is_403(self):
        # docs/HUB_CONTRACT.md lines 127 and 131-134: a missing or wrong X-Bridge-Token is 403
        # on register, heartbeat, work and events.
        endpoints = (
            ("post", "/api/bridge/register", {
                "json": {
                    "agent_id": "claude-jonas",
                    "owner": "jonas",
                    "kind": "claude-code",
                    "name": "Claude Code",
                    "host": "adversary-laptop",
                    "live": False,
                },
            }),
            ("post", "/api/bridge/heartbeat", {"json": {"agent_id": "claude-jonas"}}),
            ("get", "/api/bridge/work", {"params": {"agent_id": "claude-jonas", "wait": 1}}),
            ("post", "/api/bridge/events", {
                "json": {
                    "agent_id": "claude-jonas",
                    "task_id": "H-1",
                    "events": [{
                        "type": "agent_update",
                        "text": "Editing shop/pricing.py",
                        "data": {"tool": "edit", "file": "shop/pricing.py"},
                    }],
                },
            }),
        )
        for token in (None, "wrong-bridge-token"):
            for method, path, kwargs in endpoints:
                with self.subTest(path=path, token=token):
                    response = getattr(self.http, method)(path, headers=self._bridge(token), **kwargs)
                    self._assert_error(response, 403)

    def test_answer_is_delivered_exactly_once(self):
        # docs/HUB_CONTRACT.md line 146: an answer is delivered once, then removed from the /work queue.
        task_id = self._claimed(
            "claude-jonas", "jonas", "claude-code", "Claude Code", "Show the loyalty balance",
        )
        question = "Keep the existing delivery rules?"
        question_id = self._ask("claude-jonas", task_id, "jonas", question)
        answered = self._answer(question_id, "jonas", "Keep them.")
        self.assertEqual(answered.status_code, 200, answered.text)
        self.assertTrue(answered.json().get("ok"))

        first = self._work("claude-jonas")
        self.assertEqual(first.status_code, 200, first.text)
        hits = [item for item in first.json()["answers"] if item.get("question_id") == question_id]
        self.assertEqual(len(hits), 1, first.text)
        self._require(hits[0], ("task_id", "question_id", "text", "by"))
        self.assertEqual(hits[0]["task_id"], task_id)
        self.assertEqual(hits[0]["text"], "Keep them.")
        self.assertEqual(hits[0]["by"], "jonas")

        second = self._work("claude-jonas")
        self.assertEqual(second.status_code, 200, second.text)
        again = [
            item for item in second.json()["answers"]
            if item.get("question_id") == question_id or item.get("text") == "Keep them."
        ]
        self.assertEqual(again, [], second.text)

    def test_answering_a_question_twice_is_409(self):
        # docs/HUB_CONTRACT.md lines 118 and 122: the second answer to the same question conflicts.
        task_id = self._claimed(
            "claude-jonas", "jonas", "claude-code", "Claude Code", "Add the receipt line",
        )
        question_id = self._ask("claude-jonas", task_id, "jonas", "May credit pay for delivery?")
        first = self._answer(question_id, "jonas", "Goods only.")
        self.assertEqual(first.status_code, 200, first.text)
        self.assertTrue(first.json().get("ok"))
        second = self._answer(question_id, "lena", "Delivery too.")
        self._assert_error(second, 409)
        delivered = self._work("claude-jonas")
        self.assertEqual(delivered.status_code, 200, delivered.text)
        texts = [item.get("text") for item in delivered.json()["answers"]]
        self.assertIn("Goods only.", texts)
        self.assertNotIn("Delivery too.", texts)

    def test_client_question_only_clara_may_answer(self):
        # docs/HUB_CONTRACT.md line 118: a client question is answered only by clara.
        task_id = self._claimed(
            "claude-jonas", "jonas", "claude-code", "Claude Code", "Change the receipt copy",
        )
        question_id = self._ask("claude-jonas", task_id, "client", "May we shorten the loyalty line?")
        denied = self._answer(question_id, "jonas", "Shorten it.")
        self._assert_error(denied, 403)
        still_open = self._find(self._state(), task_id)
        self.assertEqual(still_open["question"]["id"], question_id)
        self.assertEqual(still_open["question"]["for"], "client")
        allowed = self._answer(question_id, "clara", "Keep the full line.")
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertTrue(allowed.json().get("ok"))

    def test_clara_cannot_answer_a_team_question(self):
        # docs/HUB_CONTRACT.md line 118: anyone on the team may answer a team question; clara may not.
        task_id = self._claimed(
            "grok-lena", "lena", "grok-build", "Grok Build", "Confirm the delivery rule",
            host="laptop-lena",
        )
        question_id = self._ask("grok-lena", task_id, "team", "Ship the loyalty credit with the current delivery rule?")
        denied = self._answer(question_id, "clara", "Change the delivery rule.")
        self._assert_error(denied, 403)
        self.assertEqual(self._find(self._state(), task_id)["question"]["id"], question_id)
        allowed = self._answer(question_id, "jonas", "Keep the current delivery rule.")
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertTrue(allowed.json().get("ok"))

    def test_event_seq_is_strictly_increasing_without_gaps(self):
        # docs/HUB_CONTRACT.md line 102: seq increases by one per event, starting at 1 after a reset.
        initial = self._state()["seq"]
        self._register("claude-jonas", "jonas", "claude-code", "Claude Code")
        task_id = self._create("Show the loyalty balance", "jonas", "claude-jonas")
        self._start(task_id)
        self._expect_handed("claude-jonas", task_id)
        self._claim("claude-jonas", task_id)
        posted = self.http.post(
            "/api/hub/client/request",
            headers=self._headers("clara"),
            json={"request": "Let customers spend one cent of loyalty at checkout."},
        )
        self.assertEqual(posted.status_code, 200, posted.text)
        final = self._state()
        self._assert_seq(final)
        self.assertGreater(final["seq"], initial)
        self.assertGreaterEqual(final["seq"], 2)

    def test_seed_is_409_while_a_bridge_task_is_in_progress(self):
        # docs/HUB_CONTRACT.md line 119: seed is refused while an agent is working.
        task_id = self._claimed(
            "claude-jonas", "jonas", "claude-code", "Claude Code", "Live edit still running",
        )
        self.assertEqual(self._find(self._state(), task_id)["status"], "in_progress")
        response = self.http.post("/api/hub/seed", headers=self._headers("maya"))
        self._assert_error(response, 409)
        self.assertEqual(self._find(self._state(), task_id)["status"], "in_progress")

    def test_bridge_cannot_post_events_for_another_agents_task(self):
        # docs/HUB_CONTRACT.md lines 134 and 145: events are for the agent the task is assigned to.
        self._register("claude-jonas", "jonas", "claude-code", "Claude Code", host="laptop-jonas")
        self._register("grok-lena", "lena", "grok-build", "Grok Build", host="laptop-lena")
        task_id = self._claimed(
            "claude-jonas", "jonas", "claude-code", "Claude Code", "Jonas owns this edit",
            register=False,
        )
        marker = "shop/adversary-not-assigned.py"
        text = "Editing shop/adversary-not-assigned.py"
        response = self._events("grok-lena", task_id, [{
            "type": "agent_update",
            "text": text,
            "data": {"tool": "write", "file": marker},
        }])
        self._assert_refused(response)
        state = self._state()
        task = self._find(state, task_id)
        self.assertEqual(task["status"], "in_progress")
        self.assertEqual(task["agent_id"], "claude-jonas")
        self.assertNotIn(marker, task["files"])
        for agent in state["agents"]:
            self.assertNotEqual(agent.get("now"), text)

    def test_done_without_claim_is_refused(self):
        # docs/HUB_CONTRACT.md lines 139 and 142: done finishes a task this bridge has claimed.
        self._register("claude-jonas", "jonas", "claude-code", "Claude Code")
        task_id = self._create("Add the receipt line", "jonas", "claude-jonas")
        self._start(task_id)
        self._expect_handed("claude-jonas", task_id)
        response = self._events("claude-jonas", task_id, [{
            "type": "done",
            "text": "Finished without a claim.",
            "data": {
                "summary": "unclaimed finish",
                "diff": "--- a/shop/pricing.py\n+++ b/shop/pricing.py\n",
                "files": ["shop/pricing.py"],
                "branch": "agent/unclaimed",
                "commit": "deadbeef",
                "cost_usd": 0.2,
                "duration_s": 4.0,
            },
        }])
        self._assert_refused(response)
        task = self._find(self._state(), task_id)
        self.assertNotEqual(task["status"], "done")
        self.assertIsNone(task["result"])

    def test_work_is_not_handed_to_a_busy_agent(self):
        # docs/HUB_CONTRACT.md line 145: a task is handed only when that agent is idle.
        first = self._claimed(
            "claude-jonas", "jonas", "claude-code", "Claude Code", "First edit, still running",
        )
        second = self._create("Second edit, must wait", "jonas", "claude-jonas")
        self._start(second)
        self.assertEqual(self._find(self._state(), first)["status"], "in_progress")
        response = self._work("claude-jonas")
        self.assertEqual(response.status_code, 200, response.text)
        # The agent is already in progress, so it is not idle and receives no brief.
        self.assertIsNone(response.json()["task"], response.text)

    def test_cancel_appears_in_the_work_cancel_list(self):
        # docs/HUB_CONTRACT.md lines 117 and 133: cancel puts the task id on the bridge /work cancel list.
        task_id = self._claimed(
            "claude-jonas", "jonas", "claude-code", "Claude Code", "Edit that will be cancelled",
        )
        response = self.http.post(f"/api/hub/tasks/{task_id}/cancel", headers=self._headers("maya"))
        self.assertEqual(response.status_code, 200, response.text)
        work = self._work("claude-jonas")
        self.assertEqual(work.status_code, 200, work.text)
        self.assertIn(task_id, work.json()["cancel"])

    def test_long_poll_wait_is_capped(self):
        # docs/HUB_CONTRACT.md line 132: the long poll waits at most `wait` seconds.
        # Adversarial cap: wait=999 still returns within 30s. Every other call uses wait=1.
        self._register("claude-jonas", "jonas", "claude-code", "Claude Code")
        box = {}

        def poll():
            try:
                box["response"] = self.http.get(
                    "/api/bridge/work",
                    params={"agent_id": "claude-jonas", "wait": 999},
                    headers=self._bridge(),
                )
            except Exception as exc:
                box["error"] = exc

        worker = threading.Thread(target=poll, daemon=True)
        started = time.monotonic()
        worker.start()
        worker.join(30)
        elapsed = time.monotonic() - started
        if worker.is_alive():
            self._abandon_hung_client()
            self.fail(f"GET /api/bridge/work?wait=999 was still blocked after {elapsed:.1f}s")
        if "error" in box:
            self.fail(f"wait=999 failed before 30s: {type(box['error']).__name__}: {box['error']}")
        self.assertLess(elapsed, 30.0, f"wait=999 took {elapsed:.1f}s")
        response = box["response"]
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self._require(body, ("task", "answers", "cancel"))
        self.assertIsNone(body["task"])

    def test_move_is_refused_for_agent_tasks(self):
        # docs/HUB_CONTRACT.md line 116: move is for human tasks only.
        self._register("claude-jonas", "jonas", "claude-code", "Claude Code")
        agent_task = self._create("Agent edit", "jonas", "claude-jonas")
        stored = self._find(self._state(), agent_task)
        self.assertEqual(stored["executor"], "bridge")
        self.assertEqual(stored["status"], "up_next")
        refused = self.http.post(
            f"/api/hub/tasks/{agent_task}/move",
            headers=self._headers("maya"),
            json={"status": "in_progress", "note": "Push the agent task by hand."},
        )
        self._assert_refused(refused)
        self.assertEqual(self._find(self._state(), agent_task)["status"], "up_next")

        human = self._create(
            "Count fifty baskets", "lena", None, description="A human pass with no agent.",
        )
        self.assertEqual(self._find(self._state(), human)["executor"], "human")
        moved = self.http.post(
            f"/api/hub/tasks/{human}/move",
            headers=self._headers("lena"),
            json={"status": "in_progress", "note": "Starting the sample baskets."},
        )
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(self._find(self._state(), human)["status"], "in_progress")

    def test_state_has_every_contract_field(self):
        # docs/HUB_CONTRACT.md lines 48-61, 73-91, 97-100 and 111: state lists agents, tasks,
        # questions and events with every field those objects declare.
        self._register("claude-jonas", "jonas", "claude-code", "Claude Code", host="laptop-jonas")
        self._register("grok-lena", "lena", "grok-build", "Grok Build", host="laptop-lena")
        open_id = self._create("Ask about the receipt", "jonas", "claude-jonas")
        self._start(open_id)
        self._expect_handed("claude-jonas", open_id)
        self._claim("claude-jonas", open_id)
        self._ask("claude-jonas", open_id, "jonas", "Which receipt line should we show?")

        done_id = self._create("Add the receipt line", "lena", "grok-lena")
        self._start(done_id)
        self._expect_handed("grok-lena", done_id)
        self._claim("grok-lena", done_id)
        finished = self._events("grok-lena", done_id, [{
            "type": "done",
            "text": "Receipt line added.",
            "data": {
                "summary": "Receipt line added.",
                "diff": "diff --git a/shop/receipt.py\n",
                "files": ["shop/receipt.py"],
                "branch": "agent/" + done_id,
                "commit": "abc123",
                "cost_usd": 0.01,
                "duration_s": 2.5,
            },
        }])
        self.assertEqual(finished.status_code, 200, finished.text)
        self.assertTrue(finished.json().get("ok"))

        state = self._state()
        # Line 111.
        for key in ("project", "people", "online", "agents", "tasks", "questions", "events", "seq", "now"):
            self.assertIn(key, state)
        self.assertIs(type(state["seq"]), int)
        self.assertTrue(_number(state["now"]))
        self.assertTrue(state["agents"])
        self.assertTrue(state["tasks"])
        self.assertTrue(state["questions"])
        self.assertTrue(state["events"])
        self.assertLessEqual(len(state["events"]), 100)

        for agent in state["agents"]:
            with self.subTest(agent=agent.get("id")):
                self._assert_agent(agent)
        for task in state["tasks"]:
            with self.subTest(task=task.get("id")):
                self._assert_task(task)
        for question in state["questions"]:
            with self.subTest(question=question.get("id")):
                self._assert_question(question)
        for event in state["events"]:
            with self.subTest(seq=event.get("seq")):
                self._assert_event(event)

        open_task = self._find(state, open_id)
        self.assertIsNotNone(open_task["question"])
        self.assertIsNone(open_task["result"])
        self.assertIn(open_task["question"]["id"], [item["id"] for item in state["questions"]])
        done_task = self._find(state, done_id)
        self.assertEqual(done_task["status"], "done")
        self._assert_result(done_task["result"])


def restore_token(previous):
    if previous is None:
        os.environ.pop("ONE_CENT_BRIDGE_TOKEN", None)
    else:
        os.environ["ONE_CENT_BRIDGE_TOKEN"] = previous


if __name__ == "__main__":
    unittest.main()
