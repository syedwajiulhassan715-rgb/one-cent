"use strict";
// Task execution receipt. One per agent task. Every figure comes from the workspace state: task.receipt when
// the server sends it, otherwise task.trace and task.log. Nothing is estimated here; a missing value is null
// and prints as "unavailable". Works in the browser (window.OCReceipt) and in node (tests/ui).
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api; else root.OCReceipt = api;
})(typeof self !== "undefined" ? self : this, function () {
  const FIELDS = ["task_id", "title", "agent", "model", "live", "target_files", "files_changed", "base_revision",
    "result_revision", "candidate_hash", "check", "human_gates", "model_calls", "tool_calls", "tokens_in", "tokens_out",
    "cost_usd", "cost_status", "active_seconds", "waiting_seconds", "started_at", "finished_at", "outcome"];
  const ROLE = { client: "Client", pm: "Project manager", developer: "Developer" };
  const CHECK = { verifier: "Independent verifier", content_validation: "Content validation" };
  const STATUS = { passed: "PASSED", failed: "FAILED", error: "COULD NOT RUN" };

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const missing = (v) => v === null || v === undefined || v === "";
  const num = (v) => (typeof v === "number" && isFinite(v) ? v : null);
  const dur = (s) => { if (num(s) == null) return null; s = Math.round(s); return s < 60 ? s + " s" : Math.floor(s / 60) + " min " + String(s % 60).padStart(2, "0") + " s"; };
  const clock = (t) => (num(t) == null ? null : new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
  const count = (v) => (num(v) == null ? null : v.toLocaleString("en-US"));
  const sum = (...xs) => (xs.some((x) => num(x) == null) ? null : xs.reduce((a, b) => a + b, 0));

  // The receipt for one task, with every contract field present (null when the state does not carry it).
  function build(task, state) {
    const sent = task && task.receipt;
    if (sent && typeof sent === "object") {
      const m = {};
      FIELDS.forEach((k) => { m[k] = sent[k] === undefined ? null : sent[k]; });
      m.check = Object.assign({ kind: null, status: null, summary: null }, sent.check || {});
      m.human_gates = Array.isArray(sent.human_gates) ? sent.human_gates : [];
      m.source = "server";
      return finish(m, task);
    }
    const tr = task.trace || null, members = (state && state.members) || [];
    const m = {
      task_id: task.id ?? null, title: task.title ?? null, agent: task.agent ?? null,
      model: tr ? tr.model ?? null : null, live: tr && typeof tr.live === "boolean" ? tr.live : null,
      target_files: Array.isArray(task.target_files) ? task.target_files : null,
      files_changed: tr && Array.isArray(tr.files_changed) ? tr.files_changed : null,
      base_revision: task.base_revision ?? null, result_revision: null,
      candidate_hash: (task.review && task.review.candidate_hash) || (tr && tr.verified_hash) || null,
      check: { kind: null, status: tr ? tr.verification ?? null : null, summary: null },
      // People only: a log line counts as a gate when its actor is a named member of the project.
      human_gates: (task.log || []).map((e) => { const who = members.find((p) => p.name === e.actor); return who ? { role: who.role, name: who.name, action: e.text, at: e.at } : null; }).filter(Boolean),
      model_calls: tr ? num(tr.model_calls) : null, tool_calls: tr ? num(tr.tool_calls) : null,
      tokens_in: tr ? num(tr.tokens_in) : null, tokens_out: tr ? num(tr.tokens_out) : null,
      cost_usd: tr ? num(tr.cost_usd) : null, cost_status: tr ? tr.cost_status ?? null : null,
      active_seconds: tr ? num(tr.active_seconds) : null,
      waiting_seconds: tr ? sum(tr.waiting_client_seconds, tr.waiting_team_seconds, tr.waiting_pm_seconds) : null,
      started_at: task.started_at ?? null, finished_at: task.finished_at ?? null, outcome: task.outcome ?? null,
      source: tr ? "derived" : "empty",
    };
    return finish(m, task);
  }
  function finish(m, task) {
    m.run_id = task.run_id ?? null;
    m.attempts = Array.isArray(task.run_ids) ? task.run_ids.length : 0;
    m.open = missing(m.finished_at);
    return m;
  }

  function costText(m) {
    if (num(m.cost_usd) == null) return null;
    return "$" + m.cost_usd.toFixed(4) + (m.cost_status === "partial" ? " partial" : "");
  }
  function costNote(m) {
    if (num(m.cost_usd) == null) return "No response carried a cost figure.";
    if (m.cost_status === "partial") return "Some responses reported no cost. Reported by the provider; not a billing reconciliation.";
    if (m.cost_status === "reported") return "Reported by the provider; not a billing reconciliation.";
    return missing(m.cost_status) ? "Cost status unavailable." : "Cost status: " + m.cost_status + ".";
  }
  // A strip of bars drawn from the candidate hash itself, so two different candidates never look alike.
  function bars(hash) {
    const hex = String(hash).toLowerCase().replace(/[^0-9a-f]/g, "");
    if (!hex) return "";
    return `<div class="xr-bars" aria-hidden="true">${[...hex].map((c) => { const d = parseInt(c, 16); return `<i style="width:${1 + (d & 3)}px;margin-right:${1 + (d >> 2)}px"></i>`; }).join("")}</div>`;
  }

  function html(m) {
    const v = (x) => (missing(x) ? `<b class="xr-na">unavailable</b>` : `<b>${esc(x)}</b>`);
    const row = (label, value, cls = "") => `<div class="xr-row ${cls}"><span>${label}</span><i></i>${v(value)}</div>`;
    const list = (xs) => (xs == null ? null : xs.length ? xs.join(", ") : "none");
    const live = m.live === true ? "live model" : m.live === false ? "not a live model" : null;
    const st = m.check.status, kind = missing(m.check.kind) ? "Check" : CHECK[m.check.kind] || String(m.check.kind).replace(/_/g, " ");
    const stamp = missing(st) ? "" : `<span class="xr-stamp ${st === "passed" ? "ok" : "bad"}">${esc(STATUS[st] || st)}</span>`;
    if (m.source === "empty") {
      return `<article class="xr open" aria-label="Task execution receipt for ${esc(m.task_id)}">
        <header><span class="xr-brand">One Cent</span><h4>Task execution receipt</h4><span class="xr-id">${esc(m.task_id)}</span></header>
        <p class="xr-title">${esc(m.title)}</p>
        ${row("Agent", m.agent)}${row("Target", list(m.target_files))}
        <p class="xr-foot">No run yet. Nothing has been executed for this task, so there is nothing to itemise.</p>
      </article>`;
    }
    const gates = m.human_gates.length
      ? m.human_gates.map((g) => `<div class="xr-gate"><div class="xr-row"><span>${esc(ROLE[g.role] || g.role || "Person")}</span><i></i>${v(g.name)}</div>
          <p>${missing(g.action) ? `<span class="xr-na">action unavailable</span>` : esc(g.action)} · ${missing(clock(g.at)) ? `<span class="xr-na">time unavailable</span>` : esc(clock(g.at))}</p></div>`).join("")
      : `<p class="xr-none">No person has acted on this run yet.</p>`;
    return `<article class="xr ${m.open ? "open" : "ended"}" aria-label="Task execution receipt for ${esc(m.task_id)}">
      <header><span class="xr-brand">One Cent</span><h4>Task execution receipt</h4>
        <span class="xr-id">${esc(m.task_id)}${m.run_id ? " · " + esc(m.run_id) : ""}${m.attempts > 1 ? " · attempt " + m.attempts : ""}</span>
        <span class="xr-state">${m.open ? "Run open" : "Run ended"}</span></header>
      <p class="xr-title">${esc(m.title)}</p>
      <section>${row("Agent", m.agent)}${row("Model", m.model)}${row("Model type", live)}</section>
      <section>${row("Target", list(m.target_files))}${row("Changed", list(m.files_changed))}
        ${row("Base revision", m.base_revision)}${row("Result revision", m.result_revision)}${row("Candidate", m.candidate_hash)}</section>
      <section class="xr-check"><div class="xr-row"><span>${esc(kind)}</span><i></i>${stamp || `<b class="xr-na">unavailable</b>`}</div>
        ${missing(m.check.summary) ? "" : `<p>${esc(m.check.summary)}</p>`}</section>
      <section><h5>Human gates</h5>${gates}</section>
      <section>${row("Model calls", count(m.model_calls))}${row("Tool calls", count(m.tool_calls))}
        ${row("Tokens in", count(m.tokens_in))}${row("Tokens out", count(m.tokens_out))}
        ${row("Agent working", dur(m.active_seconds))}${row("Waiting on people", dur(m.waiting_seconds))}
        ${row("Started", clock(m.started_at))}${row("Finished", clock(m.finished_at))}</section>
      <section class="xr-total">${row("API cost", costText(m))}<p>${esc(costNote(m))}</p></section>
      <section class="xr-outcome"><h5>Outcome</h5><p>${missing(m.outcome) ? `<span class="xr-na">unavailable</span>` : esc(m.outcome)}</p></section>
      ${missing(m.candidate_hash) ? "" : bars(m.candidate_hash) + `<p class="xr-hash">${esc(m.candidate_hash)}</p>`}
      <p class="xr-foot">${m.source === "server" ? "Itemised by the server for this task." : "Built from this run's trace and the task log. The server sent no receipt record."}</p>
    </article>`;
  }

  return { build, html, costText, dur, FIELDS };
});
