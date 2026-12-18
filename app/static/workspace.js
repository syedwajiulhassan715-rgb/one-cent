"use strict";
// Workspace view. Every value on screen comes from /api/workspace/state; nothing is simulated here.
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
const initials = (n) => n.split(" ").map((p) => p[0]).join("").slice(0, 2);
const av = (m) => `<span class="av ${m.role === "pm" ? "pm" : m.role === "client" ? "client" : ""} ${S.online[m.id] ? "on" : ""}" title="${esc(m.name)} · ${esc(m.title)}${S.online[m.id] ? " · online" : " · not connected"}">${esc(initials(m.name))}</span>`;
const dd = (label, value, cls = "") => `<div class="${cls}"><dt>${label}</dt><dd class="${value == null || value === "" ? "na" : ""}">${value == null || value === "" ? "unavailable" : value}</dd></div>`;
const isTeam = () => ["pm", "developer"].includes(member(me).role);

function toast(text) { const t = $("toast"); t.textContent = text; t.classList.add("show"); clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.remove("show"), 4200); }
async function post(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Demo-User": me }, body: JSON.stringify(body || {}) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { if (data.conflict) conflict = data.conflict; else toast(data.error || "That did not work."); }
  await refresh();
  return r.ok ? data : null;
}
const act = (id, action, body) => post(`/api/workspace/tasks/${id}/${action}`, body);

function waitingText(t) {
  const owner = member(t.assignee).name, client = S.members.find((m) => m.role === "client").name, pm = S.members.find((m) => m.role === "pm").name;
  if (t.kind === "human") return t.blocker || "Waiting for input";
  return { team: "The agent is waiting for an answer from the team", client: `Waiting for ${client} (client) to decide`,
    pm: t.no_change ? `Checks pass and no source change was produced. Waiting for ${pm} to close` : `Verified. Waiting for ${pm} to accept`,
    retry: t.declined ? "The agent declined this task and changed nothing" : `Run ended. ${owner} can retry or cancel` }[t.waiting_on] || "";
}
function latestText(t) {
  const run = S.current_run;
  if (t.status === "in_progress" && run && run.task_id === t.id && run.waiting_since) return { text: `Model is working · ${dur(S.now - run.waiting_since)}`, think: true };
  if (t.queued) return { text: `Queued behind ${t.queued.behind} for ${t.queued.file}` };
  if (t.status === "needs_input") return { text: waitingText(t) };
  if (t.status === "done" && t.outcome) return { text: t.outcome };
  if (t.latest) return { text: `${EVENT[t.latest.name] || t.latest.name}${t.latest.ok ? "" : " (refused by the server)"} · ${ago(t.latest.at)}` };
  return { text: t.kind === "agent" ? "Not started" : "" };
}

function renderHead() {
  const p = S.project, n = (s) => S.tasks.filter((t) => t.status === s).length, e = S.engine;
  $("phead").innerHTML = `<div>
      <span class="kicker">Project · ${esc(p.id)} · ${esc(p.client)}</span>
      <h1>${esc(p.name)}</h1>
      <p class="req">${p.request ? "Latest request in work: “" + esc(p.request) + "”" : "No request is in work yet. A request from the client view, or a task created here, starts it."}</p>
      <div class="facts">
        <span class="chip">Accepted revision ${p.revision} · ${esc(p.accepted_hash)}</span>
        <span class="chip ${e.verifier === "production" ? "ok" : "bad"}">Checks: deterministic verifier, not AI${e.verifier === "production" ? "" : " · missing"}</span>
        <span class="chip ${e.live ? "ok" : "warn"}">Coding agent: ${e.model ? esc(e.model) : "no model configured"}</span>
      </div>
    </div>
    <div class="tally">
      <div class="green"><b>${n("in_progress")}</b><span>In progress</span></div>
      <div class="amber"><b>${n("needs_input")}</b><span>Needs input</span></div>
      <div><b>${n("up_next")}</b><span>Up next</span></div>
      <div><b>${n("done")}</b><span>Done</span></div>
    </div>`;
  const on = S.members.filter((m) => S.online[m.id]);
  $("online").innerHTML = `<span class="label">${on.length} online</span>` + on.map((m) => av(m)).join("");
}

function renderConflict() {
  if (!conflict) { $("conflict").innerHTML = ""; return; }
  const c = conflict;
  $("conflict").innerHTML = `<div class="conflict" role="alert">
    <span class="who">Not started · overlapping work</span>
    <h3>${esc(c.task)} cannot start: ${esc(c.existing_task)} is already changing <code>${esc(c.file)}</code></h3>
    <p>${esc(c.reason)}</p>
    <dl>${dd("Existing task", `${esc(c.existing_task)} · ${esc(c.existing_title)}`)}${dd("Owner", esc(c.existing_owner))}${dd("Agent", esc(c.existing_agent))}${dd("Overlapping file", `<code>${esc(c.file)}</code>`)}${dd("Current revision", c.revision)}</dl>
    <div class="acts">
      <button type="button" data-conflict="view">View active work</button>
      <button type="button" class="primary" data-conflict="queue">Queue ${esc(c.task)} after ${esc(c.existing_task)}</button>
      <button type="button" class="ghost" data-conflict="cancel">Cancel</button>
      <span class="scope">${esc(c.scope)}</span>
    </div></div>`;
}

function renderNeeds() {
  const needs = S.tasks.filter((t) => t.status === "needs_input"), my = member(me);
  $("needs").innerHTML = needs.map((t) => {
    const w = t.kind === "human" ? "team" : t.waiting_on;
    const mine = (w === "team" && isTeam()) || (w === "client" && my.role === "client") || (w === "pm" && my.role === "pm") || (w === "retry" && isTeam());
    let title = esc(waitingText(t)), body = "", acts = "", reply = "";
    if (t.kind === "agent" && w === "team" && t.question) {
      title = "“" + esc(t.question.question) + "”";
      body = `Asked by the coding agent ${ago(t.question.asked_at)}. It is paused and continues with the answer.`;
      reply = isTeam() ? `<div class="reply">${t.question.options.map((o) => `<button type="button" data-answer="${esc(t.id)}" data-q="${esc(t.question.id)}" data-text="${esc(o)}">${esc(o)}</button>`).join("")}
        <input data-keep="ans-${esc(t.id)}" placeholder="Or write your own answer" maxlength="400"><button type="button" class="primary" data-answer="${esc(t.id)}" data-q="${esc(t.question.id)}">Send answer</button></div>`
        : `<div class="reply"><p>Only the project team can answer engineering questions.</p></div>`;
    } else if (w === "client") {
      body = "The agent found a conflict between the request and one of the shop's promises. Only the client can decide.";
      acts = `<a class="btn ${my.role === "client" ? "primary" : ""}" href="/client">${my.role === "client" ? "Review and decide" : "Open client view"}</a><a class="btn" href="/pm">See the evidence</a>`;
    } else if (w === "pm" && t.no_change) {
      body = `${t.trace && t.trace.agent_declared_no_change ? "The agent staged no edits and gave this reason: “" + esc(t.trace.rationale || "") + "”. " : "The agent restaged expressions that match the accepted code. "}The staged file is byte-identical to accepted revision ${S.project.revision}. Closing keeps that revision and creates no new one. This does not by itself show the request needed no work.`;
      acts = (my.role === "pm" ? `<button type="button" class="primary" data-act="close" data-id="${esc(t.id)}">Acknowledge and close</button>` : "") + `<a class="btn" href="/pm">Open review</a>`;
    } else if (w === "pm") {
      body = "The independent checks passed on the agent's change. Acceptance is the project manager's call.";
      acts = `<a class="btn ${my.role === "pm" ? "primary" : ""}" href="/pm">${my.role === "pm" ? "Review and accept" : "Open review"}</a>`;
    } else if (w === "retry") {
      body = esc(t.blocker || "");
      acts = isTeam() ? `<button type="button" class="primary" data-act="start" data-id="${esc(t.id)}">Retry</button><button type="button" class="ghost" data-act="cancel" data-id="${esc(t.id)}">Cancel task</button>` : "";
    } else {
      title = esc(t.blocker || "Needs input"); body = "Flagged on a task owned by " + esc(member(t.assignee).name) + ".";
    }
    const whom = { team: "the team", client: "the client", pm: "the project manager", retry: "the owner" }[w];
    return `<div class="need ${mine ? "mine" : ""}">${av(member(t.assignee))}
      <div><span class="who">${esc(t.id)} · ${mine ? "needs you" : "needs " + whom}</span>
      <h3>${title}</h3><p>${esc(t.title)}${body ? " · " + body : ""}</p></div><div class="acts">${acts}</div>${reply}</div>`;
  }).join("");
}

// Provider-reported cost only. "partial" means some responses carried no cost figure.
function costText(tr) {
  if (!tr || tr.cost_usd == null) return null;
  const usd = "$" + tr.cost_usd.toFixed(4);
  const lost = tr.uncertain_requests ? ` · ${tr.uncertain_requests} request${tr.uncertain_requests > 1 ? "s" : ""} got no response, any charge for ${tr.uncertain_requests > 1 ? "them" : "it"} is not included` : "";
  return (tr.cost_status === "reported" ? `${usd} · ${tr.cost_calls} observed responses` : `${usd} partial · ${tr.cost_calls} of ${tr.model_calls} responses reported a cost`) + lost;
}
function givenText(tr) {
  const g = tr.model_input; if (!g) return "The agent has not read the task yet";
  const k = g.task, q = g.accepted_revision, part = (label, v) => v ? `${label} “${esc(v)}”` : `${label} none`;
  return [part("title", k.title), part("description", k.description), part("client request", k.client_request), part("instructions", k.team_instructions),
    `accepted revision ${q.number}${q.changed_while_task_was_queued ? ` (was ${q.number_when_task_was_queued} when queued)` : ""}`,
    `${g.previous_decisions.length} earlier decision${g.previous_decisions.length === 1 ? "" : "s"}`].join(" · ");
}

function traceBlock(t) {
  const tr = t.trace;
  if (t.kind !== "agent") return "";
  if (!tr) return `<p class="desc">No run yet. Execution data appears here once the agent has started.</p>`;
  const tokens = tr.tokens_in == null ? null : `${tr.tokens_in.toLocaleString()} in · ${tr.tokens_out.toLocaleString()} out`;
  const cost = costText(tr);
  const verification = { passed: "Passed · 10,000 order values and control orders", failed: "Failed on the latest candidate", error: "Check could not run" }[tr.verification];
  return `<dl>
    ${dd("Owner", esc(member(t.assignee).name))}${dd("Agent · model", esc(tr.model || ""))}
    ${dd("Agent working", dur(tr.active_seconds))}${dd("Model calls · tool calls", `${tr.model_calls} · ${tr.tool_calls}`)}
    ${dd("Waiting on client", dur(tr.waiting_client_seconds))}${dd("Waiting on team", dur(tr.waiting_team_seconds))}
    ${dd("Waiting on acceptance", dur(tr.waiting_pm_seconds))}${dd("Tokens (reported by provider)", tokens)}
    ${dd("API cost · provider-reported, not a billing reconciliation", cost)}${dd("Files changed", tr.files_changed.length ? tr.files_changed.map((f) => `<code>${esc(f)}</code>`).join(", ") : tr.no_change ? "None · staged source is identical to the accepted revision" : "None yet")}
    ${dd("Independent verification", verification || "Not run yet")}${dd("Run", `<code>${esc(t.run_id || "")}</code>${t.run_ids.length > 1 ? " · attempt " + t.run_ids.length : ""}`)}
    ${dd("Agent's stated reason for its change", tr.rationale ? esc(tr.rationale) : "None yet", "span2")}
    ${dd("What the agent was given (recorded from the actual model input)", givenText(tr), "span2")}
    ${tr.estimate_usd != null && tr.cost_status !== "actual" ? dd("Estimate from configured prices (not billed cost)", "$" + tr.estimate_usd.toFixed(4), "span2") : ""}
  </dl>`;
}

function taskDetail(t) {
  const team = S.members.filter((m) => ["pm", "developer"].includes(m.role));
  const active = t.kind === "agent" && ["in_progress", "needs_input"].includes(t.status) && t.waiting_on !== "retry";
  let acts = "";
  if (isTeam() && t.status !== "done") {
    if (t.kind === "agent" && !active && !t.queued) acts += `<button type="button" class="primary" data-act="start" data-id="${esc(t.id)}">${t.run_ids.length ? "Retry with the coding agent" : "Start the coding agent"}</button>`;
    if (t.kind === "human") acts += ["up_next", "in_progress", "done"].filter((s) => s !== t.status).map((s) => `<button type="button" data-move="${s}" data-id="${esc(t.id)}">Move to ${STATUS[s]}</button>`).join("")
      + (t.status !== "needs_input" ? `<button type="button" data-move="needs_input" data-id="${esc(t.id)}">Flag: needs input</button>` : "");
    acts += `<label class="me">Owner <select data-reassign="${esc(t.id)}">${team.map((m) => `<option value="${m.id}" ${m.id === t.assignee ? "selected" : ""}>${esc(m.name)}</option>`).join("")}</select></label>`;
    acts += `<button type="button" class="ghost" data-act="cancel" data-id="${esc(t.id)}">Cancel task</button>`;
  }
  if (t.kind === "agent" && t.run_id) acts += `<a class="btn" href="/pm">Open receipts, diff and evidence</a>`;
  const s = t.settings;
  return `<div class="tdetail">
    ${t.description && t.description !== t.request ? `<p class="desc">${esc(t.description)}</p>` : ""}
    ${t.kind === "agent" ? `<p class="desc">Request: “${esc(t.request)}” · loyalty balance ${euro(s.balance)}, free delivery from ${euro(s.threshold)}, delivery fee ${euro(s.fee)}${t.notes ? `<br>Notes for the agent: ${esc(t.notes)}` : ""}</p>` : `<p class="desc">A person does this task. Nothing is executed automatically.</p>`}
    ${t.outcome ? `<p class="desc"><b>${esc(t.outcome)}</b></p>` : ""}
    ${traceBlock(t)}
    <div class="acts">${acts}</div>
    <div class="log">${t.log.slice(-8).map((e) => `<div><time>${clock(e.at)}</time>${esc(e.actor)} ${esc(e.text)}</div>`).join("")}</div>
  </div>`;
}

function renderTasks() {
  if (!S.tasks.length) { $("tasks").innerHTML = `<p class="empty">No tasks yet. Create one here, or send a request from the client view and it appears as a task.</p>`; return; }
  const rank = { needs_input: 0, in_progress: 1, up_next: 2, done: 3 };
  const rows = [...S.tasks].sort((a, b) => rank[a.status] - rank[b.status] || a.created_at - b.created_at).map((t) => {
    const owner = member(t.assignee), l = latestText(t);
    const exec = t.kind === "agent" ? `Coding agent<small>${S.engine.live ? "live model" : S.engine.model ? "not a live model" : "no model configured"}</small>` : `Person<small>no automation</small>`;
    const time = t.kind === "agent" && t.trace ? dur(t.trace.active_seconds + t.trace.waiting_client_seconds + t.trace.waiting_team_seconds + t.trace.waiting_pm_seconds) : (t.started_at ? dur((t.finished_at || S.now) - t.started_at) : "");
    return `<div class="trow" data-open="${esc(t.id)}" role="button" tabindex="0" aria-expanded="${open.has(t.id)}">
      <span class="id">${esc(t.id)}</span>
      <div style="min-width:0"><div class="title">${esc(t.title)}</div><div class="meta">${t.target_files.length ? `<code>${esc(t.target_files.join(", "))}</code> · ` : ""}${esc(l.text)}</div></div>
      <div class="person">${av(owner)}<span class="n">${esc(owner.name)}</span></div>
      <div class="exec" style="min-width:0">${exec}</div>
      <div><span class="pill ${t.status}">${t.queued ? "Queued" : STATUS[t.status]}</span></div>
      <span class="time">${time || ""}</span></div>${open.has(t.id) ? taskDetail(t) : ""}`;
  }).join("");
  $("tasks").innerHTML = `<div class="trow thead"><span>ID</span><span>Task</span><span>Owner</span><span>Done by</span><span>Status</span><span style="text-align:right">Time</span></div>` + rows;
}

function renderAgents() {
  const agents = S.tasks.filter((t) => t.kind === "agent" && t.run_ids.length).sort((a, b) => (b.started_at || 0) - (a.started_at || 0));
  const live = agents.filter((t) => t.status !== "done"), shown = live.length ? live : agents.slice(0, 1);
  const rows = shown.map((t) => {
    const tr = t.trace || {}, l = latestText(t);
    return `<div class="agent"><span class="av agent">AI</span><div>
      <h3>Checkout coding agent · ${esc(t.id)}</h3>
      <div class="sub2">${esc(tr.model || "")} · owner ${esc(member(t.assignee).name)} · ${esc(t.title)}</div>
      <div class="now ${l.think ? "think" : ""}">${esc(l.text)}</div>
      <div class="nums"><span>working <b>${dur(tr.active_seconds) || "0 s"}</b></span><span>waiting on people <b>${dur((tr.waiting_client_seconds || 0) + (tr.waiting_team_seconds || 0) + (tr.waiting_pm_seconds || 0))}</b></span>
      <span><b>${tr.model_calls ?? 0}</b> model calls</span><span><b>${tr.tool_calls ?? 0}</b> tool calls</span>
      <span>tokens <b>${tr.tokens_in == null ? "unavailable" : (tr.tokens_in + tr.tokens_out).toLocaleString()}</b></span><span>API cost <b>${tr.cost_usd == null ? "unavailable" : "$" + tr.cost_usd.toFixed(4) + (tr.cost_status === "reported" && !tr.uncertain_requests ? "" : " partial")}</b></span></div></div></div>`;
  }).join("");
  const last = agents.find((t) => t.trace && t.trace.verification);
  $("agents").innerHTML = `<div class="cardhead"><h2>Agents</h2><small>${live.length} active</small></div>
    ${rows || `<p class="empty">No agent has been started in this project. Start one from a coding task.</p>`}
    <div class="agent"><span class="av check">✓</span><div><h3>Independent verifier</h3>
      <div class="sub2">A deterministic program, not AI. It re-prices 10,000 order values and fixed control orders, and must pass before anything can be accepted.</div>
      <div class="now">${last ? `Latest result on ${esc(last.id)}: ${{ passed: "passed", failed: "failed", error: "could not run" }[last.trace.verification]}` : "Has not run yet"}</div></div></div>`;
}

function renderTeam() {
  const views = { workspace: "workspace", pm: "checkout task", client: "client view" };
  $("team").innerHTML = `<div class="cardhead"><h2>Team</h2><small>live presence</small></div>` + S.members.map((m) => {
    const o = S.online[m.id], mine = S.tasks.filter((t) => t.assignee === m.id && ["in_progress", "needs_input"].includes(t.status)).map((t) => t.id);
    return `<div class="member">${av(m)}<div><div class="n">${esc(m.name)}${m.id === me ? " (you)" : ""}</div><div class="r">${esc(m.title)}${mine.length ? " · owns " + mine.join(", ") : ""}</div></div>
      <div class="st ${o ? "on" : ""}">${o ? "Online" + (o.sessions > 1 ? " · " + o.sessions + " sessions" : "") + "<br>" + esc(o.views.map((v) => views[v] || v).join(", ")) : "Not connected"}</div></div>`;
  }).join("");
}
function renderFeed() {
  $("feed").innerHTML = `<div class="cardhead"><h2>Activity</h2><small>from the server log</small></div><div class="feedlist">${S.feed.length ? [...S.feed].reverse().map((e) => `<div><time>${clock(e.at)}</time><b>${esc(e.actor)}</b> ${esc(e.text)}</div>`).join("") : `<p class="empty">Nothing has happened yet.</p>`}</div>`;
}

function render() {
  const a = document.activeElement;
  if (a && a.matches && a.matches("#tasks select")) return;  // do not close an open owner menu
  const keep = {}; document.querySelectorAll("[data-keep]").forEach((el) => { keep[el.dataset.keep] = el.value; });
  const focus = a && a.dataset ? a.dataset.keep : null, sel = focus ? [a.selectionStart, a.selectionEnd] : null;
  const scroll = document.querySelector(".feedlist") ? document.querySelector(".feedlist").scrollTop : 0;
  renderHead(); renderConflict(); renderNeeds(); renderTasks(); renderAgents(); renderTeam(); renderFeed();
  document.querySelector(".feedlist").scrollTop = scroll;
  document.querySelectorAll("[data-keep]").forEach((el) => {
    if (keep[el.dataset.keep] != null) el.value = keep[el.dataset.keep];
    if (el.dataset.keep === focus) { el.focus(); try { el.setSelectionRange(sel[0], sel[1]); } catch (_) { /* not a text field */ } }
  });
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
    render();
  } catch (_) { $("online").innerHTML = `<span class="label">Connection lost. Retrying…</span>`; }
}

document.addEventListener("click", (e) => {
  if (e.target.closest("select,a,input,label")) return;
  const b = e.target.closest("[data-act],[data-move],[data-answer],[data-conflict],[data-open]");
  if (!b) return;
  if (b.dataset.act) { conflict = null; act(b.dataset.id, b.dataset.act); }
  else if (b.dataset.move) {
    const note = b.dataset.move === "needs_input" ? (prompt("What input is needed?") || "") : "";
    if (b.dataset.move !== "needs_input" || note) act(b.dataset.id, "move", { status: b.dataset.move, note });
  } else if (b.dataset.answer) {
    const text = b.dataset.text || (document.querySelector(`[data-keep="ans-${b.dataset.answer}"]`) || {}).value;
    act(b.dataset.answer, "answer", { question_id: b.dataset.q, answer: text || "" });
  } else if (b.dataset.conflict) {
    const c = conflict;
    if (b.dataset.conflict === "view") { open.add(c.existing_task); render(); document.querySelector(`[data-open="${c.existing_task}"]`).scrollIntoView({ behavior: "smooth", block: "center" }); }
    else if (b.dataset.conflict === "queue") { conflict = null; act(c.task, "queue"); }
    else { conflict = null; render(); }
  } else if (b.dataset.open) { if (open.has(b.dataset.open)) open.delete(b.dataset.open); else open.add(b.dataset.open); render(); }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.matches("[data-open]")) e.target.click();
  if (e.key === "Enter" && e.target.matches("[data-keep^=ans-]")) e.target.nextElementSibling.click();
});
document.addEventListener("change", (e) => {
  if (e.target.dataset.reassign) { const id = e.target.dataset.reassign, v = e.target.value; e.target.blur(); act(id, "assign", { assignee: v }); }
});
$("me").addEventListener("change", (e) => { me = e.target.value; sessionStorage.setItem("oc_member", me); e.target.blur(); refresh(); });
$("new-toggle").addEventListener("click", () => { $("new-task").hidden = !$("new-task").hidden; });
$("new-cancel").addEventListener("click", () => { $("new-task").hidden = true; });
$("example").addEventListener("click", () => { document.querySelector("#new-task [name=request]").value = "Let customers spend their remaining loyalty balance at checkout, even a single cent. Keep our existing delivery rules unless I approve a change."; });
document.querySelector("#new-task [name=kind]").addEventListener("change", (e) => { document.querySelector(".agentonly").hidden = e.target.value !== "agent"; });
$("new-task").addEventListener("submit", async (e) => {
  e.preventDefault();
  const done = await post("/api/workspace/tasks", Object.fromEntries(new FormData(e.target).entries()));
  if (done) {
    open.add(done.task_id);
    ["title", "description", "notes"].forEach((n) => { e.target.querySelector(`[name=${n}]`).value = ""; });
    $("new-task").hidden = true; refresh();
  }
});
addEventListener("pagehide", () => navigator.sendBeacon("/api/workspace/leave", new Blob([JSON.stringify({ session: SESSION, member: me })], { type: "application/json" })));
sessionStorage.setItem("oc_member", me);
refresh(); setInterval(refresh, 1000);
