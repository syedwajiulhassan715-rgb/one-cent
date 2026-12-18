"""The project hub: tasks, bridge agents, questions, roles, the event log and the live stream."""
import json
import queue
import socket
import threading
import time
import unittest

import httpx
import uvicorn

from hub_helpers import TOKEN, bridge, build, helpers


def events_of(state, type_):
    return [e for e in state["events"] if e["type"] == type_]


class SeedTest(unittest.TestCase):
    def test_seed_state_shape(self):
        _, hub, client = build()
        maya = client("maya")
        r = maya.post("/api/hub/seed")
        self.assertEqual(r.status_code, 200, r.text)
        state = maya.get("/api/hub/state").json()
        for key in ("project", "people", "online", "agents", "tasks", "questions", "events", "seq", "now"):
            self.assertIn(key, state)
        self.assertEqual(state["project"]["name"], "Checkout loyalty credit")
        self.assertIn("single cent", state["project"]["request"])
        agents = {a["id"]: a for a in state["agents"]}
        self.assertEqual(set(agents), {"claude-jonas", "grok-lena", "checkout", "content"})
        self.assertEqual(agents["claude-jonas"]["status"], "offline")
        self.assertEqual(agents["claude-jonas"]["runtime"], "bridge")
        self.assertEqual(agents["checkout"]["runtime"], "server")
        self.assertEqual(agents["checkout"]["owner"], "sara")
        tasks = {t["id"]: t for t in state["tasks"]}
        self.assertEqual(tasks["H-1"]["status"], "done")
        self.assertTrue(tasks["H-1"]["seeded"])
        self.assertEqual((tasks["H-2"]["assignee"], tasks["H-2"]["agent_id"], tasks["H-2"]["status"]),
                         ("jonas", "claude-jonas", "up_next"))
        self.assertEqual((tasks["H-3"]["executor"], tasks["H-3"]["agent_id"]), ("human", None))
        self.assertEqual(tasks["T-1"]["executor"], "server")
        self.assertEqual(tasks["T-1"]["agent_id"], "checkout")
        self.assertFalse(tasks["T-1"]["seeded"])
        self.assertEqual(tasks["T-1"]["link"], "/workspace?task=T-1")
        seqs = [e["seq"] for e in state["events"]]
        self.assertEqual(seqs[0], 1)
        self.assertEqual(seqs, list(range(1, len(seqs) + 1)))
        self.assertEqual(state["seq"], seqs[-1])
        self.assertEqual(state["events"][0]["type"], "client_request")
        people = {p["id"]: p for p in state["people"]}
        self.assertIn("sara", people)
        self.assertEqual(people["jonas"]["agents"], ["claude-jonas"])

    def test_seed_refused_while_bridge_task_in_progress(self):
        _, hub, client = build()
        maya = client("maya")
        maya.post("/api/hub/seed")
        b = bridge(client)
        self.assertEqual(maya.post("/api/hub/tasks/H-2/start").status_code, 200)
        work = b.get("/api/bridge/work", params={"agent_id": "claude-jonas", "wait": 0}).json()
        self.assertEqual(work["task"]["task_id"], "H-2")
        b.post("/api/bridge/events", json={"agent_id": "claude-jonas", "task_id": "H-2",
                                           "events": [{"type": "claimed", "text": "", "data": {}}]})
        r = maya.post("/api/hub/seed")
        self.assertEqual(r.status_code, 409)
        self.assertIn("H-2", r.json()["error"])

    def test_root_redirects_and_project_page_served(self):
        _, _, client = build()
        c = client()
        r = c.get("/", follow_redirects=False)
        self.assertIn(r.status_code, (302, 307))
        self.assertEqual(r.headers["location"], "/project")
        page = c.get("/project")
        self.assertEqual(page.status_code, 200)
        self.assertIn("<html", page.text.lower())


class BridgeFlowTest(unittest.TestCase):
    def test_full_bridge_round_trip(self):
        _, hub, client = build()
        maya, sara = client("maya"), client("sara")
        r = maya.post("/api/hub/tasks", json={"title": "Add receipt line", "description": "Show credit on receipt",
                                              "assignee": "jonas", "agent_id": "claude-jonas"})
        self.assertEqual(r.status_code, 200, r.text)
        tid = r.json()["task_id"]
        self.assertEqual(tid, "H-1")
        self.assertEqual(maya.post(f"/api/hub/tasks/{tid}/assign",
                                   json={"assignee": "jonas", "agent_id": "claude-jonas"}).status_code, 200)

        b = bridge(client)
        # Nothing to do before the task is started: the long poll returns empty after its wait.
        t0 = time.monotonic()
        empty = b.get("/api/bridge/work", params={"agent_id": "claude-jonas", "wait": 0.3}).json()
        self.assertGreaterEqual(time.monotonic() - t0, 0.25)
        self.assertEqual(empty, {"task": None, "answers": [], "cancel": []})

        # A start during the long poll wakes it up.
        got = {}

        def poll():
            got["work"] = b.get("/api/bridge/work", params={"agent_id": "claude-jonas", "wait": 5}).json()

        thread = threading.Thread(target=poll)
        thread.start()
        time.sleep(0.2)
        self.assertEqual(maya.post(f"/api/hub/tasks/{tid}/start").status_code, 200)
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        brief = got["work"]["task"]
        self.assertEqual(brief["task_id"], tid)
        self.assertEqual(brief["title"], "Add receipt line")
        self.assertEqual(brief["assignee"], "jonas")
        self.assertEqual(brief["project"]["name"], "Checkout loyalty credit")
        self.assertIn("client_request", brief)
        # Handed once only.
        again = b.get("/api/bridge/work", params={"agent_id": "claude-jonas", "wait": 0}).json()
        self.assertIsNone(again["task"])

        def send(*events):
            r = b.post("/api/bridge/events", json={"agent_id": "claude-jonas", "task_id": tid,
                                                   "events": list(events)})
            self.assertEqual(r.status_code, 200, r.text)

        send({"type": "claimed", "text": "Picked up H-1", "data": {}})
        send({"type": "agent_update", "text": "Editing shop/receipt.py",
              "data": {"tool": "Edit", "file": "shop/receipt.py"}})
        state = maya.get("/api/hub/state").json()
        task = next(t for t in state["tasks"] if t["id"] == tid)
        agent = next(a for a in state["agents"] if a["id"] == "claude-jonas")
        self.assertEqual(task["status"], "in_progress")
        self.assertEqual(task["files"], ["shop/receipt.py"])
        self.assertEqual(agent["status"], "working")
        self.assertEqual(agent["now"], "Editing shop/receipt.py")
        self.assertTrue(agent["online"])
        self.assertEqual(agent["host"], "jonas-laptop")

        send({"type": "question", "text": "", "data": {"question_id": "q-1", "question": "Show cents or euros?",
                                                      "options": ["Cents", "Euros"], "for": "sara"}})
        state = maya.get("/api/hub/state").json()
        task = next(t for t in state["tasks"] if t["id"] == tid)
        agent = next(a for a in state["agents"] if a["id"] == "claude-jonas")
        self.assertEqual(task["status"], "needs_input")
        self.assertEqual(task["waiting_on"], "sara")
        self.assertEqual(task["waiting_text"], "Needs input from Sara")
        self.assertEqual(task["question"]["options"], ["Cents", "Euros"])
        self.assertEqual(agent["status"], "needs_input")
        self.assertTrue(agent["now"])
        self.assertEqual([q["id"] for q in state["questions"]], ["q-1"])

        # The client cannot answer a team question; a teammate can.
        self.assertEqual(client("clara").post("/api/hub/questions/q-1/answer", json={"text": "Euros"}).status_code, 403)
        self.assertEqual(sara.post("/api/hub/questions/q-1/answer", json={"text": "Euros"}).status_code, 200)
        work = b.get("/api/bridge/work", params={"agent_id": "claude-jonas", "wait": 0}).json()
        self.assertEqual(work["answers"], [{"task_id": tid, "question_id": "q-1", "text": "Euros", "by": "sara"}])
        work = b.get("/api/bridge/work", params={"agent_id": "claude-jonas", "wait": 0}).json()
        self.assertEqual(work["answers"], [])  # delivered once
        state = maya.get("/api/hub/state").json()
        self.assertEqual(next(t for t in state["tasks"] if t["id"] == tid)["status"], "in_progress")
        self.assertEqual(state["questions"], [])

        send({"type": "done", "text": "Added the receipt line",
              "data": {"summary": "Added the receipt line", "diff": "+ line", "files": ["shop/receipt.py"],
                       "branch": "agent/H-1", "commit": "abc123", "cost_usd": 0.12, "duration_s": 42.0}})
        state = maya.get("/api/hub/state").json()
        task = next(t for t in state["tasks"] if t["id"] == tid)
        agent = next(a for a in state["agents"] if a["id"] == "claude-jonas")
        self.assertEqual(task["status"], "done")
        self.assertEqual(task["result"]["commit"], "abc123")
        self.assertEqual(task["result"]["branch"], "agent/H-1")
        self.assertEqual(agent["status"], "idle")
        types = [e["type"] for e in state["events"]]
        for expected in ("task_created", "task_assigned", "status_changed", "agent_update", "question", "answer",
                         "done"):
            self.assertIn(expected, types)
        seqs = [e["seq"] for e in state["events"]]
        self.assertTrue(all(b > a for a, b in zip(seqs, seqs[1:])))

    def test_failed_then_restart_and_cancel(self):
        _, hub, client = build()
        maya = client("maya")
        tid = maya.post("/api/hub/tasks", json={"title": "Try", "agent_id": "claude-jonas"}).json()["task_id"]
        b = bridge(client)
        maya.post(f"/api/hub/tasks/{tid}/start")
        self.assertEqual(b.get("/api/bridge/work", params={"agent_id": "claude-jonas", "wait": 0}).json()
                         ["task"]["task_id"], tid)
        b.post("/api/bridge/events", json={"agent_id": "claude-jonas", "task_id": tid, "events": [
            {"type": "claimed", "text": "", "data": {}}, {"type": "failed", "text": "", "data": {"error": "boom"}}]})
        task = next(t for t in maya.get("/api/hub/state").json()["tasks"] if t["id"] == tid)
        self.assertEqual((task["status"], task["waiting_on"]), ("needs_input", "jonas"))
        self.assertEqual(maya.post(f"/api/hub/tasks/{tid}/start").status_code, 200)
        self.assertEqual(b.get("/api/bridge/work", params={"agent_id": "claude-jonas", "wait": 0}).json()
                         ["task"]["task_id"], tid)
        self.assertEqual(maya.post(f"/api/hub/tasks/{tid}/cancel").status_code, 200)
        work = b.get("/api/bridge/work", params={"agent_id": "claude-jonas", "wait": 0}).json()
        self.assertEqual(work["cancel"], [tid])

    def test_wrong_token_is_refused(self):
        _, _, client = build()
        bad = client(token="nope")
        self.assertEqual(bad.post("/api/bridge/register", json={"agent_id": "claude-jonas", "owner": "jonas",
                                                                "kind": "claude-code"}).status_code, 403)
        self.assertEqual(bad.get("/api/bridge/work", params={"agent_id": "claude-jonas", "wait": 0}).status_code, 403)
        self.assertEqual(client().post("/api/bridge/heartbeat", json={"agent_id": "x"}).status_code, 403)
        self.assertEqual(bad.post("/api/bridge/events", json={"agent_id": "x", "task_id": "H-1",
                                                              "events": []}).status_code, 403)

    def test_new_bridge_agent_is_created(self):
        _, _, client = build()
        bridge(client, agent_id="codex-sara", owner="sara", kind="codex")
        agents = {a["id"]: a for a in client("maya").get("/api/hub/state").json()["agents"]}
        self.assertEqual(agents["codex-sara"]["owner"], "sara")
        self.assertEqual(agents["codex-sara"]["status"], "idle")


class RoleTest(unittest.TestCase):
    def test_role_refusals(self):
        _, _, client = build()
        clara, maya = client("clara"), client("maya")
        r = clara.post("/api/hub/tasks", json={"title": "Do it", "agent_id": "claude-jonas"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("error", r.json())
        self.assertEqual(client().post("/api/hub/tasks", json={"title": "x"}).status_code, 403)
        tid = maya.post("/api/hub/tasks", json={"title": "Human work", "assignee": "lena"}).json()["task_id"]
        self.assertEqual(clara.post(f"/api/hub/tasks/{tid}/start").status_code, 403)
        self.assertEqual(clara.post(f"/api/hub/tasks/{tid}/cancel").status_code, 403)
        self.assertEqual(clara.post(f"/api/hub/tasks/{tid}/assign", json={"assignee": "jonas"}).status_code, 403)
        self.assertEqual(maya.post("/api/hub/client/request", json={"request": "x"}).status_code, 403)
        self.assertEqual(clara.post("/api/hub/client/request", json={"request": "Add gift wrap"}).status_code, 200)
        state = maya.get("/api/hub/state").json()
        self.assertEqual(state["project"]["request"], "Add gift wrap")
        self.assertEqual(events_of(state, "client_request")[-1]["text"], "Add gift wrap")
        # Human task: move by hand.
        self.assertEqual(client("lena").post(f"/api/hub/tasks/{tid}/move", json={"status": "done"}).status_code, 200)
        task = next(t for t in maya.get("/api/hub/state").json()["tasks"] if t["id"] == tid)
        self.assertEqual(task["status"], "done")
        self.assertEqual(client("lena").post("/api/hub/tasks/H-9/start").status_code, 404)


class ServerTaskTest(unittest.TestCase):
    def test_pricing_task_mapped_and_client_decision_routed(self):
        _, hub, client = build(helpers.investigate_steps() + helpers.repair_steps())
        maya, jonas, clara = client("maya"), client("jonas"), client("clara")
        r = maya.post("/api/hub/tasks", json={"title": "Spend loyalty credit", "assignee": "jonas",
                                              "agent_id": "checkout", "request": helpers.PROMISE,
                                              "threshold": "60.00", "balance": "0.01", "fee": "6.00"})
        self.assertEqual(r.status_code, 200, r.text)
        tid = r.json()["task_id"]
        self.assertTrue(tid.startswith("T-"))
        state = maya.get("/api/hub/state").json()
        task = next(t for t in state["tasks"] if t["id"] == tid)
        self.assertEqual((task["executor"], task["agent_id"], task["status"]), ("server", "checkout", "up_next"))
        self.assertEqual(clara.post(f"/api/hub/tasks/{tid}/start").status_code, 403)
        r = maya.post(f"/api/hub/tasks/{tid}/start")  # runs synchronously up to the client's decision
        self.assertEqual(r.status_code, 200, r.text)
        state = maya.get("/api/hub/state").json()
        task = next(t for t in state["tasks"] if t["id"] == tid)
        self.assertEqual(task["status"], "needs_input")
        self.assertEqual(task["waiting_on"], "client")
        self.assertEqual(task["link"], "/client")
        question = task["question"]
        self.assertEqual(question["for"], "client")
        self.assertEqual(question["options"], ["Keep free delivery", "Hold release"])
        self.assertIn(question["id"], [q["id"] for q in state["questions"]])
        agent = next(a for a in state["agents"] if a["id"] == "checkout")
        self.assertEqual((agent["status"], agent["task_id"]), ("needs_input", tid))
        self.assertTrue(agent["now"])
        types = [e["type"] for e in state["events"] if e["task_id"] == tid]
        self.assertIn("task_created", types)
        self.assertIn("agent_update", types)
        self.assertIn("question", types)
        # A developer cannot answer the client's question; the client can.
        r = jonas.post(f"/api/hub/questions/{question['id']}/answer", json={"text": "Keep free delivery"})
        self.assertEqual(r.status_code, 403)
        r = clara.post(f"/api/hub/questions/{question['id']}/answer", json={"text": "Keep free delivery"})
        self.assertEqual(r.status_code, 200, r.text)
        state = maya.get("/api/hub/state").json()
        task = next(t for t in state["tasks"] if t["id"] == tid)
        self.assertEqual(task["waiting_on"], "pm")  # verified, waiting for the project manager
        self.assertIsNone(task["question"])
        self.assertTrue(any(e["type"] == "answer" and e["actor"] == "clara" for e in state["events"]))

    def test_watcher_tick_is_idempotent(self):
        _, hub, client = build()
        client("maya").post("/api/hub/seed")
        seq = hub.state()["seq"]
        hub.tick()
        hub.tick()
        self.assertEqual(hub.state()["seq"], seq)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class StreamTest(unittest.TestCase):
    def setUp(self):
        self.app, self.hub, _ = build()
        self.port = _free_port()
        config = uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning", lifespan="on",
                                timeout_graceful_shutdown=2)
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 10
        while not self.server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(self.server.started)
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)

    def _reader(self, out, stop):
        try:
            with httpx.Client(timeout=httpx.Timeout(5.0)) as c:
                with c.stream("GET", self.base + "/api/hub/stream",
                              params={"session": "s-test", "member": "jonas"}) as resp:
                    out.put(("status", resp.status_code))
                    event = None
                    for line in resp.iter_lines():
                        if stop.is_set():
                            break
                        if line.startswith("retry:"):
                            out.put(("retry", line))
                        elif line.startswith("event: "):
                            event = line[7:]
                        elif line.startswith("data: ") and event:
                            out.put((event, json.loads(line[6:])))
                            event = None
        except Exception as exc:  # noqa: BLE001 - surfaced to the test through the queue
            out.put(("error", repr(exc)))

    def _next(self, out, kind, deadline, where=None):
        while time.monotonic() < deadline:
            try:
                got = out.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            if got[0] == "error":
                self.fail(got[1])
            if got[0] == kind and (where is None or where(got[1])):
                return got[1]
        self.fail(f"no {kind} within the time limit")

    def test_stream_sends_state_then_events(self):
        out, stop = queue.Queue(), threading.Event()
        reader = threading.Thread(target=self._reader, args=(out, stop), daemon=True)
        reader.start()
        deadline = time.monotonic() + 10
        self.assertEqual(self._next(out, "status", deadline), 200)
        self._next(out, "retry", deadline)
        state = self._next(out, "state", deadline)
        self.assertIn("tasks", state)
        r = httpx.post(self.base + "/api/hub/tasks", headers={"X-Demo-User": "maya"},
                       json={"title": "Streamed task", "assignee": "lena"}, timeout=5)
        self.assertEqual(r.status_code, 200, r.text)
        event = self._next(out, "event", deadline, lambda e: e["type"] == "task_created")
        self.assertEqual(event["task_id"], r.json()["task_id"])
        self.assertGreater(event["seq"], state["seq"])
        # A throttled full state follows the change.
        later = self._next(out, "state", deadline, lambda s: any(t["id"] == event["task_id"] for t in s["tasks"]))
        self.assertIn("jonas", later["online"])  # the open stream counts as presence
        stop.set()


if __name__ == "__main__":
    unittest.main()
