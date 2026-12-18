"use strict";
const ROLE = document.body.dataset.role;
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (c) => (c < 0 ? "−" : "") + "€" + Math.floor(Math.abs(c) / 100) + "." + String(Math.abs(c) % 100).padStart(2, "0");
const short = (h) => (h ? h.slice(0, 10) : "–");
const num = (n) => Number(n).toLocaleString("en-US");
let state = null;
const cache = {};

function put(id, html) {
  if (cache[id] === html) return false;
  cache[id] = html;
  $(id).innerHTML = html;
  return true;
}

function toast(text, ok) {
  const t = $("toast");
  t.textContent = text;
  t.className = "show" + (ok ? " ok" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.className = ""), 5200);
}

async function post(path, body, okText) {
  try {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Demo-Role": ROLE }, body: JSON.stringify(body || {}) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) toast(data.error || (data.detail ? "Check the form fields." : "The server refused this action."));
    else if (okText) toast(okText, true);
    await refresh();
    return r.ok;
  } catch (e) {
    toast("The server is not reachable.");
    return false;
  }
}

/* ---------- receipts ---------- */
function receipt(title, r, opts = {}) {
  const delivery = r.shipping === 0 ? "Free" : money(r.shipping);
  const tag = opts.deliveryTag ? `<span class="tag">${opts.deliveryTag}</span>` : "";
  return `<article class="receipt ${opts.side || ""}" aria-label="${esc(title)}">
    ${opts.coin ? '<span class="coin flycoin" aria-hidden="true">1¢</span>' : ""}
    <h3>${esc(title)}</h3><div class="shop">Synthetic shop · order preview</div>
    <div class="row"><span>Goods</span><span>${money(r.subtotal)}</span></div>
    <div class="row credit"><span>Loyalty credit</span><span>${r.credit ? money(-r.credit) : money(0)}</span></div>
    <div class="row delivery ${opts.deliveryClass || ""}"><span>Delivery${tag}</span><span>${delivery}</span></div>
    <div class="row total ${opts.totalClass || ""}"><span>Amount due</span><span>${money(r.total)}</span></div>
  </article>`;
}

function heroModel(s) {
  const run = s.run;
  const first = run && run.evidence[run.first_failure_id];
  const example = first && first.result && (first.result.first_increase || first.result.first_policy_failure);
  const genuine = run && run.engine_live && run.verifier === "production";
  const kicker = (label) => genuine ? ["live", "Live run · this build"] : ["fixture", label || "Development fixture · not a live result"];
  if (run && run.corrected && ["verified", "accepted"].includes(run.status)) {
    const c = run.corrected, removed = c.first_attempt.shipping - c.corrected.shipping, saved = c.without_credit.total - c.corrected.total;
    return { key: "fixed" + run.id, kicker: kicker(), left: ["First attempt", c.first_attempt], right: ["Corrected", c.corrected], fixed: true,
      head: `Spend ${money(c.corrected.credit)}. <span class="good">Save ${money(saved)}.</span>`,
      delta: ["good", "−" + money(removed).replace("−", ""), `${money(removed)} delivery charge removed`],
      sub: run.status === "accepted" ? `Accepted as revision ${run.accepted.revision}. The buyer now pays <b>${money(saved)} less</b> than without credit.`
        : `Verified, waiting for the project team. Compared with no credit the buyer saves <b>${money(saved)}</b>.`, first };
  }
  if (example) {
    const diff = example.after.total - example.before.total, n = first.result.increases;
    const head = diff > 0 ? `Spend ${money(example.after.credit)}. <span class="bad">Pay ${money(diff)} more.</span>`
      : `Spend ${money(example.after.credit)}. <span class="bad">Save ${diff === 0 ? "nothing" : "only " + money(-diff)}.</span>`;
    const sub = n > 0 ? `<b>${num(n)} of ${num(first.result.scanned)}</b> tested subtotals end with a higher bill. Smallest failing order: ${money(example.after.subtotal)} of goods.`
      : `No bill rises, but on <b>${num(first.result.delivery_failures)} of ${num(first.result.scanned)}</b> tested subtotals the delivery fee returns and eats the credit.`;
    return { key: "broken" + first.id, kicker: kicker(), left: ["Without credit", example.before], right: ["With credit", example.after],
      head, sub, first, delta: [diff > 0 ? "bad" : "flat", (diff > 0 ? "+" : diff < 0 ? "−" : "±") + money(Math.abs(diff)), diff > 0 ? "more to pay after using credit" : "difference after using credit"] };
  }
  if (s.recording) {
    const c = s.recording.receipts, diff = c.first_attempt.total - c.without_credit.total;
    return { key: "rec", kicker: ["", `Recorded run · ${s.recording.recorded_at}`], left: ["Without credit", c.without_credit], right: ["With credit", c.first_attempt],
      head: `Spend ${money(c.first_attempt.credit)}. <span class="bad">Pay ${money(diff)} more.</span>`, quote: s.recording.promise_quote, check: s.recording.check,
      sub: `<b>${num(s.recording.counts.increases)} of ${num(s.recording.scanned)}</b> tested subtotals ended with a higher bill in this saved run. Send a request to run it fresh.`,
      delta: ["bad", "+" + money(diff), "more to pay after using credit"] };
  }
  return { key: "illus", kicker: ["", "Illustration of the reported problem · no run yet"],
    left: ["Without credit", { subtotal: 6000, credit: 0, shipping: 0, total: 6000 }], right: ["With credit", { subtotal: 6000, credit: 1, shipping: 600, total: 6599 }],
    head: `Spend €0.01. <span class="bad">Pay €5.99 more.</span>`, delta: ["bad", "+€5.99", "more to pay after using credit"],
    sub: "A loyalty credit drops the order under the free-delivery threshold. Send a request and the agent will test it for real." };
}

function renderHero(s) {
  const m = heroModel(s), run = s.run, check = run && run.check;
  const worse = !m.fixed && m.right[1].shipping > m.left[1].shipping, up = m.right[1].total > m.left[1].total;
  const right = m.fixed ? { deliveryClass: "cool", deliveryTag: "removed", totalClass: "cool" }
    : { deliveryClass: worse ? "hot" : "", deliveryTag: worse ? "returned" : "", totalClass: up ? "hot" : "", coin: m.right[1].credit > 0 };
  const left = m.fixed ? { deliveryClass: "hot", totalClass: "hot" } : {};
  const quote = check ? check.promise_quote : m.quote;
  const comparison = check ? check.comparison : m.check;
  const changed = put("hero", `<div>
      <span class="kicker ${m.kicker[0]}">${esc(m.kicker[1])}</span>
      <h1>${m.head}</h1><p class="sub">${m.sub}</p>
      ${quote ? `<blockquote><p>“${esc(quote)}”</p><footer>Promise selected by the agent from PROMISES.md · frozen check <code>${esc(comparison)}</code></footer></blockquote>` : ""}
    </div>
    <div class="receipts">${receipt(m.left[0], m.left[1], left)}
      <div class="delta ${m.delta[0]}"><strong>${m.delta[1]}</strong><small>${m.delta[2]}</small></div>
      ${receipt(m.right[0], m.right[1], { ...right, side: "right" })}</div>`);
  if (changed) { const h = $("hero"); h.classList.remove("animate"); void h.offsetWidth; h.classList.add("animate"); }
}

/* ---------- status path ---------- */
const STEPS = ["Request", "Assigned", "Testing", "Client decision", "Repairing", "Verified", "PM acceptance"];
const AT = { requested: 0, assigned: 1, testing: 2, awaiting_decision: 3, held: 3, repairing: 4, verified: 5, accepted: 6 };
function renderPath(s) {
  const run = s.run;
  let at = -1, stop = false;
  if (run) {
    if (run.status in AT) at = AT[run.status];
    else { at = run.phase === "repair" ? 4 : 2; stop = true; }
    if (run.status === "held") stop = true;
  }
  const skipDecision = run && !run.decision_request && at > 3;
  put("path", STEPS.map((label, i) => {
    let cls = "";
    if (i < at || (run && run.status === "accepted")) cls = "done";
    if (i === at && !(run && run.status === "accepted")) cls = stop ? "stop" : "now" + (["testing", "repairing", "assigned"].includes(run.status) ? " busy" : "");
    if (skipDecision && (i === 3 || i === 4)) return `<li>${label} · not needed</li>`;
    const text = i === at && stop ? (run.status === "held" ? "Release held" : run.status === "failed" ? label + " · failed" : label + " · stopped") : label;
    return `<li class="${cls}">${text}</li>`;
  }).join(""));
}

function renderChips(s) {
  const v = { production: ["ok", "Verifier: independent · production"], fixture: ["bad", "Verifier: DEVELOPMENT FIXTURE"], missing: ["bad", "Verifier: not installed"] }[s.verifier] || ["warn", "Verifier: " + s.verifier];
  const m = s.model ? [s.model_live ? "ok" : "warn", "Model: " + s.model] : ["bad", "Model: no key configured"];
  put("chips", `<span class="chip">Revision ${s.revision} · ${short(s.accepted_hash)}</span><span class="chip ${v[0]}">${esc(v[1])}</span><span class="chip ${m[0]}">${esc(m[1])}</span>`);
}

function renderBanner(s) {
  const run = s.run, out = [];
  if (s.verifier === "fixture") out.push(`<div class="banner bad"><b>Development fixture.</b> Checks come from a stand-in under tests/app, not the independent verifier. Approval and acceptance are blocked.</div>`);
  if (s.verifier === "missing") out.push(`<div class="banner warn"><b>The independent verifier is not installed yet.</b> Requests can be written and shared, but the agent cannot be assigned. Nothing is simulated.</div>`);
  if (!s.model) out.push(`<div class="banner warn"><b>No model key configured.</b> Set XAI_API_KEY on the server to run the coding agent. No scripted run is shown in its place.</div>`);
  if (run && run.status === "failed") out.push(`<div class="banner bad"><b>Run failed.</b> ${esc(run.error)} Revision ${s.revision} is unchanged.</div>`);
  if (run && run.status === "stopped") out.push(`<div class="banner warn"><b>The agent stopped without changing anything.</b> ${esc(run.message)}</div>`);
  if (run && run.waiting_since) out.push(`<div class="banner">Waiting for the model… ${Math.max(0, Math.round(s.now - run.waiting_since))}s${s.limits.timeout ? ` (times out at ${Math.round(s.limits.timeout)}s)` : ""} · tool call ${run.calls} of ${s.limits.tool_calls} in this phase</div>`);
  const notice = s.notices[s.notices.length - 1];
  if (notice && s.now - notice.at < 20) out.push(`<div class="banner warn">${esc(notice.text)}</div>`);
  put("banner", out.join(""));
}

/* ---------- role panels ---------- */
function requestSummary(run) {
  const st = run.settings;
  return `<p class="request-quote">“${esc(run.request)}”</p>
    <div class="settings"><span class="pill">Loyalty balance ${money(st.balance)}</span><span class="pill">Free delivery from ${money(st.threshold)}</span><span class="pill">Delivery fee ${money(st.fee)}</span></div>`;
}

function decisionCard(s, run) {
  const d = run.decision_request, canAct = ROLE === "client" && run.status === "awaiting_decision";
  const done = run.approval ? `<p class="pass">✓ Client chose “Keep free delivery”. Bound to this request, these amounts, revision ${run.approval.base_revision} and check ${esc(run.approval.check_id)}.</p>`
    : run.status === "held" ? `<p class="fail">Release held by the client. The preview is unchanged.</p>` : "";
  return `<section class="card ${canAct ? "decision" : ""}">
    <h2>${canAct ? "Your decision is needed" : "Client decision"} <small>${ROLE === "pm" && !done ? "only the client can answer" : ""}</small></h2>
    <p class="q">${esc(d.question)}</p>
    <dl class="kv"><dt>Agent proposes</dt><dd>${esc(d.proposed_policy_change)}</dd><dt>Stays the same</dt><dd>${esc(d.unchanged)}</dd></dl>
    ${done}
    ${canAct ? `<div class="actions"><button class="good" data-act="decide" data-decision="keep_free_delivery">Keep free delivery</button><button data-act="decide" data-decision="hold">Hold release</button></div>` : ""}
    ${!canAct && !done && run.status === "awaiting_decision" ? `<p class="muted">Waiting for the client. The project team cannot approve a business decision.</p>` : ""}
  </section>`;
}

function renderAction(s) {
  const run = s.run;
  let html = "";
  if (!run) html = ROLE === "pm" ? `<section class="card"><h2>Inbox</h2><p class="muted">No request yet. It appears here when the client sends one from the client view.</p></section>` : "";
  else {
    const canAssign = ROLE === "pm" && ["requested", "failed", "stopped"].includes(run.status);
    html += `<section class="card"><h2>${ROLE === "pm" ? "Client request" : "Your request"} <small>${esc(run.id)}</small></h2>${requestSummary(run)}
      ${canAssign ? `<div class="actions"><button class="primary" data-act="assign">${run.status === "requested" ? "Assign to the coding agent" : "Retry with the coding agent"}</button></div>` : ""}
      ${ROLE === "client" && run.status === "requested" ? `<p class="muted">Shared with the project team. Waiting for them to assign it.</p>` : ""}</section>`;
    if (run.decision_request) html += decisionCard(s, run);
  }
  put("action", html);
}

function diffHtml(diff) {
  return `<pre>${diff.split("\n").filter((l) => l !== "").map((l) => {
    const cls = l.startsWith("@@") ? "hunk" : l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : "ctx";
    return `<span class="${cls}">${esc(l)}</span>`;
  }).join("")}</pre>`;
}

function renderReview(s) {
  const run = s.run;
  let html = "";
  if (run && run.candidate) {
    const c = run.candidate, v = run.verification, verified = v && v.hash === c.hash;
    html += `<section class="card"><h2>Source change <small>shop/pricing.py · restricted to two expressions</small></h2>
      <dl class="kv"><dt>Staged hash</dt><dd><code>${short(c.hash)}</code> ${verified ? '<span class="pass">= verified hash</span>' : '<span class="muted">not verified</span>'}</dd>
      <dt>Base</dt><dd>revision ${run.base_revision} · <code>${short(run.base_hash)}</code></dd><dt>Rationale</dt><dd>${esc(c.rationale)}</dd></dl>
      ${ROLE === "pm" ? diffHtml(c.diff) : `<details><summary>Show the code diff</summary>${diffHtml(c.diff)}</details>`}
      ${ROLE === "pm" && run.status === "verified" ? `<div class="actions"><button class="good" data-act="accept">Accept verified revision ${short(v.hash)}</button></div><p class="muted">The server rechecks the staged file before the preview changes.</p>` : ""}
      ${run.status === "accepted" ? `<p class="pass" style="margin-top:12px">✓ Accepted by the project team as revision ${run.accepted.revision}. Tested hash = accepted hash <code>${short(run.accepted.hash)}</code>.</p>` : ""}
    </section>`;
    if (ROLE === "pm" && !["testing", "repairing"].includes(run.status)) {
      html += `<section class="card"><h2>Try a fake fix <small>typed by a human, not the AI</small></h2>
        <p class="muted" style="margin-top:0">Each shortcut goes through the same verifier. The agent's staged candidate is never touched.</p>
        <div class="actions"><button data-act="probe" data-kind="disable_credit">Disable loyalty credit</button><button data-act="probe" data-kind="free_delivery_everywhere">Make all delivery free</button><button data-act="probe" data-kind="one_cent_special_case">Special-case one cent</button></div>
        ${run.probes.slice().reverse().map((p) => `<div class="probe"><b>${esc(p.label)}</b> <span class="verdict ${p.passed ? "pass" : "fail"}">${p.passed ? "PASSED" : "REJECTED"}</span>
          <span class="muted"> staged candidate still <code>${short(p.staged_hash_after)}</code></span>${diffHtml(p.diff)}${p.result.error ? `<p class="fail">${esc(p.result.error)}</p>` : checksTable([["This fake fix", p.result]])}</div>`).join("")}
      </section>`;
    }
  }
  put("review", html);
}

const CHECKS = [
  ["comparison_failures", "Frozen comparison holds", "the agent's own check"],
  ["increases", "Amount due never rises", "strictly higher than without credit"],
  ["credit_failures", "Credit applied at face value", "credit = min(balance, goods)"],
  ["delivery_failures", "Delivery decided before credit", "the policy the client must approve"],
  ["zero_balance_failures", "No credit, no change", "zero-balance orders stay identical"],
];
function checksTable(columns) {
  const head = columns.map(([name]) => `<th style="text-align:right">${esc(name)}</th>`).join("");
  const rows = CHECKS.map(([key, label, note]) => `<tr><td>${label}<div class="muted" style="margin:0">${note}</div></td>${columns.map(([, r]) =>
    `<td class="n ${r[key] ? "fail" : "pass"}">${r[key] ? `✗ ${num(r[key])} of ${num(r.scanned)}` : "✓ 0 of " + num(r.scanned)}</td>`).join("")}</tr>`).join("");
  const controls = `<tr><td>Extra control orders<div class="muted" style="margin:0">other balances at t−1, t, t+1 and €70</div></td>${columns.map(([, r]) =>
    `<td class="n ${r.control_failures.length ? "fail" : "pass"}">${r.control_failures.length ? "✗ " + r.control_failures.length + " failed" : "✓ all pass"}</td>`).join("")}</tr>`;
  return `<table class="checks"><thead><tr><th>Check · tested subtotals €0.01–€100.00</th>${head}</tr></thead><tbody>${rows}${controls}</tbody></table>`;
}

function renderEvidence(s) {
  const run = s.run;
  let html = "";
  if (run && run.check) {
    const first = run.evidence[run.first_failure_id], latest = run.evidence[run.latest_evidence_id];
    const columns = [];
    if (first && first.result) columns.push(["First attempt", first.result]);
    if (latest && latest.result && latest !== first) columns.push([latest.result.passed ? "After repair" : "Latest attempt", latest.result]);
    const t = run.check.self_test;
    const body = `<dl class="kv"><dt>Promise</dt><dd>“${esc(run.check.promise_quote)}”</dd><dt>Frozen check</dt><dd><code>${esc(run.check.comparison)}</code> <span class="muted">${esc(run.check.id)}</span></dd>
      <dt>Meaning</dt><dd>${esc(run.check.explanation)}</dd>
      <dt>Check tested first</dt><dd>lower bill ${t.lower ? "passes" : "fails"} · equal bill ${t.equal ? "passes" : "fails"} · higher bill ${t.higher ? "passes" : "<b>fails</b>"}</dd>
      <dt>Verifier</dt><dd>${esc(run.verifier)}${latest && latest.error ? ` · <span class="fail">${esc(latest.error)}</span>` : ""}</dd></dl>
      ${columns.length ? checksTable(columns) : '<p class="muted">No completed scan yet.</p>'}
      <p class="muted">Counts are tested order subtotals for these settings, not customers.</p>`;
    html = ROLE === "pm" ? `<section class="card"><h2>Evidence</h2>${body}</section>` : `<section class="card"><details><summary>Technical evidence</summary>${body}</details></section>`;
  }
  put("evidence", html);
}

function renderEvents(s) {
  const run = s.run;
  if (!run || !run.events.length) return put("events", "");
  const cut = (v) => { const t = JSON.stringify(v); return t.length > 260 ? t.slice(0, 260) + "…" : t; };
  const rows = run.events.map((e) => `<div class="event ${e.ok ? "" : "err"}"><span class="n">${String(e.n).padStart(2, "0")}</span><div>
      <span class="who ${e.actor}">${e.actor}</span><span class="name">${esc(e.name)}</span> ${e.ok ? "" : '<span class="fail">refused</span>'}
      ${e.args && Object.keys(e.args).length ? `<div class="io">→ ${esc(cut(e.args))}</div>` : ""}${e.result ? `<div class="io">← ${esc(cut(e.result))}</div>` : ""}</div></div>`).join("");
  const title = `Tool events <small>${esc(run.engine || "no model")} · ${run.events.filter((e) => e.actor === "agent" && e.name !== "message").length} agent calls</small>`;
  put("events", ROLE === "pm" ? `<section class="card"><h2>${title}</h2>${rows}</section>` : `<section class="card"><details><summary>What the agent did (${run.events.length} events)</summary>${rows}</details></section>`);
}

function renderHistory(s) {
  const p = s.preview;
  const rows = s.history.map((h) => `<div class="event"><span class="n">r${h.revision}</span><div><b>${esc(h.client_decision)}</b> · client (demo identity) → accepted by ${esc(h.accepted_by)}
    <div class="io">source ${short(h.hash)} · check ${esc(h.check)} · ${money(h.settings.balance)} credit, free from ${money(h.settings.threshold)}, fee ${money(h.settings.fee)} · ${esc(h.engine)}</div></div></div>`).join("");
  put("history", `<section class="card"><h2>Local preview <small>revision ${s.revision} · only PM acceptance changes it</small></h2>
    <dl class="kv"><dt>${money(p.without_credit.subtotal)} order, no credit</dt><dd><code>${money(p.without_credit.total)}</code></dd>
    <dt>Same order with ${money(s.settings.balance)} credit</dt><dd><code>${money(p.with_credit.total)}</code> ${p.with_credit.credit ? "" : '<span class="muted">credit is not redeemable in this revision</span>'}</dd></dl>
    ${rows ? `<h2 style="margin-top:16px">Who approved what</h2>${rows}` : ""}</section>`);
}

function render(s) {
  state = s;
  $("request-card").hidden = ROLE !== "client";
  renderChips(s); renderHero(s); renderPath(s); renderBanner(s); renderAction(s); renderReview(s); renderEvidence(s); renderEvents(s); renderHistory(s);
}

async function refresh() {
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    if (r.ok) render(await r.json());
  } catch (e) { /* keep the last good view; the next poll retries */ }
}

document.addEventListener("click", (event) => {
  const b = event.target.closest("[data-act]");
  if (!b || !state || !state.run) return;
  const run = state.run, act = b.dataset.act;
  if (act === "assign") post("/api/pm/assign", { run_id: run.id });
  if (act === "decide") post("/api/client/decision", { run_id: run.id, evidence_id: run.decision_request.evidence_id, inputs_version: state.inputs_version, decision: b.dataset.decision });
  if (act === "accept") post("/api/pm/accept", { run_id: run.id, candidate_hash: run.verification.hash, verification_id: run.verification.id }, "Accepted. The local preview now runs the verified source.");
  if (act === "probe") post("/api/pm/probe", { run_id: run.id, kind: b.dataset.kind });
});
$("request-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const f = new FormData(event.target);
  post("/api/client/request", { request: f.get("request"), balance: f.get("balance"), threshold: f.get("threshold"), fee: f.get("fee") }, "Request sent to the project team.");
});
$("reset").addEventListener("click", () => post("/api/reset", {}, "Preview reset to the shop baseline."));
document.querySelectorAll("[data-tab]").forEach((a) => a.classList.toggle("on", a.dataset.tab === ROLE));
refresh();
setInterval(refresh, 1000);
