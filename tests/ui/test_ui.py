"""UI checks for the workspace page. They use FIXTURE states under tests/ui/fixtures (invented data, no model).

Run:  py -3 -m unittest discover -s tests/ui -p "test_*.py"
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "app" / "static"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


class WorkspacePage(unittest.TestCase):
    def test_request_textarea_is_empty_by_default(self):
        area = re.search(r"<textarea name=\"request\"[^>]*>(.*?)</textarea>", read("workspace.html"), re.S)
        self.assertIsNotNone(area)
        self.assertEqual(area.group(1), "")
        self.assertNotIn(" value=", area.group(0))

    def test_form_offers_content_kind_only_when_the_server_does(self):
        html = read("workspace.html")
        self.assertRegex(html, r'<option value="content" hidden disabled>')
        self.assertIn("S.kinds.content", read("workspace.js"))

    def test_page_loads_the_receipt_before_the_workspace_script(self):
        html = read("workspace.html")
        self.assertIn('href="/static/receipt.css"', html)
        self.assertLess(html.index("/static/receipt.js"), html.index("/static/workspace.js"))

    def test_content_acceptance_sends_the_candidate_hash_and_is_pm_only(self):
        js = read("workspace.js")
        self.assertIn('act(b.dataset.accept, "accept", { run_id: b.dataset.run, candidate_hash: b.dataset.hash })', js)
        self.assertRegex(js, r'r\.candidate_hash && member\(me\)\.role === "pm"\) accept = `<button')

    def test_pricing_acceptance_and_client_decision_stay_in_their_views(self):
        js = read("workspace.js")
        self.assertNotIn("/api/pm/", js)
        self.assertNotIn("/api/client/", js)

    def test_new_event_names_are_known(self):
        for name in ("read_content", "write_content", "validate_content"):
            self.assertIn(name + ":", read("workspace.js"))

    def test_class_names_do_not_collide_with_the_shared_sheet(self):
        css = read("workspace.css") + read("receipt.css")
        for clash in (r"(?<![\w-])\.pill\b", r"(?<![\w-])\.receipt\b", r"(?<![\w-])\.agent\b"):
            self.assertIsNone(re.search(clash, css), clash)


class Fixtures(unittest.TestCase):
    def test_every_fixture_is_labelled_and_shows_the_states_it_claims(self):
        files = sorted((HERE / "fixtures").glob("*.json"))
        self.assertTrue(files)
        for path in files:
            self.assertTrue(json.loads(path.read_text(encoding="utf-8"))["fixture"].startswith("FIXTURE"), path.name)
        two = json.loads((HERE / "fixtures" / "two_lanes.json").read_text(encoding="utf-8"))
        working = [t for t in two["tasks"] if t["status"] == "in_progress" and t["kind"] != "human"]
        self.assertEqual(len({f for t in working for f in t["target_files"]}), 2)  # two files in work at once

    def test_legacy_scene_has_none_of_the_new_fields(self):
        from tests.ui.preview_server import load
        state = load("two_lanes_legacy")
        for key in ("agents", "runs", "content"):
            self.assertNotIn(key, state)
        self.assertNotIn("content", state["kinds"])
        for task in state["tasks"]:
            for key in ("lane", "review", "receipt"):
                self.assertNotIn(key, task)

    def test_preview_server_labels_the_page_and_refuses_actions(self):
        from fastapi.testclient import TestClient
        from tests.ui.preview_server import app
        client = TestClient(app)
        self.assertIn("FIXTURE DATA", client.get("/workspace").text)
        self.assertEqual(client.post("/api/workspace/tasks/T-1/accept", json={}).status_code, 409)


class ReceiptScript(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed; run `node --test tests/ui/receipt.test.js` where it is")
    def test_node_receipt_tests_pass(self):
        run = subprocess.run(["node", "--test", str(HERE / "receipt.test.js")], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout[-3000:] + run.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
