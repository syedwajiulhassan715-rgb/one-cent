"use strict";
// Workspace view. Every value on screen comes from /api/workspace/state; nothing is simulated here.
// Fields the server may not send yet (agents, runs, content, task.lane, task.review, task.receipt) are optional.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SESSION = crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2);
const params = new URLSearchParams(location.search);
let me = params.get("as") || sessionStorage.getItem("oc_member") || "maya";
let S = null, conflict = null;
const open = new Set();

const STATUS = { up_next: "Up next", in_progress: "In progress", needs_input: "Needs input", done: "Done" };
const EVENT = {
  request: "Request received", assign: "Agent assigned", retry: "Run restarted",
  read_project: "Read the checkout code and the shop's promises", propose_check: "Wrote its own check",
  write_candidate: "Staged a code change", run_checks: "Ran the independent checks",
  read_content: "Read the shop content", write_content: "Staged a content change", validate_content: "Ran the content validation",
  request_decision: "Asked the client for a decision", ask_team: "Asked the team a question",
  submit_for_review: "Submitted the verified change for review", message: "Left a working note",
  decision: "Client decided", answer: "Team answered", accept: "Project manager accepted",
  nudge: "Was told to continue with a tool", cancel: "Cancelled", fake_fix: "Team tested a fake fix",
};
const euro = (c) => "€" + (c / 100).toFixed(2);
const dur = (s) => { if (s == null) return null; s = Math.round(s); return s < 60 ? s + " s" : Math.floor(s / 60) + " min " + String(s % 60).padStart(2, "0") + " s"; };
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const ago = (t) => { const s = Math.max(0, Math.round(S.now - t)); return s < 60 ? s + " s ago" : s < 3600 ? Math.floor(s / 60) + " min ago" : clock(t); };
const member = (id) => S.members.find((m) => m.id === id) || { id, name: id, role: "", title: "" };
const byRole = (role) => (S.members.find((m) => m.role === role) || { name: "the " + role }).name;
const initials = (n) => n.split(" ").map((p) => p[0]).join("").slice(0, 2);
const av = (m) => `<span class="av ${m.role === "pm" ? "pm" : m.role === "client" ? "client" : ""} ${S.online[m.id] ? "on" : ""}" title="${esc(m.name)} · ${esc(m.title)}${S.online[m.id] ? " · online" : " · not connected"}">${esc(initials(m.name))}</span>`;
const na = (v) => (v == null || v === "" ? `<span class="na">unavailable</span>` : v);
const dd = (label, value, cls = "") => `<div class="${cls}"><dt>${label}</dt><dd>${na(value)}</dd></div>`;
const isTeam = () => ["pm", "developer"].includes(member(me).role);
const isAgent = (t) => t.kind !== "human";
const isContent = (t) => t.lane === "content" || t.kind === "content";
const isLive = (t) => isAgent(t) && ["in_progress", "needs_input"].includes(t.status);
// A run is in work while it holds its file: started, not queued, and not ended waiting for a retry.
const inWork = (t) => isLive(t) && !t.queued && t.waiting_on !== "retry" && t.run_ids.length > 0;
const codes = (files) => files.map((f) => `<code>${esc(f)}</code>`).join(", ");
const pill = (t) => `<span class="tpill ${t.queued ? "queued" : t.status}">${t.queued ? "Queued" : STATUS[t.status] || esc(t.status)}</span>`;
// The run a task is on: the per-lane list when the server sends it, otherwise the single pricing run.
const runOf = (t) => (S.runs || []).find((r) => r.task_id === t.id) || (S.current_run && S.current_run.task_id === t.id ? S.current_run : null);
// The agent roster. Without one from the server it is read off the tasks; nothing is assumed about agents not seen.
function roster() {
  if (Array.isArray(S.agents)) return S.agents;
  const seen = [];
  S.tasks.filter(isAgent).forEach((t) => {
    const label = t.agent || S.kinds[t.kind] || t.kind;
    let a = seen.find((x) => x.label === label);
    if (!a) seen.push(a = { kind: t.lane || t.kind, label, target_files: [], model: S.engine.model, live: S.engine.live });
    t.target_files.forEach((f) => { if (!a.target_files.includes(f)) a.target_files.push(f); });
  });
  return seen;
}
const agentOf = (t) => roster().find((a) => (t.lane && a.kind === t.lane) || a.label === t.agent) || null;

function toast(text) { const t = $("toast"); t.textContent = text; t.classList.add("show"); clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.remove("show"), 4200); }
async function post(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Demo-User": me }, body: JSON.stringify(body || {}) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { if (data.conflict) conflict = data.conflict; else toast(data.error || "That did not work."); }
  await refresh();
  return r.ok ? data : null;
}
const act = (id, action, body) => post(`/api/workspace/tasks/${id}/${action}`, body);
// Writes a region only when its markup changed, so open menus, text selection and scroll positions survive the poll.
function put(id, html) { const el = $(id); if (el.__html !== html) { el.innerHTML = html; el.__html = html; } }

function waitingText(t) {
  const owner = member(t.assignee).name, client = byRole("client"), pm = byRole("pm");
  if (!isAgent(t)) return t.blocker || "Waiting for input";
  return { team: "The agent is waiting for an answer from the team", client: `Waiting for ${client} (client) to decide`,
    pm: t.no_change ? `Checks pass and no source change was produced. Waiting for ${pm} to close` : `Verified. Waiting for ${pm} to accept`,
    retry: t.declined ? "The agent declined this task and changed nothing" : `Run ended. ${owner} can retry or cancel` }[t.waiting_on] || "";
}
function latestText(t) {
  const run = runOf(t);
  if (t.status === "in_progress" && run && run.waiting_since) return { text: `Model is working · ${dur(S.now - run.waiting_since)}`, think: true };
  if (t.queued) return { text: `Queued behind ${t.queued.behind} for ${t.queued.file}` };
  if (t.status === "needs_input") return { text: waitingText(t) };
  if (t.status === "done" && t.outcome) return { text: t.outcome };
  if (t.latest) return { text: `${EVENT[t.latest.name] || t.latest.name}${t.latest.ok ? "" : " (refused by the server)"} · ${ago(t.latest.at)}` };
  return { text: isAgent(t) ? "Not started" : "" };
}

function renderHead() {
  const p = S.project, n = (s) => S.tasks.filter((t) => t.status === s).length, e = S.engine, c = S.content;
  put("phead", `<div class="ptitle">
      <span class="kicker">Project · ${esc(p.id)} · ${esc(p.client)}</span>
      <h1>${esc(p.name)}</h1>
      <p class="req">${p.request ? "Latest request in work: “" + esc(p.request) + "”" : "No request is in work yet. A request from the client view, or a task created here, starts it."}</p>
      <div class="facts">
        <span class="chip">${c ? "Pricing" : "Accepted"} revision ${esc(p.revision)} · ${esc(p.accepted_hash)}</span>
        ${c ? `<span class="chip">Content revision ${c.revision == null ? "unavailable" : esc(c.revision)} · ${c.accepted_hash == null ? "unavailable" : esc(String(c.accepted_hash).slice(0, 8))}</span>` : ""}
        <span class="chip ${e.verifier === "production" ? "ok" : "bad"}">Checks: deterministic verifier, not AI${e.verifier === "production" ? "" : " · missing"}</span>
        <span class="chip ${e.live ? "ok" : "warn"}">Coding agent: ${e.model ? esc(e.model) : "no model configured"}</span>
      </div>
    </div>
    <div class="tally">
      <div class="green"><b>${n("in_progress")}</b><span>In progress</span></div>
      <div class="amber"><b>${n("needs_input")}</b><span>Needs input</span></div>
      <div><b>${n("up_next")}</b><span>Up next</span></div>
      <div><b>${n("done")}</b><span>Done</span></div>
    </div>`);
  const on = S.members.filter((m) => S.online[m.id]);
  put("online", `<span class="label">${on.length} online</span>` + on.map((m) => av(m)).join(""));
}

function renderConflict() {
  if (!conflict) { put("conflict", ""); return; }
  const c = conflict;
  put("conflict", `<div class="conflict" role="alert">
    <span class="who">Not started · overlapping work</span>
    <h3>${esc(c.task)} cannot start: ${esc(c.existing_task)} is already changing <code>${esc(c.file)}</code></h3>
    <p>${esc(c.reason)}</p>
    <dl>${dd("Existing task", `${esc(c.existing_task)} · ${esc(c.existing_title)}`)}${dd("Owner", esc(c.existing_owner))}${dd("Agent", esc(c.existing_agent))}${dd("Overlapping file", `<code>${esc(c.file)}</code>`)}${dd("Current revision", c.revision)}</dl>
    <div class="acts">
      <button type="button" data-view="${esc(c.existing_task)}">View active work</button>
      <button type="button" class="primary" data-conflict="queue">Queue ${esc(c.task)} after ${esc(c.existing_task)}</button>
      <button type="button" class="ghost" data-conflict="cancel">Cancel</button>
      <span class="scope">${esc(c.scope)}</span>
    </div></div>`);
}

function renderNeeds() {
  const needs = S.tasks.filter((t) => t.status === "needs_input"), my = member(me);
  put("needs", needs.map((t) => {
    const w = isAgent(t) ? t.waiting_on : "team";
    const mine = (w === "team" && isTeam()) || (w === "client" && my.role === "client") || (w === "pm" && my.role === "pm") || (w === "retry" && isTeam());
    let title = esc(waitingText(t)), body = "", acts = "", reply = "";
    if (isAgent(t) && w === "team" && t.question) {
      title = "“" + esc(t.question.question) + "”";
      body = `Asked by the agent ${ago(t.question.asked_at)}. It is paused and continues with the answer.`;
      reply = isTeam() ? `<div class="reply">${t.question.options.map((o) => `<button type="button" data-answer="${esc(t.id)}" data-q="${esc(t.question.id)}" data-text="${esc(o)}">${esc(o)}</button>`).join("")}
        <input data-keep="ans-${esc(t.id)}" placeholder="Or write your own answer" maxlength="400"><button type="button" class="primary" data-answer="${esc(t.id)}" data-q="${esc(t.question.id)}">Send answer</button></div>`
        : `<div class="reply"><p>Only the project team can answer engineering questions.</p></div>`;
    } else if (w === "client") {
      body = "The agent found a conflict between the request and one of the shop's promises. Only the client can decide.";
      acts = `<a class="btn ${my.role === "client" ? "primary" : ""}" href="/client">${my.role === "client" ? "Review and decide" : "Open client view"}</a><a class="btn" href="/pm">See the evidence</a>`;
    } else if (w === "pm" && t.no_change) {
      body = `${t.trace && t.trace.agent_declared_no_change ? "The agent staged no edits and gave this reason: “" + esc(t.trace.rationale || "") + "”. " : "The agent restaged expressions that match the accepted code. "}The staged file is byte-identical to accepted revision ${S.project.revision}. Closing keeps that revision and creates no new one. This does not by itself show the request needed no work.`;
      acts = (my.role === "pm" ? `<button type="button" class="primary" data-act="close" data-id="${esc(t.id)}">Acknowledge and close</button>` : "") + (isContent(t) ? "" : `<a class="btn" href="/pm">Open review</a>`);
    } else if (w === "pm" && isContent(t)) {
      // Content is accepted here, next to its diff. Pricing acceptance stays in the team view.
      body = `The check passed on the agent's change to ${esc(t.target_files.join(", "))}. Acceptance is the project manager's call.`;
      acts = `<button type="button" class="${my.role === "pm" ? "primary" : ""}" data-view="${esc(t.id)}">${my.role === "pm" ? "Review the diff and accept" : "See the proposed change"}</button>`;
    } else if (w === "pm") {
      body = "The independent checks passed on the agent's change. Acceptance is the project manager's call.";
      acts = `<a class="btn ${my.role === "pm" ? "primary" : ""}" href="/pm">${my.role === "pm" ? "Review and accept" : "Open review"}</a>`;
    } else if (w === "retry") {
      body = esc(t.blocker || "");
      acts = isTeam() ? `<button type="button" class="primary" data-act="start" data-id="${esc(t.id)}">Retry</button><button type="button" class="ghost" data-act="cancel" data-id="${esc(t.id)}">Cancel task</button>` : "";
    } else {
      title = esc(t.blocker || "Needs input"); body = "Flagged on a task owned by " + esc(member(t.assignee).name) + ".";
    }
    const whom = { team: "the team", client: "the client", pm: "the project manager", retry: "the owner" }[w] || "input";
    return `<div class="need ${mine ? "mine" : ""}">${av(member(t.assignee))}
      <div class="ntext"><span class="who">${esc(t.id)} · ${mine ? "needs you" : "needs " + whom}</span>
      <h3>${title}</h3><p>${esc(t.title)}${body ? " · " + body : ""}</p></div>${acts ? `<div class="acts">${acts}</div>` : ""}${reply}</div>`;
  }).join(""));
}

// One card per protected file: who is changing it now and who is queued. Two files can be in work at once.
function renderLanes() {
  const files = [];
  const add = (f) => { if (f && !files.includes(f)) files.push(f); };
  roster().forEach((a) => (a.target_files || []).forEach(add));
  Object.keys(S.writers || {}).forEach(add);
  S.tasks.filter((t) => isAgent(t) && t.status !== "done").forEach((t) => t.target_files.forEach(add));
  if (!files.length) { put("lanes", ""); return; }
  put("lanes", `<div class="lanehead"><h2>Files in work</h2><small>one writer per file · different files run side by side</small></div><div class="lanes">` + files.map((f) => {
    const t = S.tasks.find((x) => x.id === (S.writers || {})[f]), a = roster().find((x) => (x.target_files || []).includes(f));
    const queued = S.tasks.filter((x) => x.queued && x.queued.file === f);
    const q = queued.length ? `<p class="lq">Queued next: ${queued.map((x) => `<button type="button" class="link" data-view="${esc(x.id)}">${esc(x.id)}</button> ${esc(x.title)}`).join(" · ")}</p>` : "";
    if (!t) return `<article class="lane free"><header><code>${esc(f)}</code><span class="tpill">Free</span></header>
      <p class="lnow">No task is changing this file.${a ? " " + esc(a.label) + " is idle." : ""}</p>${q}</article>`;
    const tr = t.trace || {}, l = latestText(t), owner = member(t.assignee);
    return `<article class="lane ${t.status}"><header><code>${esc(f)}</code>${pill(t)}</header>
      <div class="lwho">${av(owner)}<div><button type="button" class="link ltitle" data-view="${esc(t.id)}">${esc(t.id)} · ${esc(t.title)}</button>
        <div class="lsub">${esc(t.agent || (a && a.label) || "Agent")} · owner ${esc(owner.name)}</div></div></div>
      <p class="lnow ${l.think ? "think" : ""}">${esc(l.text)}</p>
      <div class="nums"><span>working <b>${na(dur(tr.active_seconds))}</b></span><span>model calls <b>${na(tr.model_calls)}</b></span><span>tool calls <b>${na(tr.tool_calls)}</b></span></div>${q}</article>`;
  }).join("") + `</div>`);
}

// Provider-reported cost only. "partial" means some responses carried no cost figure.
function costText(tr) {
  if (!tr || tr.cost_usd == null) return null;
  const usd = "$" + tr.cost_usd.toFixed(4);
  const lost = tr.uncertain_requests ? ` · ${tr.uncertain_requests} request${tr.uncertain_requests > 1 ? "s" : ""} got no response, any charge for ${tr.uncertain_requests > 1 ? "them" : "it"} is not included` : "";
  return (tr.cost_status === "reported" ? `${usd} · ${tr.cost_calls} observed responses` : `${usd} partial · ${tr.cost_calls} of ${tr.model_calls} responses reported a cost`) + lost;
}
function givenText(tr) {
  const g = tr.model_input; if (!g || !g.task || !g.accepted_revision) return null;
  const k = g.task, q = g.accepted_revision, part = (label, v) => v ? `${label} “${esc(v)}”` : `${label} none`;
  return [part("title", k.title), part("description", k.description), part("client request", k.client_request), part("instructions", k.team_instructions),
    `accepted revision ${q.number}${q.changed_while_task_was_queued ? ` (was ${q.number_when_task_was_queued} when queued)` : ""}`,
    `${(g.previous_decisions || []).length} earlier decision${(g.previous_decisions || []).length === 1 ? "" : "s"}`].join(" · ");
}
// What the receipt does not itemise: the split of waiting time, cost detail, and the agent's own words.
function traceBlock(t) {
  const tr = t.trace;
  if (!tr) return "";
  return `<details class="more"><summary>Run detail</summary><dl>
    ${dd("Waiting on client", dur(tr.waiting_client_seconds))}${dd("Waiting on team", dur(tr.waiting_team_seconds))}${dd("Waiting on acceptance", dur(tr.waiting_pm_seconds))}
    ${dd("API cost · provider-reported, not a billing reconciliation", costText(tr), "span3")}
    ${tr.estimate_usd != null && tr.cost_status !== "actual" ? dd("Estimate from configured prices (not billed cost)", "$" + tr.estimate_usd.toFixed(4), "span3") : ""}
    ${dd("Agent's stated reason for its change", tr.rationale ? esc(tr.rationale) : null, "span3")}
    ${dd("What the agent was given (recorded from the actual model input)", givenText(tr), "span3")}
  </dl></details>`;
}

function diffHtml(diff) {
  return `<pre class="diff">${String(diff).split("\n").filter((l) => l !== "").map((l) => {
    const cls = l.startsWith("@@") ? "hunk" : l.startsWith("+++") || l.startsWith("---") ? "ctx" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "ctx";
    return `<span class="${cls}">${esc(l)}</span>`;
  }).join("")}</pre>`;
}
// The proposed change of a content task, its validation result and, for the project manager only, acceptance.
function reviewBlock(t) {
  const r = t.review;
  if (!r) return "";
  const v = r.validation || {}, fails = Array.isArray(v.failures) ? v.failures : [];
  const changes = Array.isArray(r.changes) ? r.changes : [];
  const verdict = v.passed === true ? `<span class="verdict pass">VALIDATION PASSED</span>` : v.passed === false ? `<span class="verdict fail">VALIDATION FAILED</span>` : `<span class="na">Validation result unavailable</span>`;
  const waiting = isContent(t) && t.status === "needs_input" && t.waiting_on === "pm" && !t.no_change;
  let accept = "";
  if (waiting && r.candidate_hash && member(me).role === "pm") accept = `<button type="button" class="primary" data-accept="${esc(t.id)}" data-run="${esc(r.run_id || t.run_id || "")}" data-hash="${esc(r.candidate_hash)}">Accept this change</button><span class="scope">Accepts exactly candidate ${esc(r.candidate_hash)}. If the candidate changed, the server refuses.</span>`;
  else if (waiting) accept = `<span class="scope">Only ${esc(byRole("pm"))} (project manager) can accept this change.</span>`;
  return `<section class="review"><div class="rhead"><h4>Proposed change</h4><span>candidate ${r.candidate_hash ? `<code>${esc(r.candidate_hash)}</code>` : na(null)}</span>${verdict}</div>
    ${fails.length ? `<ul class="fails">${fails.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : ""}
    ${r.rationale ? `<p class="desc">Agent's stated reason: ${esc(r.rationale)}</p>` : ""}
    ${changes.length ? `<div class="rchanges">${changes.map((c) => `<div class="rchange"><code>${esc(c.key)}</code><p class="was">${c.before == null ? na(null) : esc(c.before)}</p><p class="now">${c.after == null ? na(null) : esc(c.after)}</p></div>`).join("")}</div>` : ""}
    <p class="scope">The automatic check covers structure and rules (keys, length, placeholders, no amounts, no markup). It does not judge meaning: whether the wording still makes the same promise is the reviewer's call.</p>
    ${r.diff ? diffHtml(r.diff) : `<p class="desc">${na(null)} · the server sent no diff for this candidate.</p>`}
    ${accept ? `<div class="acts">${accept}</div>` : ""}</section>`;
}

function taskDetail(t) {
  const team = S.members.filter((m) => ["pm", "developer"].includes(m.role));
  const active = isLive(t) && t.waiting_on !== "retry";
  let acts = "";
  if (isTeam() && t.status !== "done") {
    if (isAgent(t) && !active && !t.queued) acts += `<button type="button" class="primary" data-act="start" data-id="${esc(t.id)}">${t.run_ids.length ? "Retry with the agent" : "Start the agent"}</button>`;
    if (!isAgent(t)) acts += ["up_next", "in_progress", "done"].filter((s) => s !== t.status).map((s) => `<button type="button" data-move="${s}" data-id="${esc(t.id)}">Move to ${STATUS[s]}</button>`).join("")
      + (t.status !== "needs_input" ? `<button type="button" data-move="needs_input" data-id="${esc(t.id)}">Flag: needs input</button>` : "");
    acts += `<label class="me">Owner <select data-reassign="${esc(t.id)}">${team.map((m) => `<option value="${m.id}" ${m.id === t.assignee ? "selected" : ""}>${esc(m.name)}</option>`).join("")}</select></label>`;
    acts += `<button type="button" class="ghost" data-act="cancel" data-id="${esc(t.id)}">Cancel task</button>`;
  }
  if (isAgent(t) && !isContent(t) && t.run_id) acts += `<a class="btn" href="/pm">Open checkout receipts, diff and evidence</a>`;
  const s = t.settings;
  const about = !isAgent(t) ? `<p class="desc">A person does this task. Nothing is executed automatically.</p>`
    : `<p class="desc">Request: “${esc(t.request)}”${s ? ` · loyalty balance ${euro(s.balance)}, free delivery from ${euro(s.threshold)}, delivery fee ${euro(s.fee)}` : ""}${t.notes ? `<br>Notes for the agent: ${esc(t.notes)}` : ""}</p>`;
  return `<div class="tdetail ${isAgent(t) ? "withreceipt" : ""}">
    ${reviewBlock(t)}
    <div class="tmain">
      ${t.description && t.description !== t.request ? `<p class="desc">${esc(t.description)}</p>` : ""}
      ${about}
      ${t.outcome ? `<p class="desc"><b>${esc(t.outcome)}</b></p>` : ""}
      ${acts ? `<div class="acts">${acts}</div>` : ""}
      ${isAgent(t) ? traceBlock(t) : ""}
      <div class="log">${t.log.slice(-8).map((e) => `<div><time>${clock(e.at)}</time>${esc(e.actor)} ${esc(e.text)}</div>`).join("")}</div>
    </div>
    ${isAgent(t) ? OCReceipt.html(OCReceipt.build(t, S)) : ""}
  </div>`;
}

function renderTasks() {
  if (!S.tasks.length) { $("tasks").__order = null; put("tasks", `<p class="empty">No tasks yet. Create one here, or send a request from the client view and it appears as a task.</p>`); return; }
  const rank = { needs_input: 0, in_progress: 1, up_next: 2, done: 3 };
  const rows = [...S.tasks].sort((a, b) => rank[a.status] - rank[b.status] || a.created_at - b.created_at).map((t) => {
    const owner = member(t.assignee), l = latestText(t), a = isAgent(t) ? agentOf(t) : null;
    const live = a ? a.live : S.engine.live, model = a ? a.model : S.engine.model;
    const by = isAgent(t) ? `${esc(t.agent || (a && a.label) || S.kinds[t.kind] || "Agent")} · ${live ? "live model" : model ? "not a live model" : "no model configured"}` : "Person · no automation";
    const tr = t.trace;
    const time = isAgent(t) && tr ? dur((tr.active_seconds || 0) + (tr.waiting_client_seconds || 0) + (tr.waiting_team_seconds || 0) + (tr.waiting_pm_seconds || 0)) : (t.started_at ? dur((t.finished_at || S.now) - t.started_at) : "");
    return { id: t.id, html: `<div class="trow ${open.has(t.id) ? "isopen" : ""}" data-open="${esc(t.id)}" role="button" tabindex="0" aria-expanded="${open.has(t.id)}">
      <span class="id">${esc(t.id)}</span>
      <div class="tbody"><div class="title">${esc(t.title)}</div>
        <div class="meta">${t.target_files.length ? codes(t.target_files) + " · " : ""}${by}</div>
        ${l.text ? `<div class="latest ${l.think ? "think" : ""}">${esc(l.text)}</div>` : ""}</div>
      <div class="person">${av(owner)}<span class="n">${esc(owner.name)}</span></div>
      <div class="tstatus">${pill(t)}</div>
      <span class="time">${time || ""}</span></div>${open.has(t.id) ? taskDetail(t) : ""}` };
  });
  // One slot per task, rewritten only when that task's markup changed: a ticking timer on one task
  // does not reset the scroll position of another task's diff.
  const box = $("tasks"), order = rows.map((r) => r.id).join("|");
  if (box.__order !== order) {
    box.innerHTML = `<div class="trow thead"><span>ID</span><span>Task</span><span>Owner</span><span>Status</span><span class="time">Time</span></div>` + rows.map(() => `<div class="tslot"></div>`).join("");
    box.__order = order; box.__html = null;
  }
  const slots = box.querySelectorAll(".tslot");
  rows.forEach((r, i) => { if (slots[i].__html !== r.html) { slots[i].innerHTML = r.html; slots[i].__html = r.html; } });
}

function renderAgents() {
  const agents = roster(), ran = S.tasks.filter((t) => isAgent(t) && t.run_ids.length);
  const rows = agents.map((a) => {
    const mine = S.tasks.filter((t) => inWork(t) && agentOf(t) === a);
    return `<div class="agentrow"><span class="av ai">AI</span><div>
      <h3>${esc(a.label)}</h3>
      <div class="sub2">${a.model ? esc(a.model) : "no model configured"} · ${a.live ? "live model" : "not a live model"}${(a.target_files || []).length ? " · writes " + codes(a.target_files) : ""}</div>
      ${mine.length ? mine.map((t) => { const l = latestText(t); return `<div class="now ${l.think ? "think" : ""}"><button type="button" class="link" data-view="${esc(t.id)}">${esc(t.id)}</button> ${esc(l.text)}</div>`; }).join("") : `<div class="now idle">Idle</div>`}</div></div>`;
  }).join("");
  const last = [...ran].sort((a, b) => (b.started_at || 0) - (a.started_at || 0)).find((t) => !isContent(t) && t.trace && t.trace.verification);
  const busy = S.tasks.filter(inWork).length;
  put("agents", `<div class="cardhead"><h2>Agents</h2><small>${busy} task${busy === 1 ? "" : "s"} in work</small></div>
    ${rows || `<p class="empty">No agent task exists in this project yet. Create a coding task to start one.</p>`}
    <div class="agentrow"><span class="av check">✓</span><div><h3>Independent verifier</h3>
      <div class="sub2">A deterministic program, not AI. It re-prices 10,000 order values and fixed control orders, and must pass before a pricing change can be accepted.</div>
      <div class="now">${last ? `Latest result on <button type="button" class="link" data-view="${esc(last.id)}">${esc(last.id)}</button>: ${{ passed: "passed", failed: "failed", error: "could not run" }[last.trace.verification] || esc(last.trace.verification)}` : "Has not run yet"}</div></div></div>`);
}

function renderTeam() {
  const views = { workspace: "workspace", pm: "checkout task", client: "client view" };
  put("team", `<div class="cardhead"><h2>Team</h2><small>live presence</small></div>` + S.members.map((m) => {
    const o = S.online[m.id], mine = S.tasks.filter((t) => t.assignee === m.id && ["in_progress", "needs_input"].includes(t.status)).map((t) => t.id);
    return `<div class="member">${av(m)}<div><div class="n">${esc(m.name)}${m.id === me ? " (you)" : ""}</div><div class="r">${esc(m.title)}${mine.length ? " · owns " + mine.join(", ") : ""}</div></div>
      <div class="st ${o ? "on" : ""}">${o ? "Online" + (o.sessions > 1 ? " · " + o.sessions + " sessions" : "") + "<br>" + esc(o.views.map((v) => views[v] || v).join(", ")) : "Not connected"}</div></div>`;
  }).join(""));
}
function renderFeed() {
  put("feed", `<div class="cardhead"><h2>Activity</h2><small>from the server log</small></div><div class="feedlist">${S.feed.length ? [...S.feed].reverse().map((e) => `<div><time>${clock(e.at)}</time><b>${esc(e.actor)}</b> ${esc(e.text)}</div>`).join("") : `<p class="empty">Nothing has happened yet.</p>`}</div>`);
}

function render() {
  const a = document.activeElement;
  if (a && a.matches && a.matches("#tasks select")) return;  // do not close an open owner menu
  const keep = {}; document.querySelectorAll("[data-keep]").forEach((el) => { keep[el.dataset.keep] = el.value; });
  const focus = a && a.dataset ? a.dataset.keep : null, sel = focus ? [a.selectionStart, a.selectionEnd] : null;
  const moreOpen = new Set([...document.querySelectorAll("details.more[open]")].map((d) => d.closest(".tdetail").previousElementSibling.dataset.open));
  renderHead(); renderConflict(); renderNeeds(); renderLanes(); renderTasks(); renderAgents(); renderTeam(); renderFeed();
  document.querySelectorAll("details.more").forEach((d) => { if (moreOpen.has(d.closest(".tdetail").previousElementSibling.dataset.open)) d.open = true; });
  document.querySelectorAll("[data-keep]").forEach((el) => {
    if (keep[el.dataset.keep] != null && el.value !== keep[el.dataset.keep]) el.value = keep[el.dataset.keep];
    if (el.dataset.keep === focus && document.activeElement !== el) { el.focus(); try { el.setSelectionRange(sel[0], sel[1]); } catch (_) { /* not a text field */ } }
  });
  mark();
}
// Motion only. The poll rewrites regions, so an entrance class goes on an item only when its key was not on the
// page at the previous render; rewritten nodes of looping indicators get a phase offset so they do not restart.
let shown = null;
function mark() {
  const now = new Set(), first = shown === null, ph = `-${Math.round(performance.now() % 12000)}ms`;
  const each = (sel, key, quiet) => {
    let i = 0;
    document.querySelectorAll(sel).forEach((el) => {
      const fresh = !el.__k, k = el.__k || (el.__k = sel + "|" + key(el));
      now.add(k);
      if (fresh && !(first ? quiet : shown.has(k))) { el.style.setProperty("--i", Math.min(i++, 8)); el.classList.add("is-new"); }
    });
  };
  const text = (el, q) => { const x = q ? el.querySelector(q) : el; return x ? x.textContent : ""; };
  each(".conflict", (el) => text(el, "h3"));
  each(".need", (el) => text(el, ".who"));
  each(".lane", (el) => text(el, "header code"));
  each(".tslot > .trow", (el) => el.dataset.open);
  each(".xr", (el) => el.getAttribute("aria-label"));
  each(".feedlist > div", (el) => text(el));
  each(".tally b", (el) => [...el.parentNode.parentNode.children].indexOf(el.parentNode) + ":" + text(el), true);
  each(".tpill", (el) => { const r = el.closest("[data-open]"), l = el.closest(".lane"); return (r ? r.dataset.open : l ? text(l, "header code") : "") + ":" + el.className; }, true);
  document.querySelectorAll(".lane, .think").forEach((el) => { if (!el.__ph) { el.__ph = true; el.style.setProperty("--ph", ph); } });
  shown = now;
}
function view(id) {
  open.add(id); render();
  const row = document.querySelector(`[data-open="${CSS.escape(id)}"]`);
  if (row) row.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
}

// The new-task form follows the kinds the server offers. A content task has a title and a request, no amounts.
function syncForm() {
  const form = $("new-task"), kind = form.querySelector("[name=kind]"), content = kind.querySelector("[value=content]");
  const offered = !!(S && S.kinds && S.kinds.content);
  content.hidden = content.disabled = !offered;
  if (offered) { const a = (S.agents || []).find((x) => x.kind === "content"); if (a) content.textContent = `${a.label} (edits ${(a.target_files || []).join(", ")})`; }
  if (!offered && kind.value === "content") kind.value = "human";
  const k = kind.value;
  form.querySelector(".agentonly").hidden = k === "human";
  form.querySelector(".pricingonly").hidden = k !== "agent";
  form.querySelector(".contentonly").hidden = k !== "content";
  form.querySelectorAll(".pricingonly input").forEach((el) => { el.disabled = k !== "agent"; });  // not sent for other kinds
  form.querySelector("[name=request]").disabled = k === "human";
  $("request-label").textContent = k === "content" ? "Request the content agent implements" : "Client request the agent implements";
}

async function refresh() {
  try {
    const r = await fetch(`/api/workspace/state?session=${SESSION}&member=${encodeURIComponent(me)}&view=workspace`, { cache: "no-store" });
    if (!r.ok) { if (r.status === 403) me = "maya"; return; }
    S = await r.json();
    if (conflict && !S.writers[conflict.file]) conflict = null;  // the file is free again
    if (!$("me").options.length) {
      $("me").innerHTML = S.members.map((m) => `<option value="${m.id}">${esc(m.name)} · ${esc(m.title)}</option>`).join(""); $("me").value = me;
      document.querySelector("#new-task [name=assignee]").innerHTML = S.members.filter((m) => m.role !== "client").map((m) => `<option value="${m.id}">${esc(m.name)}</option>`).join("");
    }
    $("new-toggle").hidden = !isTeam();
    syncForm();
    render();
  } catch (_) { $("online").__html = null; $("online").innerHTML = `<span class="label">Connection lost. Retrying…</span>`; }
}

document.addEventListener("click", (e) => {
  if (e.target.closest("select,a,input,label,summary,.xr,pre")) return;
  const b = e.target.closest("[data-act],[data-move],[data-answer],[data-conflict],[data-accept],[data-view],[data-open]");
  if (!b) return;
  if (b.dataset.act) { conflict = null; act(b.dataset.id, b.dataset.act); }
  else if (b.dataset.move) {
    const note = b.dataset.move === "needs_input" ? (prompt("What input is needed?") || "") : "";
    if (b.dataset.move !== "needs_input" || note) act(b.dataset.id, "move", { status: b.dataset.move, note });
  } else if (b.dataset.answer) {
    const text = b.dataset.text || (document.querySelector(`[data-keep="ans-${b.dataset.answer}"]`) || {}).value;
    act(b.dataset.answer, "answer", { question_id: b.dataset.q, answer: text || "" });
  } else if (b.dataset.accept) { act(b.dataset.accept, "accept", { run_id: b.dataset.run, candidate_hash: b.dataset.hash }); }
  else if (b.dataset.view) { view(b.dataset.view); }
  else if (b.dataset.conflict) {
    const c = conflict; conflict = null;
    if (b.dataset.conflict === "queue") act(c.task, "queue"); else render();
  } else if (b.dataset.open) { if (open.has(b.dataset.open)) open.delete(b.dataset.open); else open.add(b.dataset.open); render(); }
});
document.addEventListener("keydown", (e) => {
  if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-open]")) { e.preventDefault(); e.target.click(); }
  if (e.key === "Enter" && e.target.matches("[data-keep^=ans-]")) e.target.nextElementSibling.click();
});
document.addEventListener("change", (e) => {
  if (e.target.dataset.reassign) { const id = e.target.dataset.reassign, v = e.target.value; e.target.blur(); act(id, "assign", { assignee: v }); }
});
$("me").addEventListener("change", (e) => { me = e.target.value; sessionStorage.setItem("oc_member", me); e.target.blur(); refresh(); });
$("new-toggle").addEventListener("click", () => { $("new-task").hidden = !$("new-task").hidden; });
$("new-cancel").addEventListener("click", () => { $("new-task").hidden = true; });
$("example").addEventListener("click", () => { document.querySelector("#new-task [name=request]").value = "Let customers spend their remaining loyalty balance at checkout, even a single cent. Keep our existing delivery rules unless I approve a change."; });
document.querySelector("#new-task [name=kind]").addEventListener("change", syncForm);
$("new-task").addEventListener("submit", async (e) => {
  e.preventDefault();
  const done = await post("/api/workspace/tasks", Object.fromEntries(new FormData(e.target).entries()));
  if (done) {
    open.add(done.task_id);
    ["title", "description", "notes", "request"].forEach((n) => { e.target.querySelector(`[name=${n}]`).value = ""; });
    $("new-task").hidden = true; refresh();
  }
});
addEventListener("pagehide", () => navigator.sendBeacon("/api/workspace/leave", new Blob([JSON.stringify({ session: SESSION, member: me })], { type: "application/json" })));
sessionStorage.setItem("oc_member", me);
refresh(); setInterval(refresh, 1000);
