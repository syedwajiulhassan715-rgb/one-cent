"""Per-task transcript in done / failed event data (FakeDriver against the in-process fake hub).

Run: python -m unittest discover -s tests/bridge -p "test_transcript.py" -v
"""
from __future__ import annotations

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from bridge import protocol  # noqa: E402
from bridge.drivers.fake import NOTE_FILE, FakeDriver  # noqa: E402
from test_core import BridgeTestCase, brief  # noqa: E402


class TestTranscriptOnDone(BridgeTestCase):
    def test_done_carries_every_update_and_the_question(self):
        def answer(hub, ev):
            if ev["type"] == "question":
                hub.push(answers={"task_id": ev["task_id"], "question_id": ev["data"]["question_id"],
                                  "text": "approved", "by": "maya"})

        self.hub.on_event = answer
        self.hub.push(tasks=brief())
        # 8 quick steps with the real throttle: live posts drop some updates, the transcript must not
        r = self.runner(driver=FakeDriver(step_delay=0.0, steps=10), post_interval=0.5)
        self.assertEqual(self.run_once(r), 0)
        done = next(e for e in self.hub.events if e["type"] == "done")
        tr = done["data"]["transcript"]
        texts = [x["text"] for x in tr]
        expected = (["Fake agent: reading the task brief", f"Fake agent: wrote {NOTE_FILE}"]
                    + [f"Fake agent: working, step {i}" for i in range(1, 9)]
                    + ["Fake agent: applying the team's answer"])
        self.assertEqual(texts, expected)
        self.assertEqual(tr[1]["tool"], "Write")
        self.assertEqual(tr[1]["file"], NOTE_FILE)
        self.assertTrue(all(isinstance(x["t"], float) and x["t"] >= 0 for x in tr))
        self.assertEqual(done["data"]["transcript_dropped"], 0)
        live = [e for e in self.hub.events if e["type"] == "agent_update"]
        self.assertLess(len(live), len(expected) + 1, "live updates should still be throttled")

        qs = done["data"]["questions"]
        self.assertEqual(len(qs), 1)
        self.assertIn("approved", qs[0]["options"])
        self.assertEqual(qs[0]["answer"], "approved")
        self.assertEqual(qs[0]["by"], "maya")
        self.assertEqual(qs[0]["for"], "jonas")
        self.assertIsNotNone(qs[0]["answered_t"])
        self.assertGreaterEqual(qs[0]["answered_t"], qs[0]["asked_t"])


class TestTranscriptOnFailed(BridgeTestCase):
    def test_failed_carries_transcript(self):
        self.hub.push(tasks=brief())
        r = self.runner(driver=FakeDriver(step_delay=0.0, fail=True))
        self.run_once(r)
        failed = next(e for e in self.hub.events if e["type"] == "failed")
        self.assertIn("simulated failure", failed["data"]["error"])
        self.assertEqual([x["text"] for x in failed["data"]["transcript"]], ["Fake agent: reading the task brief"])
        self.assertEqual(failed["data"]["questions"], [])


class TestTranscriptCaps(unittest.TestCase):
    def test_entry_cap_keeps_newest(self):
        t = protocol.Transcript()
        for i in range(250):
            t.add(f"line {i}", tool="Think")
        d = t.data()
        self.assertLessEqual(len(d["transcript"]), protocol.TRANSCRIPT_MAX_ENTRIES)
        self.assertEqual(d["transcript"][-1]["text"], "line 249")
        self.assertEqual(d["transcript_dropped"], 250 - len(d["transcript"]))

    def test_byte_cap(self):
        t = protocol.Transcript()
        for i in range(200):
            t.add(f"{i} " + "x" * 500, tool="Bash", file="some/long/path.py")
        d = t.data()
        size = len(json.dumps(d["transcript"], ensure_ascii=False).encode("utf-8"))
        self.assertLessEqual(size, protocol.TRANSCRIPT_MAX_BYTES)
        self.assertTrue(d["transcript"][-1]["text"].startswith("199 "))
        self.assertGreater(d["transcript_dropped"], 0)
        self.assertLessEqual(max(len(x["text"]) for x in d["transcript"]), protocol.TEXT_MAX)

    def test_events_without_transcript_are_unchanged(self):
        self.assertEqual(protocol.failed("x"), {"type": "failed", "text": "x", "data": {"error": "x"}})
        self.assertNotIn("transcript", protocol.done("s", "", [], None, None, None, None)["data"])


if __name__ == "__main__":
    unittest.main()
