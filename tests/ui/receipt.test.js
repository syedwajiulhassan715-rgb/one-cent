"use strict";
// Tests for app/static/receipt.js against the FIXTURE states in tests/ui/fixtures (invented data, not real runs).
// Run: node --test tests/ui/receipt.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const R = require("../../app/static/receipt.js");

const load = (name) => JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", name + ".json"), "utf8"));
const two = load("two_lanes"), review = load("content_review");
const task = (state, id) => state.tasks.find((t) => t.id === id);
const text = (html) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

test("fixtures are labelled as fixtures", () => {
  for (const s of [two, review]) assert.match(s.fixture, /^FIXTURE/);
});

test("a server receipt is shown as sent, with every contract field present", () => {
  const t = task(two, "T-6"), m = R.build(t, two);
  assert.equal(m.source, "server");
  for (const k of R.FIELDS) assert.ok(k in m, k);
  for (const k of R.FIELDS) assert.deepEqual(m[k], t.receipt[k], k);
  const out = text(R.html(m));
  for (const s of ["T-6", "run-0005", "attempt 2", "9c41d07a55e1", "PASSED", "Clara Brandt", "Maya Okafor", "41,250", "5,630", "$0.0934", "5 min 11 s", "6 min 19 s", "Accepted as revision 2", "Run ended"]) assert.ok(out.includes(s), s);
  assert.ok(!out.includes("unavailable"));
});

test("null prints as unavailable and is never replaced by a guess", () => {
  const t = task(two, "T-2"), m = R.build(t, two), out = text(R.html(m));
  assert.equal(m.result_revision, null); assert.equal(m.candidate_hash, null); assert.equal(m.finished_at, null);
  assert.ok(m.open); assert.ok(out.includes("Run open"));
  for (const label of ["Result revision", "Candidate", "Finished", "Outcome"]) assert.match(out, new RegExp(label + "\\s+unavailable", "i"), label);
  assert.ok(!R.html(m).includes("xr-bars"), "no barcode without a candidate hash");
});

test("a partly missing server receipt still renders", () => {
  const t = { id: "T-9", title: "x", run_ids: [], receipt: { task_id: "T-9", title: "x" } };
  const m = R.build(t, two), out = text(R.html(m));
  assert.deepEqual(m.human_gates, []); assert.equal(m.check.status, null); assert.equal(m.cost_usd, null);
  assert.match(out, /API cost\s+unavailable/); assert.match(out, /Model calls\s+unavailable/);
});

test("without task.receipt the receipt is built from trace and log only", () => {
  const t = task(two, "T-8");
  assert.equal(t.receipt, undefined);
  const m = R.build(t, two), out = text(R.html(m));
  assert.equal(m.source, "derived");
  assert.equal(m.model_calls, t.trace.model_calls); assert.equal(m.tool_calls, t.trace.tool_calls);
  assert.equal(m.active_seconds, t.trace.active_seconds); assert.equal(m.check.status, "failed");
  assert.equal(m.tokens_in, null); assert.equal(m.cost_usd, null); assert.equal(m.result_revision, null);
  assert.deepEqual(m.human_gates.map((g) => g.name), ["Jonas Weber", "Jonas Weber"]);  // Server lines are not people
  assert.match(out, /Tokens in\s+unavailable/); assert.match(out, /API cost\s+unavailable/);
  assert.ok(out.includes("Built from this run's trace and the task log"));
});

test("a task with no run gets a stub, not invented figures", () => {
  const t = task(two, "T-4"), m = R.build(t, two), html = R.html(m);
  assert.equal(m.source, "empty");
  assert.ok(text(html).includes("No run yet"));
  assert.ok(!/\$\d/.test(html) && !html.includes("Model calls"));
});

test("partial cost is labelled partial", () => {
  const out = text(R.html(R.build(task(two, "T-1"), two)));
  assert.ok(out.includes("$0.0412 partial")); assert.ok(out.includes("Some responses reported no cost"));
});

test("content receipts name their own check and escape state text", () => {
  const out = text(R.html(R.build(task(review, "T-1"), review)));
  assert.ok(out.includes("Content validation")); assert.ok(out.includes("PASSED")); assert.ok(out.includes("a71f3c0de442"));
  const evil = { id: "T-1", title: "<img src=x onerror=1>", run_ids: [], receipt: { task_id: "T-1", title: "<img src=x onerror=1>", outcome: "<b>x</b>" } };
  assert.ok(!R.html(R.build(evil, review)).includes("<img"));
});
