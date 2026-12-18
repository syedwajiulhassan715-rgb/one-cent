/* One Cent · project hub page. Vanilla JS, no build step, same-origin only.
   Data: GET /api/hub/state and GET /api/hub/stream (server-sent events). Actions: the browser rows of docs/HUB_CONTRACT.md.
   Every piece of markup is built with the tagged template h`...`, which escapes each interpolated value unless it is
   itself the output of h`` (or a list of such outputs). setHTML() is the only place that writes innerHTML. */
(() => {
  "use strict";

  // ---------- escaping and markup ----------
  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ESC[c]);
  class Safe { constructor(s) { this.s = s; } toString() { return this.s; } }
  const piece = (v) => {
    if (v instanceof Safe) return v.s;
    if (Array.isArray(v)) return v.map(piece).join("");
    if (v === false || v == null) return "";
    return esc(v);
  };
  function h(strings, ...vals) {
    let out = strings[0];
    for (let i = 0; i < vals.length; i++) out += piece(vals[i]) + strings[i + 1];
    return new Safe(out);
  }
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  // ---------- identity, session ----------
  const params = new URLSearchParams(location.search);
  const LS_ME = "onecent.hub.me";
  let me = params.get("as") || localStorage.getItem(LS_ME) || "maya";
  let session = sessionStorage.getItem("onecent.hub.session");
  if (!session) {
    session = Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
    sessionStorage.setItem("onecent.hub.session", session);
  }

  // ---------- model ----------
  let S = null;            // last full state from the server
  let skew = 0;            // server clock minus client clock, seconds
  const ui = {
    drafts: {},            // data-key -> typed value
    open: new Set(),       // data-key of <details> that are open
    answered: {},          // question id -> {agent, text}
    assign: null,          // task id whose assign panel is open
    confirmCancel: null,   // task id waiting for the second click
    lastHTML: {},          // element id -> last markup written
    clientSent: null,
  };

  const STATUS = { up_next: "Up next", in_progress: "In progress", needs_input: "Needs input", done: "Done" };
  const AGENT_STATUS = { idle: "Idle", working: "Working", needs_input: "Needs input", offline: "Offline" };
  const KIND_ICON = { "claude-code": "C", "grok-build": "G", checkout: "1¢", content: "A", codex: "X", fake: "F" };
  const KIND_NAME = {
    "claude-code": "Claude Code", "grok-build": "Grok Build", checkout: "Checkout agent", content: "Content agent",
    codex: "Codex", fake: "Fake driver",
  };

  const people = () => (S && Array.isArray(S.people) ? S.people : []);
  const person = (id) => people().find((p) => p.id === id) || null;
  const nameOf = (id) => (person(id) ? person(id).name : id || "nobody");
  const firstName = (id) => nameOf(id).split(" ")[0];
  const agents = () => (S && Array.isArray(S.agents) ? S.agents : []);
  const agent = (id) => agents().find((a) => a.id === id) || null;
  const tasks = () => (S && Array.isArray(S.tasks) ? S.tasks : []);
  const task = (id) => tasks().find((t) => t.id === id) || null;
  const meP = () => person(me);
  const isClient = () => !!meP() && meP().role === "client";
  const isTeam = () => !!meP() && meP().role !== "client";
  const initials = (id) => {
    const p = person(id);
    if (p && p.initials) return p.initials;
    const n = (p ? p.name : id || "?").split(/\s+/).filter(Boolean);
    return ((n[0] || "?")[0] + (n.length > 1 ? n[n.length - 1][0] : "")).toUpperCase();
  };
  // `online` may be a list of ids, a list of {id}, or a map keyed by person id (as /api/workspace/state sends it).
  function onlineSet() {
    const o = S && S.online;
    if (!o) return new Set();
    if (Array.isArray(o)) return new Set(o.map((x) => (typeof x === "string" ? x : x && (x.id || x.member))).filter(Boolean));
    if (typeof o === "object") return new Set(Object.keys(o));
    return new Set();
  }
  const project = () => (S && S.project) || {};
  const clientName = () => {
    const p = project();
    if (p.client_name) return p.client_name;
    if (p.client && person(p.client)) return nameOf(p.client);
    if (p.client) return p.client;
    const c = people().find((x) => x.role === "client");
    return c ? c.name : "the client";
  };
  const nowSec = () => Date.now() / 1000 + skew;
  function rel(at) {
    if (!at) return "";
    const d = Math.max(0, Math.round(nowSec() - at));
    if (d < 60) return d + " s ago";
    if (d < 3600) return Math.floor(d / 60) + " min ago";
    if (d < 86400) return Math.floor(d / 3600) + " h ago";
    return Math.floor(d / 86400) + " d ago";
  }
  // Relative times are written as empty spans and filled by tick(), so section markup does not change every second.
  const relSpan = (at, prefix) => (at ? h`<span class="rel" data-at="${at}" data-prefix="${prefix || ""}"></span>` : "");
  const waitLabel = (who) => {
    if (!who) return "Needs input";
    if (who === "client") return "Needs input from the client";
    if (who === "team") return "Needs input from the team";
    if (who === "pm") return "Needs input from the project manager";
    return "Needs input from " + firstName(who);
  };

  function avatar(id, opts = {}) {
    const p = person(id);
    const on = opts.dot && onlineSet().has(id);
    const role = p ? p.role : "";
    return h`<span class="av ${role}${on ? " on" : ""}" title="${nameOf(id)}${on ? " · online" : ""}" aria-hidden="true">${initials(id)}</span>`;
  }
  function agentIcon(a) {
    const kind = a ? a.kind : "";
    return h`<span class="ai k-${kind}" aria-hidden="true">${KIND_ICON[kind] || "·"}</span>`;
  }
  function agentChip(a) {
    if (!a) return h`<span class="chip human">human task</span>`;
    return h`<span class="chip agent${a.online ? "" : " off"}" title="${a.name} · ${a.online ? "online" : "offline"}">${agentIcon(a)}with ${a.name}</span>`;
  }
  function liveMark(a) {
    if (!a) return "";
    return a.live ? h`<span class="mark live" title="A real model or CLI">live</span>`
      : h`<span class="mark notlive" title="Fake driver or no model configured">not live</span>`;
  }

  // ---------- DOM writing ----------
  function setHTML(el, markup) {
    if (!el) return;
    const html = markup instanceof Safe ? markup.s : esc(markup);
    if (ui.lastHTML[el.id] === html) return;
    const active = document.activeElement;
    const focusKey = active && el.contains(active) && active.dataset ? active.dataset.key : null;
    let selStart = null, selEnd = null;
    if (focusKey && "selectionStart" in active) { try { selStart = active.selectionStart; selEnd = active.selectionEnd; } catch (_) { /* select */ } }
    ui.lastHTML[el.id] = html;
    el.innerHTML = html;
    for (const input of $$("[data-key]", el)) {
      const k = input.dataset.key;
      if (k in ui.drafts && (input.tagName === "INPUT" || input.tagName === "TEXTAREA" || input.tagName === "SELECT")) {
        if (input.tagName !== "SELECT" || $$("option", input).some((o) => o.value === ui.drafts[k])) input.value = ui.drafts[k];
      }
    }
    if (focusKey) {
      const again = $$("[data-key]", el).find((x) => x.dataset.key === focusKey);
      if (again) {
        again.focus({ preventScroll: true });
        if (selStart != null) { try { again.setSelectionRange(selStart, selEnd); } catch (_) { /* not text */ } }
      }
    }
    tick(el);
  }
  function tick(root = document) {
    for (const s of $$(".rel", root)) {
      const t = (s.dataset.prefix || "") + rel(Number(s.dataset.at));
      if (s.textContent !== t) s.textContent = t;
    }
  }

  // ---------- rendering ----------
  function render() {
    if (!S) return;
    document.body.classList.toggle("client-mode", isClient());
    renderFixture();
    renderMe();
    renderOnline();
    renderHead();
    renderClientBox();
    renderNeeds();
    renderBoard();
    if (!isClient()) { renderAgents(); renderFeed(); }
    $("#new-open").hidden = !isTeam();
  }

  function renderFixture() {
    if (!S.fixture || $("#fixture-banner")) return;
    const b = document.createElement("div");
    b.id = "fixture-banner";
    b.className = "fixture";
    b.textContent = "FIXTURE PREVIEW — not live · invented state · every action is refused";
    document.body.prepend(b);
  }

  let meSig = "";
  function renderMe() {
    const sig = people().map((p) => p.id + p.name + p.role).join("|") + "#" + me;
    if (sig === meSig) return;
    meSig = sig;
    const roleName = (p) => p.title || ({ pm: "Project manager", developer: "Developer", client: "Client" }[p.role] || p.role);
    setHTML($("#me"), h`${people().map((p) => h`<option value="${p.id}"${p.id === me ? " selected" : ""}>${p.name} · ${roleName(p)}</option>`)}`);
    $("#me").value = me;
  }

  function renderOnline() {
    const on = onlineSet();
    const list = people().filter((p) => on.has(p.id));
    setHTML($("#online"), h`<span class="label">${list.length} online</span><span class="avs">${list.map((p) => avatar(p.id, { dot: true }))}</span>`);
    $("#online").title = list.map((p) => p.name).join(", ") || "Nobody online";
  }

  function renderHead() {
    const p = project();
    const counts = { up_next: 0, in_progress: 0, needs_input: 0, done: 0 };
    for (const t of tasks()) if (t.status in counts) counts[t.status]++;
    $("#bar-project").textContent = p.name || "";
    const request = p.request || "";
    setHTML($("#phead"), h`
      <div class="ph-main">
        <p class="kicker">Client project · ${clientName()}</p>
        <h1>${p.name || "No project loaded"}</h1>
        ${request ? h`<blockquote class="req"><p>“${request}”</p><footer>${clientName()}, the client’s request${p.request_at ? h` · ${relSpan(p.request_at)}` : ""}</footer></blockquote>`
          : h`<p class="muted">No client request yet.</p>`}
      </div>
      <dl class="tally" aria-label="Tasks by status">
        <div class="t-needs"><dt>Needs input</dt><dd>${counts.needs_input}</dd></div>
        <div class="t-prog"><dt>In progress</dt><dd>${counts.in_progress}</dd></div>
        <div><dt>Up next</dt><dd>${counts.up_next}</dd></div>
        <div class="t-done"><dt>Done</dt><dd>${counts.done}</dd></div>
      </dl>`);
  }

  function renderClientBox() {
    const box = $("#client-box");
    box.hidden = !isClient();
    if (!isClient()) return;
    $("#client-hint").textContent = ui.clientSent ? "Sent. The team sees it now." : "";
  }

  // Open questions, plus needs_input tasks that carry no question (a failed run waiting on its assignee).
  function openNeeds() {
    const qs = (S.questions || []).slice();
    for (const t of tasks()) if (t.question && t.question.id && !qs.some((q) => q.id === t.question.id)) qs.push(t.question);
    const asked = new Set(qs.map((q) => q.task_id));
    const loose = tasks().filter((t) => t.status === "needs_input" && !asked.has(t.id));
    return { qs, loose };
  }
  function canAnswer(q) {
    if (!meP()) return false;
    if (q.for === "client") return meP().role === "client";
    return meP().role !== "client";
  }
  function whoCan(q) {
    if (q.for === "client") return "Only " + clientName() + " (the client) can answer this one.";
    if (q.for === "team") return "Anyone on the team can answer.";
    return "Asked of " + firstName(q.for) + "; anyone on the team can answer.";
  }

  function renderNeeds() {
    let { qs, loose } = openNeeds();
    if (isClient()) { qs = qs.filter((q) => q.for === "client"); loose = []; }
    qs.sort((a, b) => (b.for === me) - (a.for === me) || (a.asked_at || 0) - (b.asked_at || 0));
    const n = qs.length + loose.length;
    $("#needs-sub").textContent = n ? (n === 1 ? "1 open" : n + " open") : "";
    for (const id of Object.keys(ui.answered)) if (!qs.some((q) => q.id === id)) delete ui.answered[id];
    const cards = qs.map((q) => {
      const t = task(q.task_id) || {};
      const a = agent(q.agent_id || t.agent_id);
      const aname = a ? a.name : "The agent";
      const mine = q.for === me || (q.for === "client" && isClient());
      const sent = ui.answered[q.id];
      const allowed = canAnswer(q);
      const forWho = q.for === "client" ? "client" : q.for === "team" ? "team" : "person";
      const key = "reply:" + q.id;
      let body;
      if (sent) {
        body = h`<p class="sent" role="status"><b>Answer sent — ${aname} continues.</b> You said: “${sent.text}”</p>`;
      } else {
        const dis = allowed ? "" : " disabled";
        body = h`
          <div class="opts" role="group" aria-label="Quick replies">
            ${(q.options || []).map((o) => h`<button type="button" class="opt" data-act="answer" data-q="${q.id}" data-text="${o}"${dis}>${o}</button>`)}
          </div>
          <form class="reply" data-act="send" data-q="${q.id}">
            <label class="sr-only" for="in-${q.id}">Your answer</label>
            <input id="in-${q.id}" data-key="${key}" placeholder="${allowed ? "Or type an answer…" : "Read only"}" autocomplete="off"${dis}>
            <button type="submit"${dis}>Send</button>
          </form>
          ${allowed ? (mine ? "" : h`<p class="can">${whoCan(q)}</p>`) : h`<p class="cannot">You can’t answer this. ${whoCan(q)}</p>`}`;
      }
      return h`<article class="need ${forWho}${mine ? " mine" : ""}${sent ? " answered" : ""}" data-qid="${q.id}">
        <p class="from">${waitLabel(q.for)}</p>
        <p class="ctx">${agentIcon(a)}<span><b>${aname}</b> · <code>${q.task_id || ""}</code> ${t.title || ""}${q.asked_at ? h` · asked ${relSpan(q.asked_at)}` : ""}</span></p>
        <h3 class="q">${q.question}</h3>
        ${body}
      </article>`;
    });
    const looseCards = loose.map((t) => {
      const a = agent(t.agent_id);
      return h`<article class="need person${t.waiting_on === me ? " mine" : ""}">
        <p class="from">${waitLabel(t.waiting_on || t.assignee)}</p>
        <p class="ctx">${agentIcon(a)}<span><b>${a ? a.name : "Human task"}</b> · <code>${t.id}</code> ${t.title}</span></p>
        <h3 class="q">${t.waiting_text || "This task is waiting for a person."}</h3>
        ${t.link ? h`<p><a class="btn" href="${t.link}">Open the detailed review</a></p>` : ""}
      </article>`;
    });
    const empty = h`<p class="empty">${isClient() ? "Nothing needs your decision right now." : "No agent is waiting on anyone. Open questions appear here."}</p>`;
    setHTML($("#needs"), n ? h`${cards}${looseCards}` : empty);
  }

  function renderDiff(diff) {
    const lines = String(diff || "").split("\n");
    return h`<pre class="diff">${lines.map((l) => {
      const c = l.startsWith("+++") || l.startsWith("---") || l.startsWith("diff ") || l.startsWith("index ") ? "meta"
        : l.startsWith("@@") ? "hunk" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "";
      return h`<span class="${c}">${l}</span>\n`;
    })}</pre>`;
  }
  const teamPeople = () => people().filter((p) => p.role !== "client");
  const agentsOf = (pid) => agents().filter((a) => a.owner === pid);

  function taskActions(t) {
    if (!isTeam() || t.status === "done") return "";
    const a = agent(t.agent_id);
    const out = [];
    if (t.status === "up_next" && a) out.push(h`<button type="button" class="primary sm" data-act="start" data-task="${t.id}">Start${a.online ? "" : " (agent offline)"}</button>`);
    if (t.status === "up_next") out.push(h`<button type="button" class="sm" data-act="assign-open" data-task="${t.id}" aria-expanded="${ui.assign === t.id}">Assign</button>`);
    if (t.executor === "human") {
      out.push(h`<label class="move"><span>Move</span> <select class="sm" data-act="move" data-task="${t.id}" data-key="move:${t.id}" aria-label="Move ${t.id} to">
        ${Object.keys(STATUS).map((s) => h`<option value="${s}"${s === t.status ? " selected" : ""}>${STATUS[s]}</option>`)}</select></label>`);
    }
    out.push(ui.confirmCancel === t.id
      ? h`<button type="button" class="danger sm" data-act="cancel" data-task="${t.id}">Confirm cancel</button>`
      : h`<button type="button" class="ghost sm" data-act="cancel-ask" data-task="${t.id}">Cancel</button>`);
    let panel = "";
    if (ui.assign === t.id) {
      const pk = "assign-p:" + t.id;
      const pid = ui.drafts[pk] || t.assignee;
      const own = agentsOf(pid);
      panel = h`<form class="assign" data-act="assign" data-task="${t.id}">
        <label>Person <select data-key="${pk}" data-act="assign-person" name="assignee">${teamPeople().map((p) => h`<option value="${p.id}"${p.id === pid ? " selected" : ""}>${p.name}</option>`)}</select></label>
        <label>Agent <select data-key="assign-a:${t.id}:${pid}" name="agent_id">
          ${own.map((x) => h`<option value="${x.id}"${x.id === t.agent_id ? " selected" : ""}>${x.name}${x.online ? "" : " (offline)"}</option>`)}
          <option value=""${own.some((x) => x.id === t.agent_id) ? "" : " selected"}>No agent — human task</option></select></label>
        <div class="formrow"><button type="submit" class="primary sm">Save</button><button type="button" class="ghost sm" data-act="assign-close">Close</button></div>
      </form>`;
    }
    return h`<div class="tacts">${out}</div>${panel}`;
  }

  function taskCard(t) {
    const a = agent(t.agent_id);
    const res = t.result;
    const files = (res && res.files && res.files.length ? res.files : t.files) || [];
    const dkey = "diff:" + t.id;
    const nowLine = t.status === "in_progress" && a && a.task_id === t.id && a.now
      ? h`<p class="now"><span class="dot" aria-hidden="true"></span>${a.now} ${relSpan(a.now_at, "· ")}</p>` : "";
    const waiting = t.status === "needs_input" ? h`<p class="waiting">${t.waiting_text || waitLabel(t.waiting_on)}</p>` : "";
    return h`<article class="tcard s-${t.status}" data-task="${t.id}">
      <header class="th"><code class="tid">${t.id}</code>${t.seeded ? h`<span class="tag seeded" title="Created by the demo seed, not a live run">seeded</span>` : ""}
        <span class="spill s-${t.status}">${STATUS[t.status] || t.status}</span></header>
      <h3 class="tt">${t.title}</h3>
      <div class="who">${avatar(t.assignee, { dot: true })}<span class="pn">${nameOf(t.assignee)}</span></div>
      <div class="with">${agentChip(a)}${liveMark(a)}</div>
      ${nowLine}${waiting}
      ${t.status === "done" && res ? h`<div class="result">
          <p class="sum">${res.summary || "Done."}</p>
          ${files.length ? h`<ul class="files">${files.map((f) => h`<li><code>${f}</code></li>`)}</ul>` : ""}
          ${res.commit ? h`<p class="meta"><code>${res.branch || ""}${res.branch ? " @ " : ""}${String(res.commit).slice(0, 10)}</code></p>` : ""}
          ${res.diff ? h`<details data-key="${dkey}"${ui.open.has(dkey) ? " open" : ""}><summary>Show diff</summary>${renderDiff(res.diff)}</details>` : ""}
        </div>` : (files.length && t.status !== "up_next" ? h`<ul class="files">${files.map((f) => h`<li><code>${f}</code></li>`)}</ul>` : "")}
      ${t.link ? h`<a class="review" href="${t.link}">Detailed review →</a>` : ""}
      ${taskActions(t)}
    </article>`;
  }

  function renderBoard() {
    const cols = Object.keys(STATUS).map((s) => {
      const list = tasks().filter((t) => t.status === s).sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
      return h`<section class="col c-${s}" aria-label="${STATUS[s]}">
        <h3 class="colh"><span>${STATUS[s]}</span><span class="n">${list.length}</span></h3>
        <div class="cards">${list.length ? list.map(taskCard) : h`<p class="empty">Nothing here.</p>`}</div>
      </section>`;
    });
    const active = agents().filter((a) => a.online && a.status === "working").length;
    $("#board-sub").textContent = tasks().length + " tasks · " + active + (active === 1 ? " agent working" : " agents working");
    setHTML($("#board"), h`${cols}`);
  }

  function renderAgents() {
    const list = agents();
    const on = list.filter((a) => a.online).length;
    $("#agents-sub").textContent = on + " of " + list.length + " online";
    setHTML($("#agents"), list.length ? h`${list.map((a) => {
      const st = a.online ? (a.status || "idle") : "offline";
      const t = task(a.task_id);
      return h`<article class="acard st-${st}">
        <div class="ahead">${agentIcon(a)}
          <div class="aname"><h3>${a.name}</h3>
            <p class="sub">${KIND_NAME[a.kind] || a.kind} · ${nameOf(a.owner)}${a.runtime === "bridge" ? h` · <span class="host">${a.host ? "on " + a.host : "bridge"}</span>` : " · on the server"}</p></div>
          <span class="apill st-${st}">${AGENT_STATUS[st] || st}</span>
        </div>
        <p class="aline">${liveMark(a)}<span class="${a.online ? "ok" : "bad"}">${a.online ? "online" : "offline"}</span>
          ${t ? h`<span class="atask">· <code>${t.id}</code> ${t.title}</span>` : h`<span class="muted">· no task</span>`}</p>
        ${a.now && a.online ? h`<p class="anow${st === "working" ? " working" : ""}">${a.now} ${relSpan(a.now_at, "· ")}</p>` : ""}
        ${!a.online && a.runtime === "bridge" ? h`<p class="hint-off">Start its bridge: <code>python -m bridge --as ${a.owner} --agent ${a.kind}</code></p>` : ""}
        ${!a.online && a.runtime !== "bridge" ? h`<p class="hint-off">No model is configured on the server for this agent.</p>` : ""}
      </article>`;
    })}` : h`<p class="empty">No agents registered.</p>`);
  }

  const EV_ICON = {
    client_request: "❝", task_created: "+", task_assigned: "→", status_changed: "◆", agent_update: "›",
    question: "?", answer: "↩", done: "✓", presence: "●",
  };
  const EV_LABEL = {
    client_request: "Client request", task_created: "Task created", task_assigned: "Assigned", status_changed: "Status",
    agent_update: "Agent update", question: "Question", answer: "Answer", done: "Done", presence: "Presence",
  };
  function actorName(actor) {
    if (!actor) return "";
    if (person(actor)) return nameOf(actor);
    if (agent(actor)) return agent(actor).name;
    return actor;
  }
  function renderFeed() {
    const evs = (S.events || []).slice().sort((a, b) => b.seq - a.seq);
    const rows = [];
    const grouped = {};
    for (const e of evs) {
      if (e.type === "agent_update") {
        const k = (e.task_id || "") + "|" + (e.agent_id || e.actor);
        if (grouped[k]) { grouped[k].more.push(e); continue; }
        grouped[k] = { e, more: [] };
        rows.push(grouped[k]);
      } else rows.push({ e, more: [] });
      if (rows.length >= 80) break;
    }
    setHTML($("#feed"), rows.length ? h`${rows.map(({ e, more }) => {
      const key = "feed:" + e.seq;
      return h`<li class="ev ev-${e.type}">
        <span class="evi" title="${EV_LABEL[e.type] || e.type}" aria-hidden="true">${EV_ICON[e.type] || "·"}</span>
        <div class="evb"><p><span class="evk">${EV_LABEL[e.type] || e.type}</span> <b>${actorName(e.actor)}</b> ${e.text}${e.task_id ? h` <code>${e.task_id}</code>` : ""}</p>
          <p class="evt">${relSpan(e.at)}</p>
          ${more.length ? h`<details data-key="${key}"${ui.open.has(key) ? " open" : ""}><summary>${more.length} earlier update${more.length === 1 ? "" : "s"}</summary>
            <ol>${more.map((m) => h`<li>${m.text} ${relSpan(m.at, "· ")}</li>`)}</ol></details>` : ""}
        </div></li>`;
    })}` : h`<li class="empty">No activity yet.</li>`);
  }

  // ---------- actions ----------
  let toastTimer = null;
  function toast(msg, kind) {
    const t = $("#toast");
    t.textContent = msg;
    t.className = "show " + (kind || "bad");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.className = ""; }, kind === "ok" ? 2600 : 6000);
  }
  async function post(path, body) {
    let r;
    try {
      r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Demo-User": me }, body: JSON.stringify(body || {}) });
    } catch (err) {
      toast("Could not reach the server: " + err.message);
      throw err;
    }
    let data = {};
    try { data = await r.json(); } catch (_) { /* empty body */ }
    if (!r.ok) {
      const msg = (data && (data.error || data.detail)) || r.statusText;
      toast((r.status === 409 ? "Conflict: " : "Refused (" + r.status + "): ") + (typeof msg === "string" ? msg : JSON.stringify(msg)));
      const e = new Error(msg); e.status = r.status; throw e;
    }
    refreshSoon();
    return data;
  }
  async function answer(qid, text) {
    text = String(text || "").trim();
    if (!text) { toast("Type an answer or pick one of the replies."); return; }
    const q = openNeeds().qs.find((x) => x.id === qid);
    const a = q && agent(q.agent_id || (task(q.task_id) || {}).agent_id);
    ui.answered[qid] = { agent: a ? a.name : "The agent", text };
    delete ui.drafts["reply:" + qid];
    renderNeeds();
    try { await post("/api/hub/questions/" + encodeURIComponent(qid) + "/answer", { text }); }
    catch (_) { delete ui.answered[qid]; ui.drafts["reply:" + qid] = text; renderNeeds(); }
  }

  document.addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-act]");
    if (!b || b.tagName === "FORM" || b.tagName === "SELECT" || b.disabled) return;
    const id = b.dataset.task;
    const act = b.dataset.act;
    if (act === "answer") return answer(b.dataset.q, b.dataset.text);
    if (act === "start") { b.disabled = true; try { await post(`/api/hub/tasks/${encodeURIComponent(id)}/start`); toast("Started " + id, "ok"); } catch (_) { b.disabled = false; } return; }
    if (act === "cancel-ask") {
      ui.confirmCancel = id; renderBoard();
      setTimeout(() => { if (ui.confirmCancel === id) { ui.confirmCancel = null; renderBoard(); } }, 4000);
      return;
    }
    if (act === "cancel") { ui.confirmCancel = null; try { await post(`/api/hub/tasks/${encodeURIComponent(id)}/cancel`); toast("Cancelled " + id, "ok"); } catch (_) { /* toast shown */ } renderBoard(); return; }
    if (act === "assign-open") { ui.assign = ui.assign === id ? null : id; renderBoard(); return; }
    if (act === "assign-close") { ui.assign = null; renderBoard(); }
  });
  document.addEventListener("submit", async (ev) => {
    const f = ev.target;
    if (f.dataset.act === "send") {
      ev.preventDefault();
      const input = $("input", f);
      return answer(f.dataset.q, input ? input.value : "");
    }
    if (f.dataset.act === "assign") {
      ev.preventDefault();
      const id = f.dataset.task;
      const fd = new FormData(f);
      try {
        await post(`/api/hub/tasks/${encodeURIComponent(id)}/assign`, { assignee: fd.get("assignee"), agent_id: fd.get("agent_id") || null });
        ui.assign = null; toast("Assigned " + id + " to " + nameOf(fd.get("assignee")), "ok"); renderBoard();
      } catch (_) { /* toast shown */ }
    }
  });
  document.addEventListener("input", (ev) => {
    const k = ev.target.dataset && ev.target.dataset.key;
    if (k) ui.drafts[k] = ev.target.value;
  });
  document.addEventListener("change", async (ev) => {
    const el = ev.target;
    const k = el.dataset && el.dataset.key;
    if (k) ui.drafts[k] = el.value;
    if (el.dataset.act === "assign-person") renderBoard();
    if (el.dataset.act === "move") {
      const id = el.dataset.task;
      const t = task(id);
      try { await post(`/api/hub/tasks/${encodeURIComponent(id)}/move`, { status: el.value, note: "" }); toast("Moved " + id + " to " + STATUS[el.value], "ok"); }
      catch (_) { if (t) el.value = t.status; }
      delete ui.drafts[k];
    }
  });
  document.addEventListener("toggle", (ev) => {
    const k = ev.target.dataset && ev.target.dataset.key;
    if (!k || ev.target.tagName !== "DETAILS") return;
    if (ev.target.open) ui.open.add(k); else ui.open.delete(k);
    const sec = ev.target.closest("[id]");
    if (sec) ui.lastHTML[sec.id] = null; // markup now differs from the cache; rebuild on the next render
  }, true);

  $("#me").addEventListener("change", (ev) => {
    me = ev.target.value;
    localStorage.setItem(LS_ME, me);
    const u = new URL(location.href);
    u.searchParams.set("as", me);
    history.replaceState(null, "", u);
    ui.assign = null; ui.confirmCancel = null; ui.answered = {};
    meSig = "";
    render();
    connect(true);
  });

  $("#client-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const area = $("#client-request");
    const text = area.value.trim();
    if (!text) { toast("Write your request first."); return; }
    try {
      await post("/api/hub/client/request", { request: text });
      area.value = ""; delete ui.drafts["client-request"]; ui.clientSent = Date.now(); renderClientBox();
      toast("Request sent to the team.", "ok");
    } catch (_) { /* toast shown */ }
  });

  // ---------- new task dialog ----------
  const dlg = $("#new-dialog");
  const form = $("#new-form");
  function fillAgents() {
    const pid = $("#new-assignee").value;
    const own = agentsOf(pid);
    const cur = $("#new-agent").value;
    setHTML($("#new-agent"), h`${own.map((a) => h`<option value="${a.id}">${a.name}${a.online ? "" : " (offline)"}</option>`)}<option value="">No agent — human task</option>`);
    if (own.some((a) => a.id === cur)) $("#new-agent").value = cur;
    syncServerFields();
  }
  function syncServerFields() {
    const a = agent($("#new-agent").value);
    const server = !!a && a.runtime === "server";
    $("#new-server").hidden = !server;
    $("#new-amounts").hidden = !(a && a.kind === "checkout");
    form.request.required = server;
    if (server && !form.request.value && project().request) form.request.value = project().request;
    $("#new-hint").textContent = !a ? "A human task: the person moves it across the board themselves."
      : a.runtime === "bridge" ? `${a.name} runs on ${a.host || "its owner’s laptop"} through the bridge. It starts when someone presses Start.`
        : `${a.name} runs on the server.` + (a.kind === "checkout" ? " Amounts are euros, for example 60.00." : "");
  }
  $("#new-open").addEventListener("click", () => {
    if (!isTeam()) return;
    setHTML($("#new-assignee"), h`${teamPeople().map((p) => h`<option value="${p.id}">${p.name}</option>`)}`);
    $("#new-assignee").value = teamPeople().some((p) => p.id === me) ? me : (teamPeople()[0] || {}).id;
    fillAgents();
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
    form.title.focus();
  });
  $("#new-assignee").addEventListener("change", fillAgents);
  $("#new-agent").addEventListener("change", syncServerFields);
  $("#new-close").addEventListener("click", () => dlg.close());
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(form);
    const a = agent(fd.get("agent_id"));
    const body = { title: String(fd.get("title") || "").trim(), description: String(fd.get("description") || "").trim(), assignee: fd.get("assignee"), agent_id: fd.get("agent_id") || null };
    if (!body.title) { toast("A task needs a title."); return; }
    if (a && a.runtime === "server") body.request = String(fd.get("request") || "").trim();
    if (a && a.kind === "checkout") {
      for (const k of ["threshold", "balance", "fee"]) {
        const v = String(fd.get(k) || "").trim().replace(",", ".");
        if (!/^\d+(\.\d{1,2})?$/.test(v)) { toast("Amounts are euros like 60.00 (" + k + ")."); return; }
        body[k] = v;
      }
    }
    try {
      const r = await post("/api/hub/tasks", body);
      dlg.close(); form.reset();
      toast("Created " + (r.task_id || "the task"), "ok");
    } catch (_) { /* toast shown */ }
  });

  // ---------- realtime ----------
  let es = null, failures = 0, retryTimer = null, pollTimer = null, mode = "connecting", sseRetry = null;
  function setConn(m) {
    mode = m;
    const el = $("#conn");
    const text = { live: "Live", connecting: "Connecting…", reconnecting: "Reconnecting…", polling: "Live (polling)", offline: "Offline — retrying" }[m];
    el.className = "conn " + m;
    el.lastElementChild.textContent = text;
    el.title = m === "live" ? "Connected: updates stream from the server" : m === "polling" ? "Streaming failed; asking the server every second" : text;
  }
  function accept(state) {
    if (!state || typeof state !== "object") return;
    S = state;
    if (typeof state.now === "number") skew = state.now - Date.now() / 1000;
    if (!person(me) && people().length) {
      me = (people().find((p) => p.role === "pm") || people()[0]).id;
      meSig = "";
    }
    render();
  }
  function patch(e) {
    if (!S || !e || typeof e.seq !== "number") return;
    S.events = S.events || [];
    if (S.events.some((x) => x.seq === e.seq)) return;
    S.events.push(e);
    if (S.events.length > 500) S.events.splice(0, S.events.length - 500);
    S.seq = Math.max(S.seq || 0, e.seq);
    if (e.type === "agent_update" && e.agent_id) {
      const a = agent(e.agent_id);
      if (a) { a.now = e.text; a.now_at = e.at; if (e.task_id) a.task_id = e.task_id; }
    }
    if (e.type === "client_request" && S.project && e.data && e.data.request) S.project.request = e.data.request;
    render();
  }
  const query = () => "session=" + encodeURIComponent(session) + "&member=" + encodeURIComponent(me);
  async function pollOnce() {
    try {
      const r = await fetch("/api/hub/state?" + query(), { headers: { "X-Demo-User": me }, cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      accept(await r.json());
      if (mode !== "live" && pollTimer) setConn("polling");
    } catch (_) { if (mode !== "live") setConn("offline"); }
  }
  let soon = null;
  function refreshSoon() { clearTimeout(soon); soon = setTimeout(() => { if (mode !== "live") pollOnce(); }, 150); }
  function startPolling() {
    if (pollTimer) return;
    setConn("polling");
    pollOnce();
    pollTimer = setInterval(pollOnce, 1000);
    clearTimeout(sseRetry);
    sseRetry = setTimeout(() => { failures = 0; connect(false); }, 30000); // try the stream again later
  }
  function stopPolling() { clearInterval(pollTimer); pollTimer = null; clearTimeout(sseRetry); }
  function connect(reset) {
    clearTimeout(retryTimer);
    if (es) { es.close(); es = null; }
    if (reset) failures = 0;
    if (typeof EventSource !== "function") { startPolling(); return; }
    const since = S && S.seq ? "&since=" + S.seq : "";
    es = new EventSource("/api/hub/stream?" + query() + since);
    const up = () => { failures = 0; stopPolling(); if (mode !== "live") setConn("live"); };
    es.addEventListener("open", up);
    es.addEventListener("state", (m) => { try { accept(JSON.parse(m.data)); } catch (_) { /* ignore bad frame */ } up(); });
    es.addEventListener("event", (m) => { try { patch(JSON.parse(m.data)); } catch (_) { /* ignore bad frame */ } });
    es.addEventListener("error", () => {
      if (es) { es.close(); es = null; }
      failures++;
      if (failures >= 2) { startPolling(); return; }
      if (!pollTimer) setConn("reconnecting");
      retryTimer = setTimeout(() => connect(false), Math.min(15000, 800 * 2 ** failures));
    });
  }

  setInterval(() => tick(), 1000);
  setConn("connecting");
  pollOnce().then(() => connect(false));
})();
