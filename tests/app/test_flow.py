"""Application flow tests. The model is a scripted double. The verifier is the real protected one."""
import unittest

import helpers
from helpers import call, investigate_steps, last_tool, make_project, repair_steps, start
from app import patch
from app.project import ActionError, DECISION_QUESTION
from fastapi.testclient import TestClient
from app.server import create_app


def approve(project, run_id):
    run = project.run
    project.decide(run_id, run["decision_request"]["evidence_id"], project.inputs_version, "keep_free_delivery")


def accept(project, run_id):
    v = project.run["verification"]
    project.accept(run_id, v["hash"], v["id"])


class HappyPath(unittest.TestCase):
    def setUp(self):
        self.project = make_project(investigate_steps() + repair_steps())
        self.run_id = start(self.project)

    def test_failing_receipt_then_decision(self):
        run = self.project.run
        self.assertEqual(run["status"], "awaiting_decision")
        result = run["evidence"][run["first_failure_id"]]["result"]
        self.assertEqual((result["scanned"], result["increases"], result["comparison_failures"]), (10000, 1, 1))
        self.assertEqual(result["first_increase"]["before"]["total"], 6000)
        self.assertEqual(result["first_increase"]["after"],
                         {"subtotal": 6000, "credit": 1, "shipping": 600, "total": 6599})
        self.assertEqual(run["decision_request"]["question"], DECISION_QUESTION)
        self.assertEqual(self.project.revision, 1)
        self.assertEqual(self.project.public_state()["preview"]["with_credit"]["credit"], 0)

    def test_approve_repair_accept_changes_preview_once(self):
        approve(self.project, self.run_id)
        run = self.project.run
        self.assertEqual(run["status"], "verified")
        self.assertEqual(run["corrected"]["corrected"]["total"], 5999)
        self.assertEqual(self.project.revision, 1, "only acceptance changes the preview")
        accept(self.project, self.run_id)
        state = self.project.public_state()
        self.assertEqual((state["revision"], state["run"]["status"]), (2, "accepted"))
        self.assertEqual(state["accepted_hash"], run["verification"]["hash"], "tested hash is the accepted source")
        self.assertEqual(state["preview"]["with_credit"]["total"], 5999)
        with self.assertRaises(ActionError) as ctx:
            accept(self.project, self.run_id)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(self.project.revision, 2, "a repeat click must not apply a second change")
        self.assertEqual(len(self.project.history), 1)

    def test_hold_keeps_preview(self):
        run = self.project.run
        self.project.decide(self.run_id, run["decision_request"]["evidence_id"], self.project.inputs_version, "hold")
        self.assertEqual((run["status"], self.project.revision), ("held", 1))
        with self.assertRaises(ActionError):
            self.project.accept(self.run_id, run["candidate"]["hash"], "ver_none")
        self.assertEqual(self.project.revision, 1)

    def test_delivery_line_locked_before_approval(self):
        project = make_project(investigate_steps()[:2] + [
            lambda m: call("write_candidate", base_revision=1, rationale="sneak", replacements=[
                {"target": "credit", "expression": "min(balance, subtotal)"},
                {"target": "delivery_basis", "expression": "subtotal"}])])
        start(project)
        event = [e for e in project.run["events"] if e["name"] == "write_candidate"][0]
        self.assertFalse(event["ok"])
        self.assertIn("not authorized", event["result"]["error"])
        self.assertFalse(project.staged_path.exists(), "rejected before any write")

    def test_stale_approval_after_input_change(self):
        old = self.project.run
        evidence, version = old["decision_request"]["evidence_id"], self.project.inputs_version
        with self.assertRaises(ActionError) as ctx:  # a waiting run can no longer be replaced by a new request
            self.project.submit_request("Same again please", 6000, 2, 600)
        self.assertEqual(ctx.exception.status, 409)
        self.assertIs(self.project.run, old)
        with self.assertRaises(ActionError) as ctx:
            self.project.decide(self.run_id, evidence, version + 1, "keep_free_delivery")
        self.assertEqual(ctx.exception.status, 409)
        self.assertIsNone(old["approval"])
        self.assertEqual(self.project.revision, 1)

    def test_stale_acceptance_and_wrong_hash(self):
        approve(self.project, self.run_id)
        v = self.project.run["verification"]
        with self.assertRaises(ActionError):
            self.project.accept(self.run_id, "0" * 64, v["id"])
        self.project._write(self.project.staged_path, self.project._read(self.project.accepted_path))
        with self.assertRaises(ActionError):
            self.project.accept(self.run_id, v["hash"], v["id"])
        self.assertEqual(self.project.revision, 1)
        with self.assertRaises(ActionError):  # a verified run cannot be replaced either
            self.project.submit_request("New request", 6000, 1, 600)
        with self.assertRaises(ActionError):
            self.project.accept("run_other", v["hash"], v["id"])

    def test_fake_fixes_rejected_and_candidate_intact(self):
        approve(self.project, self.run_id)
        staged = self.project.run["candidate"]["hash"]
        for kind, key in (("disable_credit", "credit_failures"), ("free_delivery_everywhere", "delivery_failures")):
            entry = self.project.probe_fix(self.run_id, kind)
            self.assertFalse(entry["passed"], kind)
            self.assertGreater(entry["result"][key], 0)
            self.assertEqual(entry["staged_hash_after"], staged)
        entry = self.project.probe_fix(self.run_id, "one_cent_special_case")
        self.assertFalse(entry["passed"])
        self.assertTrue(entry["result"]["control_failures"], "controls catch the special case")
        self.assertEqual(self.project.run["status"], "verified")
        accept(self.project, self.run_id)


class Variations(unittest.TestCase):
    def test_fresh_threshold_and_balance(self):
        project = make_project(investigate_steps() + repair_steps())
        run_id = start(project, "A shopper has €2.43 left in rewards. Let them redeem the full balance without "
                                "changing our delivery policy.", threshold=7537, balance=243)
        result = project.run["evidence"][project.run["first_failure_id"]]["result"]
        self.assertEqual(result["increases"], 243)
        self.assertEqual(result["first_increase"]["after"]["total"], 7894)
        approve(project, run_id)
        self.assertEqual(project.run["corrected"]["corrected"]["total"], 7294)

    def test_tie_is_not_an_increase_but_still_a_decision(self):
        project = make_project(investigate_steps())
        start(project, balance=600)
        result = project.run["evidence"][project.run["first_failure_id"]]["result"]
        self.assertEqual((result["increases"], result["delivery_failures"]), (0, 600))
        self.assertEqual(project.run["status"], "awaiting_decision")

    def test_zero_fee_cannot_hide_the_delivery_question(self):
        # With a zero fee the task's own settings show no failure. The same source is checked at other
        # settings, where the delivery conflict appears, so it is not verified and the client is asked.
        project = make_project(investigate_steps())
        start(project, fee=0)
        result = project.run["evidence"][project.run["first_failure_id"]]["result"]
        self.assertIs(result["passed"], False)
        self.assertEqual([result[k] for k in ("increases", "credit_failures", "delivery_failures")], [0, 0, 0])
        self.assertGreater(result["other_settings"]["failed"], 0)
        self.assertIsNone(project.run["verification"])
        self.assertEqual(project.run["status"], "awaiting_decision")
        summary = project.run["decision_request"]["evidence_summary"]
        self.assertIs(summary["at_other_settings"], True)
        self.assertNotEqual(summary["settings"]["fee"], 0)
        self.assertGreater(summary["example"]["after"]["total"], summary["example"]["before"]["total"])

    def test_always_passing_and_misquoted_checks_rejected(self):
        project = make_project([
            lambda m: call("read_project"),
            lambda m: call("propose_check", promise_quote=helpers.PROMISE, scan_variable="subtotal",
                           comparison="after.total >= before.total - 100000", explanation="x"),
            lambda m: call("propose_check", promise_quote="Credit never hurts.", scan_variable="subtotal",
                           comparison="after.total <= before.total", explanation="x")])
        start(project)
        errors = [e["result"]["error"] for e in project.run["events"] if e["name"] == "propose_check"]
        self.assertIn("higher", errors[0])
        self.assertIn("copied exactly", errors[1])
        self.assertIsNone(project.run["check"])

    def test_disabled_credit_candidate_fails_protected_checks(self):
        project = make_project(investigate_steps(credit="0")[:4])
        start(project)
        result = project.run["evidence"][project.run["latest_evidence_id"]]["result"]
        self.assertEqual((result["increases"], result["passed"]), (0, False))
        self.assertEqual(result["credit_failures"], 10000)
        self.assertNotIn("submit_for_review", project._available(project.run))

    def test_unsupported_request_runs_no_pricing_repair(self):
        project = make_project([lambda m: call("read_project"), lambda m: {
            "role": "assistant", "content": "STOP: this is about confirmation language, not pricing. I will not edit."}])
        start(project, "Please send order confirmations in German.")
        self.assertEqual(project.run["status"], "stopped")
        self.assertIsNone(project.run["candidate"])
        self.assertFalse(project.staged_path.exists())
        self.assertTrue(project.run["message"].startswith("this is about confirmation language"))
        self.assertEqual(project.run["nudges"], 0)

    def test_model_timeout_is_visible_and_retryable(self):
        project = make_project([lambda m: call("read_project"), helpers.timeout_error()])
        run_id = start(project)
        self.assertEqual(project.run["status"], "failed")
        self.assertIn("timed out", project.run["error"])
        self.assertEqual(project.revision, 1)
        project.llm.steps = investigate_steps()
        project.assign(run_id)
        self.assertEqual(project.run["status"], "awaiting_decision")

    def test_tool_cap_and_state_gated_tools(self):
        project = make_project([lambda m: call("read_project")] * 12)
        start(project)
        self.assertEqual(project.run["status"], "failed")
        self.assertEqual(project.run["calls"], 10)
        self.assertEqual(project.llm.seen_tools[0], ["read_project"])
        self.assertEqual(project.llm.seen_tools[1], ["read_project", "ask_team", "propose_check"])

    def test_one_repair_retry_only(self):
        bad = repair_steps(basis="subtotal - credit")[:2]
        project = make_project(investigate_steps() + bad + bad + bad)
        run_id = start(project)
        approve(project, run_id)
        self.assertNotIn("write_candidate", project.llm.seen_tools[-1])
        self.assertNotEqual(project.run["status"], "verified")

    def test_checker_exception_or_broken_contract_never_passes(self):
        def crash(*a, **k):
            raise RuntimeError("boom")
        for verify in (crash, lambda *a, **k: {"passed": True}, lambda *a, **k: None):
            project = make_project(investigate_steps()[:4], verify=verify, label="production")
            start(project)
            entry = project.run["evidence"][project.run["latest_evidence_id"]]
            self.assertIn("error", entry)
            self.assertIsNone(project.run["verification"])

    def test_missing_verifier_or_model_blocks_assignment(self):
        for project in (make_project(investigate_steps(), verify=None, label="missing"), make_project(None)):
            run_id = project.submit_request("Let customers spend credit.", 6000, 1, 600)
            with self.assertRaises(ActionError):
                project.assign(run_id)
            self.assertEqual(project.run["status"], "requested")

    def test_anything_but_the_production_verifier_blocks_authority(self):
        project = make_project(investigate_steps(), verify=helpers.VERIFY, label="stand-in")
        run_id = start(project)
        self.assertFalse(project.authority_enabled)
        with self.assertRaises(ActionError) as ctx:
            approve(project, run_id)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(project.revision, 1)

    def test_preview_and_check_share_the_staged_source(self):
        project = make_project(investigate_steps() + repair_steps())
        run_id = start(project)
        approve(project, run_id)
        on_disk = project._read(project.staged_path)
        self.assertEqual(patch.source_hash(on_disk), project.run["verification"]["hash"])
        self.assertEqual(project.run["candidate"]["source"], on_disk)
        self.assertIn("+    delivery_basis = subtotal", project.run["candidate"]["diff"])


class AuditRegressions(unittest.TestCase):
    """Findings from the product audit and the first live model runs."""

    def test_prose_without_tool_call_is_nudged_then_continues(self):
        prose = lambda m: {"role": "assistant", "content": "May I change delivery_basis?"}  # noqa: E731
        steps = investigate_steps()
        project = make_project(steps[:2] + [prose] + steps[2:])
        start(project)
        self.assertEqual(project.run["status"], "awaiting_decision")
        self.assertEqual(project.run["nudges"], 1)
        self.assertIn("nudge", [e["name"] for e in project.run["events"]])

    def test_endless_prose_stops_after_two_nudges(self):
        prose = lambda m: {"role": "assistant", "content": "I think it will fail."}  # noqa: E731
        project = make_project([lambda m: call("read_project"), prose, prose, prose])
        start(project)
        self.assertEqual((project.run["status"], project.run["nudges"]), ("stopped", 2))
        self.assertIsNone(project.run["candidate"])

    def test_accepted_revision_survives_a_later_failed_run(self):
        project = make_project(investigate_steps() + repair_steps())
        run_id = start(project)
        approve(project, run_id)
        accept(project, run_id)
        accepted = project.public_state()["accepted_hash"]
        project.llm.steps = [lambda m: call("read_project"), helpers.timeout_error()]
        start(project, "Another change please")
        state = project.public_state()
        self.assertEqual(state["run"]["status"], "failed")
        self.assertEqual((state["revision"], state["accepted_hash"]), (2, accepted))
        self.assertEqual(state["history"][-1]["receipts"]["corrected"]["total"], 5999)
        self.assertEqual(state["preview"]["with_credit"]["total"], 5999)

    def test_checkout_quote_follows_the_accepted_revision(self):
        project = make_project(investigate_steps() + repair_steps())
        self.assertEqual(project.checkout_quote(6000)["with_credit"]["total"], 6000)
        run_id = start(project)
        approve(project, run_id)
        self.assertEqual(project.checkout_quote(6000)["with_credit"]["total"], 6000, "staged is not live")
        accept(project, run_id)
        quote = project.checkout_quote(6000)
        self.assertEqual((quote["with_credit"]["total"], quote["with_credit"]["shipping"]), (5999, 0))
        self.assertEqual(project.checkout_quote(5999)["with_credit"]["total"], 6598)
        for bad in (0, 10001, "6000", True):
            with self.assertRaises(ActionError):
                project.checkout_quote(bad)

    def test_key_never_appears_in_errors_state_or_repr(self):
        import httpx
        from unittest import mock
        from app import llm
        key = "xai-SECRET-KEY-0123456789"
        client = llm.ChatClient(key, model="some-model", timeout=1)
        response = httpx.Response(401, text=f'{{"error":"Incorrect API key provided: {key}"}}')
        with mock.patch.object(httpx, "post", return_value=response):
            with self.assertRaises(llm.LLMError) as ctx:
                client.complete([{"role": "user", "content": "hi"}], [])
        self.assertNotIn(key, str(ctx.exception))
        self.assertNotIn(key, repr(client) + client.label)
        project = make_project([])
        project.llm = client
        self.assertNotIn(key, __import__("json").dumps(project.public_state()))

    def test_model_is_configurable_and_env_files_are_ignored(self):
        import os
        from unittest import mock
        from app import llm
        with mock.patch.dict(os.environ, {"XAI_API_KEY": "k", "XAI_MODEL": "grok-test-model"}):
            self.assertEqual(llm.from_env().model, "grok-test-model")
        ignore = (helpers.ROOT / ".gitignore").read_text(encoding="utf-8").split()
        self.assertIn(".env", ignore)
        self.assertIn(".env.*", ignore)

    def test_responses_api_translation_round_trip(self):
        from app import llm
        transcript = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
                      call("read_project"), {"role": "tool", "tool_call_id": "c_read_project", "content": "{}"}]
        items = llm.to_responses_input(transcript)
        self.assertEqual([i.get("type", i.get("role")) for i in items],
                         ["system", "user", "function_call", "function_call_output"])
        self.assertEqual(items[2]["call_id"], items[3]["call_id"])
        message = llm.from_responses_output({"output": [
            {"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": "hello"}]},
            {"type": "function_call", "call_id": "x1", "name": "run_checks", "arguments": "{\"a\":1}"}]})
        self.assertEqual(message["content"], "hello")
        self.assertEqual(message["tool_calls"][0]["function"], {"name": "run_checks", "arguments": '{"a":1}'})


class TwoWindows(unittest.TestCase):
    """Two browser roles against one server-side revision."""

    def setUp(self):
        self.project = make_project(investigate_steps() + repair_steps())
        app = create_app(self.project)
        self.client = TestClient(app, headers={"X-Demo-Role": "client"})
        self.pm = TestClient(app, headers={"X-Demo-Role": "pm"})

    def test_shared_flow_and_role_enforcement(self):
        body = {"request": "Let customers spend their loyalty balance.", "threshold": "60.00", "balance": "0.01",
                "fee": "6.00"}
        self.assertEqual(self.pm.post("/api/client/request", json=body).status_code, 403)
        run_id = self.client.post("/api/client/request", json=body).json()["run_id"]
        self.assertEqual(self.pm.get("/api/state").json()["run"]["id"], run_id)
        self.assertEqual(self.client.post("/api/pm/assign", json={"run_id": run_id}).status_code, 403)
        self.assertEqual(self.pm.post("/api/pm/assign", json={"run_id": run_id}).status_code, 200)
        state = self.client.get("/api/state").json()
        self.assertEqual(state["run"]["status"], "awaiting_decision")
        self.assertNotIn("messages", state["run"])
        decision = {"run_id": run_id, "evidence_id": state["run"]["decision_request"]["evidence_id"],
                    "inputs_version": state["inputs_version"], "decision": "keep_free_delivery"}
        self.assertEqual(self.pm.post("/api/client/decision", json=decision).status_code, 403,
                         "the team cannot approve the client's business decision")
        self.assertEqual(self.client.post("/api/client/decision", json={**decision, "inputs_version": 99}).status_code, 409)
        self.assertEqual(self.client.post("/api/client/decision", json=decision).status_code, 200)
        state = self.pm.get("/api/state").json()
        accept_body = {"run_id": run_id, "candidate_hash": state["run"]["verification"]["hash"],
                       "verification_id": state["run"]["verification"]["id"]}
        self.assertEqual(self.client.post("/api/pm/accept", json=accept_body).status_code, 403)
        self.assertEqual(self.pm.post("/api/pm/accept", json=accept_body).status_code, 200)
        self.assertEqual(self.pm.post("/api/pm/accept", json=accept_body).status_code, 409)
        a, b = self.client.get("/api/state").json(), self.pm.get("/api/state").json()
        self.assertEqual((a["revision"], a["accepted_hash"]), (b["revision"], b["accepted_hash"]))
        self.assertEqual(a["revision"], 2)

    def test_bad_money_and_pages(self):
        body = {"request": "x", "threshold": "60.001", "balance": "0.01", "fee": "6"}
        self.assertEqual(self.client.post("/api/client/request", json=body).status_code, 400)
        self.assertIn('data-role="pm"', self.pm.get("/pm").text)
        self.assertEqual(self.client.get("/api/quote?subtotal=6000").json()["without_credit"]["total"], 6000)
        self.assertEqual(self.client.get("/api/quote?subtotal=0").status_code, 400)
        for path in ("/static/../project.py", "/ONE_CENT.md", "/.env", "/static/../../shop/pricing.py"):
            self.assertEqual(self.client.get(path).status_code, 404, path)


if __name__ == "__main__":
    unittest.main()
