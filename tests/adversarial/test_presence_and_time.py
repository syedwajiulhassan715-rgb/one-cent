"""Claims 10 and 11: presence expiry, and agent time separated from human waiting."""
import unittest
from unittest.mock import patch

from harness import coding, task_of, workspace
from app.project import ActionError
from helpers import call


class Presence(unittest.TestCase):
    def test_presence_expires_on_the_ttl_boundary_and_on_leave(self):
        now = [1000.0]
        _project, ws = workspace([], clock=lambda: now[0], presence_ttl=8)
        self.assertEqual(ws.presence(), {})
        with self.assertRaises(ActionError) as caught:
            ws.heartbeat("session-maya", "ghost")
        self.assertEqual(caught.exception.status, 403)
        ws.heartbeat("session-maya", "maya", "workspace")
        ws.heartbeat("session-jonas", "jonas", "workspace")
        ws.heartbeat("session-maya-pm", "maya", "pm")
        self.assertEqual(sorted(ws.presence()), ["jonas", "maya"])
        self.assertEqual(ws.presence()["maya"]["sessions"], 2)

        now[0] += 8  # age equal to the TTL is still inside the window
        self.assertEqual(sorted(ws.presence()), ["jonas", "maya"])
        now[0] += 0.01
        self.assertEqual(ws.presence(), {})

        ws.heartbeat("session-maya", "maya", "workspace")
        ws.heartbeat("session-maya-pm", "maya", "pm")
        now[0] += 5
        ws.heartbeat("session-maya-pm", "maya", "pm")
        now[0] += 4  # the workspace tab is 9 seconds old; the PM tab is 4 seconds old
        online = ws.presence()
        self.assertEqual(list(online), ["maya"])
        self.assertEqual(online["maya"]["sessions"], 1)
        self.assertEqual(online["maya"]["views"], ["pm"])
        ws.leave("session-maya-pm")
        self.assertEqual(ws.presence(), {})


class Timing(unittest.TestCase):
    def test_model_seconds_exclude_human_waiting(self):
        class Clock:
            def __init__(self):
                self.now = 5_000_000.0

            def __call__(self):
                return self.now

        clock = Clock()
        steps = [
            lambda _messages: call("read_project"),
            lambda _messages: call("ask_team", question="Which credit expression applies?",
                                   options=["Goods only", "Delivery too"]),
        ]
        with patch("app.project.time.time", clock):
            project, ws = workspace(steps)
            real = project.llm.complete

            def complete(messages, tools):
                clock.now += 2.5
                return real(messages, tools)

            project.llm.complete = complete
            task_id = coding(ws, notes="Ask the team which credit expression to use.")
            ws.start("jonas", task_id)
            self.assertEqual(project.run["status"], "awaiting_answer")
            clock.now += 40
            trace = task_of(ws, task_id)["trace"]
        self.assertEqual(trace["model_calls"], 2)
        self.assertEqual(trace["tool_calls"], 2)
        self.assertEqual(trace["model_seconds"], 5.0)
        self.assertEqual(trace["active_seconds"], 5.0)
        self.assertEqual(trace["waiting_team_seconds"], 40.0)
        self.assertEqual(trace["waiting_client_seconds"], 0.0)
        self.assertEqual(trace["waiting_pm_seconds"], 0.0)
        self.assertFalse(project.llm.live)


if __name__ == "__main__":
    unittest.main()
