"use strict";
const ROLE = document.body.dataset.role;
const PM = ROLE === "pm";
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (c) => (c < 0 ? "−" : "") + "€" + Math.floor(Math.abs(c) / 100) + "." + String(Math.abs(c) % 100).padStart(2, "0");
const short = (h) => (h ? h.slice(0, 10) : "–");
const num = (n) => Number(n).toLocaleString("en-US");
const BUSY = ["assigned", "testing", "repairing"];
let state = null;
const cache = {};
const openDetails = new Set();

function put(id, html) {
  if (cache[id] === html) return false;
  cache[id] = html;
  $(id).innerHTML = html;
  return true;
}
const details = (id, summary, body, cls = "") => `<details data-id="${id}" class="${cls}" ${openDetails.has(id) ? "open" : ""}><summary>${summary}</summary>${body}</details>`;
document.addEventListener("toggle", (e) => {
  const id = e.target.dataset && e.target.dataset.id;
  if (id) e.target.open ? openDetails.add(id) : openDetails.delete(id);
}, true);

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
    else if (data.message || okText) toast(data.message || okText, true);
    await refresh();
    return r.ok;
  } catch (e) {
    toast("The server is not reachable.");
    return false;
  }
}

/* ---------- receipts and hero ---------- */
function receipt(title, r, o = {}) {
  const tag = o.deliveryTag ? `<span class="tag">${o.deliveryTag}</span>` : "";
  return `<article class="receipt ${o.cls || ""}" aria-label="${esc(title)}">
    <h3>${esc(title)}</h3><div class="shop">Synthetic shop</div>
    <div class="row"><span>Goods</span><span>${money(r.subtotal)}</span></div>
    <div class="row credit ${o.creditClass || ""}"><span>Loyalty credit</span><span>${r.credit ? money(-r.credit) : money(0)}</span></div>
    <div class="row delivery ${o.deliveryClass || ""}"><span>Delivery${tag}</span><span>${r.shipping === 0 ? "Free" : money(r.shipping)}</span></div>
    <div class="row total ${o.totalClass || ""}"><span>Amount due</span><span>${money(r.total)}</span></div>
  </article>`;
}

function kickerFor(genuine, live, fixtureText) {
  return genuine ? ["live", live] : ["fixture", fixtureText || "Not a live run"];
}

function fixedModel(c, key, kicker, tail) {
  const removed = c.first_attempt.shipping - c.corrected.shipping, saved = c.without_credit.total - c.corrected.total;
  return { key, kicker, fixed: true, left: ["First attempt", c.first_attempt], right: ["Corrected", c.corrected],
    head: `<span class="good">${money(removed)} delivery charge removed.</span>`,
    delta: ["good", "−" + money(removed), "removed from the first attempt"],
    sub: `The same ${money(c.corrected.subtotal)} order now costs <b>${money(c.corrected.total)}</b>, ${money(saved)} less than without credit. ${tail}` };
}

function heroModel(s) {
  const run = s.run;
  const first = run && run.evidence[run.first_failure_id];
  const example = first && first.result && (first.result.first_increase || first.result.first_policy_failure);
  const genuine = run && run.engine_live && run.verifier === "production";
  if (run && run.corrected && ["verified", "accepted"].includes(run.status)) {
    return fixedModel(run.corrected, "fixed" + run.id, kickerFor(genuine, "Live run · this build"),
      run.status === "accepted" ? `Accepted as revision ${run.accepted.revision}.` : "Verified. Waiting for the project team to accept.");
  }
  if (example) {
    const diff = example.after.total - example.before.total, n = first.result.increases;
    const head = diff > 0 ? `Spend ${money(example.after.credit)}. Pay ${money(diff)} more.`
      : `Spend ${money(example.after.credit)}. Save ${diff === 0 ? "nothing" : "only " + money(-diff)}.`;
    const sub = n > 0 ? `<b>${num(n)} of ${num(first.result.scanned)}</b> tested order values end with a higher bill. Smallest failing order: ${money(example.after.subtotal)} of goods.`
      : `No bill rises, but on <b>${num(first.result.delivery_failures)} of ${num(first.result.scanned)}</b> tested order values the delivery fee returns and eats the credit.`;
    return { key: "broken" + first.id, kicker: kickerFor(genuine, "Live run · this build"), left: ["Without credit", example.before], right: ["With credit", example.after], head, sub,
      delta: [diff > 0 ? "bad" : "flat", (diff > 0 ? "+" : diff < 0 ? "−" : "±") + money(Math.abs(diff)), diff > 0 ? "more to pay after using credit" : "difference after using credit"] };
  }
  if (run && !["accepted", "closed", "failed", "stopped", "held"].includes(run.status)) {
    // A run exists but has produced no evidence yet: show only what the checkout charges today, never an earlier result.
    const p = s.preview, diff = p.with_credit.total - p.without_credit.total;
    return { key: "pending" + run.id, kicker: ["", run.status === "requested" ? "Request sent, not started yet" : "No result yet"],
      left: ["Today · without credit", p.without_credit], right: ["Today · with credit", p.with_credit],
      head: run.status === "requested" ? "Request sent to the team." : run.status === "awaiting_answer" ? "The agent has a question for the team." : "The agent is testing the request.",
      sub: "These receipts show what the checkout charges today. Results appear here once the independent checks have run.",
      delta: ["flat", (diff < 0 ? "−" : "±") + money(Math.abs(diff)), "what credit changes today"] };
  }
  const last = s.history.slice().reverse().find((h) => h.receipts);
  if (last) return { ...fixedModel(last.receipts, "accepted" + last.revision, kickerFor(last.genuine, `Accepted revision ${last.revision}, live run`, `Accepted revision ${last.revision}, not a live run`), "This revision is what the checkout runs now."), quote: last.promise_quote };
  if (s.recording) {
    const c = s.recording.receipts, diff = c.first_attempt.total - c.without_credit.total;
    return { key: "rec", kicker: ["", `Recorded run, ${s.recording.recorded_at}`], left: ["Without credit", c.without_credit], right: ["With credit", c.first_attempt],
      head: `Spend ${money(c.first_attempt.credit)}. Pay ${money(diff)} more.`, quote: s.recording.promise_quote,
      sub: `<b>${num(s.recording.counts.increases)} of ${num(s.recording.scanned)}</b> tested order values ended with a higher bill in this saved run. Send a request to run it fresh.`,
      delta: ["bad", "+" + money(diff), "more to pay after using credit"] };
  }
  return { key: "illus", kicker: ["", "Illustration of the reported problem, no run yet"],
    left: ["Without credit", { subtotal: 6000, credit: 0, shipping: 0, total: 6000 }], right: ["With credit", { subtotal: 6000, credit: 1, shipping: 600, total: 6599 }],
    head: `Spend €0.01. Pay €5.99 more.`, delta: ["bad", "+€5.99", "more to pay after using credit"],
    sub: "A loyalty credit drops the order under the free-delivery threshold, so the delivery fee comes back." };
}

// Every figure in the client's decision comes from the verifier's evidence and the request's own amounts.
function verifiedLine(e) {
  if (!e) return "";
  const x = e.example, s = e.settings;
  const counts = e.increases > 0 ? `${num(e.increases)} of ${num(e.scanned)} tested order values end with a higher bill.`
    : `${num(e.delivery_failures)} of ${num(e.scanned)} tested order values lose free delivery when credit is used.`;
  const order = x ? `${money(x.before.subtotal)} of goods costs <b>${money(x.before.total)}</b> without credit and <b>${money(x.after.total)}</b> with ${money(x.after.credit)} credit${x.after.shipping > x.before.shipping ? `, because the ${money(x.after.shipping)} delivery fee returns` : ""}. ` : "";
  return `<p class="ask-note verified"><b>Checked independently.</b> ${order}${counts} <small>Free delivery from ${money(s.threshold)}, loyalty balance ${money(s.balance)}.</small></p>`;
}

function decisionBox(run) {
  const d = run.decision_request;
  if (!PM) return `<div class="ask"><span class="ask-label">Your decision</span><p class="q">${esc(d.question)}</p>
      ${verifiedLine(d.evidence_summary)}
      <p class="ask-note"><b>Agent's proposal:</b> ${esc(d.proposed_policy_change)} <small>Wording written by the AI model, which may not state figures.</small></p>
      <div class="actions"><button class="good" data-act="decide" data-decision="keep_free_delivery">Keep free delivery</button><button data-act="decide" data-decision="hold">Hold release</button></div></div>`;
  return `<div class="ask waiting"><span class="ask-label">Waiting for the client</span><p class="q">${esc(d.question)}</p>
      <p class="ask-note">Only the client can answer this. The project team cannot approve a business decision.</p></div>`;
}

function renderHero(s) {
  const m = heroModel(s), run = s.run, check = run && run.check;
  const worse = !m.fixed && m.right[1].shipping > m.left[1].shipping, up = m.right[1].total > m.left[1].total;
  const right = m.fixed ? { deliveryClass: "cool", deliveryTag: "removed", totalClass: "cool", cls: "right focus" }
    : { deliveryClass: worse ? "hot" : "", deliveryTag: worse ? "returned" : "", totalClass: up ? "hot" : "", cls: "right", creditClass: m.right[1].credit ? "spent" : "" };
  const left = m.fixed ? { deliveryClass: "hot", totalClass: "hot", cls: "dim" } : {};
  const working = run && BUSY.includes(run.status) && !run.first_failure_id;
  const kicker = working ? ["work", run.status === "repairing" ? "Agent is repairing the pricing code" : "Agent is working on the request"] : m.kicker;
  const quote = check ? check.promise_quote : m.quote;
  const asking = run && run.status === "awaiting_decision";
  const side = asking ? decisionBox(run)
    : quote ? `<blockquote><p>“${esc(quote)}”</p><footer>The shop promise the agent chose${PM && check ? `, tested as <code>${esc(check.comparison)}</code>` : ""}</footer></blockquote>` : "";
  put("hero", `<div class="hero-text">
      <span class="kicker ${kicker[0]}">${esc(kicker[1])}</span>
      <h1>${m.head}</h1><p class="sub">${m.sub}</p>${side}
    </div>
    <div class="receipts">${receipt(m.left[0], m.left[1], left)}
      <div class="delta ${m.delta[0]}"><strong>${m.delta[1]}</strong><small>${m.delta[2]}</small></div>
      ${receipt(m.right[0], m.right[1], right)}</div>`);
  const h = $("hero");
  if (h.dataset.key !== m.key) {  // animate once per new evidence, never on wording changes
    h.dataset.key = m.key;
    h.classList.remove("animate"); void h.offsetWidth; h.classList.add("animate");
  }
}

/* ---------- status ---------- */
const STEPS = ["Request", "Agent tests", PM ? "Client decides" : "You decide", "Agent repairs", "Team accepts"];
const AT = { requested: 0, assigned: 1, testing: 1, awaiting_answer: 1, awaiting_decision: 2, held: 2, repairing: 3, verified: 4, accepted: 5, closed: 5 };
function renderPath(s) {
  const run = s.run;
  let at = -1, stop = "";
  if (run) {
    if (run.status in AT) at = AT[run.status];
    else { at = run.phase === "repair" ? 3 : 1; stop = run.status === "failed" ? "failed" : "stopped"; }
    if (run.status === "held") stop = "release held";
  }
  const skipped = run && !run.decision_request && at > 2;
  put("path", STEPS.map((label, i) => {
    if (skipped && (i === 2 || i === 3)) return `<li class="skip"><span>${label}</span><em>not needed</em></li>`;
    const cls = i < at ? "done" : i === at ? (stop ? "stop" : "now" + (run && BUSY.includes(run.status) ? " busy" : "")) : "";
    return `<li class="${cls}"><span>${label}</span>${i === at && stop ? `<em>${stop}</em>` : ""}</li>`;
  }).join(""));
}

function renderChips(s) {
  if (!PM) {
    const ready = s.model && s.verifier === "production";
    return put("chips", `<span class="chip ${ready ? "ok" : "warn"}">Checkout revision ${s.revision}${ready ? "" : ", agent offline"}</span>`);
  }
  const v = { production: ["ok", "Verifier: independent · production"], missing: ["bad", "Verifier: not installed"] }[s.verifier] || ["warn", "Verifier: " + s.verifier];
  const m = s.model ? [s.model_live ? "ok" : "warn", "Model: " + s.model] : ["bad", "Model: no key configured"];
  put("chips", `<span class="chip">Revision ${s.revision} <code>${short(s.accepted_hash)}</code></span><span class="chip ${v[0]}">${esc(v[1])}</span><span class="chip ${m[0]}">${esc(m[1])}</span>`);
}

function renderBanner(s) {
  const run = s.run, out = [];
  if (s.verifier === "missing") out.push(`<div class="banner warn"><b>The independent verifier is not installed yet.</b> Requests can be written and shared, but the agent cannot be assigned. Nothing is simulated.</div>`);
  if (!s.model) out.push(`<div class="banner warn"><b>No AI model is connected.</b> The coding agent cannot run. No scripted run is shown in its place.</div>`);
  if (run && run.status === "awaiting_answer" && run.question) out.push(PM
    ? `<div class="banner warn"><b>The agent asked the team:</b> “${esc(run.question.question)}” It is paused until a teammate answers. <a href="/workspace">Answer in the workspace</a></div>`
    : `<div class="banner warn"><b>The agent asked the project team a question</b> and is waiting for their answer. Nothing is needed from you yet.</div>`);
  if (run && run.status === "closed") out.push(`<div class="banner"><b>Closed with no source change.</b> The independent checks pass on the code already accepted. The checkout still runs revision ${s.revision}.</div>`);
  if (run && run.status === "failed") out.push(`<div class="banner bad"><b>This run failed.</b> ${esc(run.error)} The checkout still runs revision ${s.revision}.</div>`);
  if (run && run.status === "stopped") out.push(`<div class="banner warn"><b>The agent stopped without changing anything.</b> ${esc(run.message)}</div>`);
  if (run && run.status === "held") out.push(`<div class="banner warn"><b>Release held by the client.</b> The checkout still runs revision ${s.revision}.</div>`);
  const notice = s.notices[s.notices.length - 1];
  const superseded = notice && run && run.status === "accepted" && run.ended_at >= notice.at;  // kept in the history, not over a later success
  if (notice && s.now - notice.at < 20 && !superseded) out.push(`<div class="banner warn">${esc(notice.text)}</div>`);
  put("banner", out.join(""));
}

/* ---------- agent activity ---------- */
const exprOf = (args, target) => ((args && args.replacements) || []).filter((r) => r.target === target).map((r) => r.expression)[0];
function describe(e, run) {
  const a = e.args || {}, r = e.result || {}, bad = !e.ok;
  switch (e.name) {
    case "request": return ["human", "Client sent the request", `“${a.request}”`];
    case "assign": return ["human", "Project team assigned the coding agent", ""];
    case "retry": return ["human", "Project team asked the agent to try again", ""];
    case "read_project": return ["done", "Read the checkout code, the request and the shop's promises", ""];
    case "propose_check": return bad ? ["warn", "Proposed a test, and the server rejected it", r.error]
      : ["done", "Chose the promise at risk and wrote a test for it", `“${a.promise_quote}” · the test was first tried on a lower, an equal and a higher bill`];
    case "write_candidate": {
      if (bad) return ["warn", "Tried an edit the server refused", r.error];
      const c = exprOf(a, "credit"), b = exprOf(a, "delivery_basis");
      return ["done", e.phase === "repair" ? "Repaired the pricing code" : "Wrote the requested change to the pricing code",
        [c && `credit = ${c}`, b && `delivery_basis = ${b}`].filter(Boolean).join(" · ")];
    }
    case "run_checks": {
      if (r.error) return ["warn", "The independent verifier blocked this run", r.error];
      const lead = `Independent verifier tested ${num(r.scanned)} order values`;
      if (r.passed) return ["good", lead + ": every check passes", "Higher bills 0 · credit errors 0 · delivery errors 0 · control orders pass"];
      const os = r.other_settings;
      if (os && os.failed && !r.increases && !r.credit_failures && !r.delivery_failures) return ["bad", `${lead}: clean at this task's settings, but ${os.failed} of ${os.checked} other settings fail`, "The same source breaks the business rules at another threshold, balance or fee, so it is not verified."];
      const ex = r.first_increase || r.first_policy_failure;
      const what = r.increases ? `${num(r.increases)} end with a higher bill` : r.credit_failures ? `${num(r.credit_failures)} apply the wrong credit` : `${num(r.delivery_failures)} lose free delivery`;
      return ["bad", `${lead}: ${what}`, ex ? `Smallest conflicting order: ${money(ex.after.subtotal)} of goods costs ${money(ex.after.total)} instead of ${money(ex.before.total)}` : ""];
    }
    case "request_decision": return bad ? ["warn", /figures/.test(r.error || "") ? "Its wording for the client contained figures, so the server refused it" : "Tried to ask the client without valid evidence", r.error] : ["ask", "Asked the client one question and paused", a.proposed_policy_change];
    case "decision": return ["human", `Client chose “${a.decision}”`, ""];
    case "submit_for_review": return bad ? ["warn", "Tried to submit an unverified change", r.error] : ["done", "Sent the verified change to the project team", ""];
    case "accept": return ["good", `Project team accepted it as revision ${r.revision}`, "The server rechecked the staged file first"];
    case "fake_fix": return ["human", `Project team tested a fake fix: ${a.kind}`, r.passed ? "It passed" : "Rejected by the verifier"];
    case "nudge": return ["warn", "The agent replied without using a tool; the server told it to continue", ""];
    case "message": return ["note", PM ? "Agent note (model-generated text, figures not verified)" : "The agent left a working note for the team", PM ? r.text : ""];
    case "ask_team": return bad ? ["warn", "Tried to ask the team a question", r.error] : ["ask", "Asked the project team a question and paused", PM ? a.question : ""];
    case "answer": return ["good", "A teammate answered the agent", PM ? `${a.by}: ${a.answer}` : ""];
    case "close_no_change": return ["good", `Project manager closed it with no source change`, `The checkout still runs revision ${r.revision}`];
    case "cancel": return ["warn", "The task was cancelled", "Nothing was applied"];
    case "failure": return ["bad", "Run failed", r.reason];
    default: return ["done", e.name, ""];
  }
}

function renderActivity(s) {
  const run = s.run;
  if (!run) return put("activity", "");
  const cut = (v) => { const t = JSON.stringify(v, null, 1); return t.length > 1400 ? t.slice(0, 1400) + "\n…" : t; };
  const rows = run.events.filter((e) => PM || e.name !== "message").map((e) => {
    const [kind, title, detail] = describe(e, run);
    const raw = PM && (e.args || e.result) ? details("ev" + run.id + e.n, "Show raw data", `<pre>${esc(e.name)}\n→ ${esc(cut(e.args || {}))}\n← ${esc(cut(e.result || {}))}</pre>`, "raw") : "";
    return `<li class="${kind}"><i aria-hidden="true"></i><div><b>${esc(title)}</b>${detail ? `<p>${esc(detail)}</p>` : ""}${raw}</div><span class="who">${e.actor === "agent" ? "agent" : e.actor === "pm" ? "team" : e.actor}</span></li>`;
  });
  if (BUSY.includes(run.status)) {
    const secs = run.waiting_since ? Math.max(0, Math.round(s.now - run.waiting_since)) : 0;
    rows.push(`<li class="live"><i aria-hidden="true"></i><div><b>${run.status === "repairing" ? "Agent is repairing the code" : "Agent is working"}</b><p>${secs} s on this step${PM && s.limits.timeout ? `, stops at ${Math.round(s.limits.timeout)} s. Tool call ${run.calls} of ${s.limits.tool_calls}.` : ""}</p></div></li>`);
  }
  const engine = run.engine_live ? "Live AI model" : run.engine ? "Scripted stand-in, not AI" : "No model";
  put("activity", `<section class="card"><h2>What the agent did <small>${PM ? esc(run.engine || "no model") : engine}</small></h2><ol class="timeline">${rows.join("")}</ol></section>`);
}

/* ---------- role panels ---------- */
function requestSummary(run) {
  const st = run.settings;
  return `<p class="request-quote">“${esc(run.request)}”</p>
    <div class="settings"><span class="pill">Loyalty balance ${money(st.balance)}</span><span class="pill">Free delivery from ${money(st.threshold)}</span><span class="pill">Delivery fee ${money(st.fee)}</span></div>`;
}

function renderAction(s) {
  const run = s.run;
  let html = "";
  if (!run) html = PM ? `<section class="card"><h2>Inbox</h2><p class="muted">No request yet. It appears here as soon as the client sends one.</p></section>` : "";
  else {
    const canAssign = PM && ["requested", "failed", "stopped"].includes(run.status);
    html += `<section class="card"><h2>${PM ? "Client request" : "Your request"}${PM ? ` <small>${esc(run.id)}</small>` : ""}</h2>${requestSummary(run)}
      ${canAssign ? `<div class="actions"><button class="primary" data-act="assign">${run.status === "requested" ? "Assign to the coding agent" : "Retry with the coding agent"}</button></div>` : ""}
      ${!PM && run.status === "requested" ? `<p class="muted">Shared with the project team. Waiting for them to assign the coding agent.</p>` : ""}
      ${run.approval ? `<p class="pass decided">✓ ${PM ? "Client" : "You"} chose “Keep free delivery” for exactly this request and these amounts.${PM ? ` Bound to revision ${run.approval.base_revision} and check ${esc(run.approval.check_id)}.` : " Changing any amount needs a new decision."}</p>` : ""}
      ${run.status === "held" ? `<p class="fail decided">Release held. Nothing changed in the checkout.</p>` : ""}</section>`;
  }
  put("action", html);
}

function diffHtml(diff) {
  return `<pre class="diff">${diff.split("\n").filter((l) => l !== "").map((l) => {
    const cls = l.startsWith("@@") ? "hunk" : l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : "ctx";
    return `<span class="${cls}">${esc(l)}</span>`;
  }).join("")}</pre>`;
}

const CHECKS = [
  ["comparison_failures", "The agent's test holds", "the frozen comparison"],
  ["increases", "Amount due never rises", "compared with using no credit"],
  ["credit_failures", "Credit applied at face value", "credit = min(balance, goods)"],
  ["delivery_failures", "Delivery decided before credit", "the policy the client must approve"],
  ["zero_balance_failures", "No credit, no change", "zero-balance orders stay identical"],
];
function checksTable(columns) {
  const head = columns.map(([name]) => `<th class="n">${esc(name)}</th>`).join("");
  const rows = CHECKS.map(([key, label, note]) => `<tr><td>${label}<small>${note}</small></td>${columns.map(([, r]) =>
    `<td class="n ${r[key] ? "fail" : "pass"}">${r[key] ? `✗ ${num(r[key])} fail` : "✓ 0 fail"}</td>`).join("")}</tr>`).join("");
  const controls = `<tr><td>Extra control orders<small>other balances around the threshold and at €70</small></td>${columns.map(([, r]) =>
    `<td class="n ${r.control_failures.length ? "fail" : "pass"}">${r.control_failures.length ? "✗ " + r.control_failures.length + " fail" : "✓ all pass"}</td>`).join("")}</tr>`;
  const others = columns.some(([, r]) => r.other_settings) ? `<tr><td>Other settings<small>same rules at other thresholds, balances and fees</small></td>${columns.map(([, r]) => {
    const o = r.other_settings;
    return !o ? `<td class="n">not run</td>` : `<td class="n ${o.failed ? "fail" : "pass"}">${o.failed ? "\u2717 " + o.failed + " of " + o.checked + " fail" : "\u2713 " + o.checked + " pass"}</td>`;
  }).join("")}</tr>` : "";
  return `<div class="scroll"><table class="checks"><thead><tr><th>Tested on ${num(columns[0][1].scanned)} basket values from €0.01 to €100.00</th>${head}</tr></thead><tbody>${rows}${controls}${others}</tbody></table></div>`;
}

function probeHtml(p) {
  if (p.result.error) return `<div class="probe"><div class="verdict-big fail"><b>Rejected</b><span>${esc(p.label)}: ${esc(p.result.error)}</span></div>${diffHtml(p.diff)}</div>`;
  const r = p.result, worst = CHECKS.map(([k, label]) => [r[k], label]).sort((a, b) => b[0] - a[0])[0];
  const why = p.passed ? "passes every check" : worst[0] ? `${num(worst[0])} of ${num(r.scanned)} order values fail “${worst[1]}”` : r.control_failures.length ? `${r.control_failures.length} control orders fail` : `fails at ${r.other_settings ? r.other_settings.failed : "some"} other settings`;
  return `<div class="probe"><div class="verdict-big ${p.passed ? "pass" : "fail"}"><b>${p.passed ? "Passed" : "Rejected"}</b><span>${esc(p.label)}: ${why}</span></div>
    <p class="muted">The agent's staged candidate is untouched (<code>${short(p.staged_hash_after)}</code>).</p>${diffHtml(p.diff)}${checksTable([["This fake fix", r]])}</div>`;
}

function evidenceBody(run) {
  const first = run.evidence[run.first_failure_id], latest = run.evidence[run.latest_evidence_id];
  const columns = [];
  if (first && first.result) columns.push(["First attempt", first.result]);
  if (latest && latest.result && latest !== first) columns.push([latest.result.passed ? "After repair" : "Latest attempt", latest.result]);
  const t = run.check.self_test;
  const how = `<dl class="kv"><dt>Promise</dt><dd>“${esc(run.check.promise_quote)}”</dd><dt>Frozen check</dt><dd><code>${esc(run.check.comparison)}</code></dd>
    <dt>Meaning</dt><dd>${esc(run.check.explanation)}</dd>
    <dt>Check tested first</dt><dd>lower bill ${t.lower ? "passes" : "fails"} · equal bill ${t.equal ? "passes" : "fails"} · higher bill ${t.higher ? "passes" : "<b>fails</b>"}</dd>
    <dt>Verifier</dt><dd>${esc(run.verifier)}${latest && latest.error ? ` · <span class="fail">${esc(latest.error)}</span>` : ""}</dd></dl>`;
  return `<p>The shop promise being protected: “${esc(run.check.promise_quote)}”</p>
    ${columns.length ? checksTable(columns) : '<p class="muted">No completed scan yet.</p>'}
    <p class="muted">Counts are tested basket values for these settings, not customers.</p>
    ${details("how" + run.id, "How the agent's test works", how)}`;
}

// What the change does, in words, from the expressions the agent actually wrote (last accepted write wins).
function changeSummary(run) {
  const set = {};
  run.events.filter((e) => e.name === "write_candidate" && e.ok).forEach((e) => ["credit", "delivery_basis"].forEach((k) => { const x = exprOf(e.args, k); if (x) set[k] = x.replace(/\s+/g, ""); }));
  const out = [];
  if (set.credit) out.push(set.credit === "0" ? "Loyalty credit is not taken off the bill."
    : set.credit === "min(balance,subtotal)" || set.credit === "min(subtotal,balance)" ? "Loyalty credit is now taken off the bill, up to the value of the goods."
    : `Loyalty credit is now worked out as <code>${esc(set.credit)}</code>.`);
  if (set.delivery_basis) out.push(set.delivery_basis === "subtotal" ? "Free delivery is now decided on the goods before credit is taken off, so using credit can no longer bring the delivery fee back."
    : set.delivery_basis === "subtotal-credit" ? "Free delivery is still decided on the goods after credit, as before."
    : `Free delivery is now decided on <code>${esc(set.delivery_basis)}</code>.`);
  return out.length ? out.map((t) => `<p class="plain" style="margin:0 0 8px;font-size:15.5px">${t}</p>`).join("") : `<p class="plain" style="margin:0 0 8px;font-size:15.5px">The agent changed the pricing rules.</p>`;
}

function renderReview(s) {
  const run = s.run;
  let html = "";
  if (run && run.candidate) {
    const c = run.candidate, v = run.verification, verified = v && v.hash === c.hash;
    const source = `<dl class="kv"><dt>Staged hash</dt><dd><code>${short(c.hash)}</code> ${verified ? '<span class="pass">= verified hash</span>' : '<span class="muted">not verified</span>'}</dd>
      <dt>Base</dt><dd>revision ${run.base_revision} · <code>${short(run.base_hash)}</code></dd></dl>${diffHtml(c.diff)}`;
    const summary = `${changeSummary(run)}${c.rationale ? `<p class="muted">The agent's reason: ${esc(c.rationale)}</p>` : ""}
      ${verified ? `<p class="pass decided">✓ The independent check passed on exactly this change.</p>` : ""}`;
    if (PM) {
      html += `<section class="card"><h2>Proposed change <small>to the shop's pricing rules</small></h2>${summary}${details("code" + run.id, "Show the code", source)}
        ${run.status === "verified" && v.hash === s.accepted_hash ? `<p class="muted"><b>The agent produced no change.</b> The code is identical to revision ${s.revision} and the independent checks pass on it. Closing keeps revision ${s.revision}. This alone does not prove the request needed no work.</p><div class="actions"><button class="good" data-act="close">Acknowledge and close · keep revision ${s.revision}</button></div>` : ""}
        ${run.status === "verified" && v.hash !== s.accepted_hash ? `<div class="actions"><button class="good" data-act="accept">Accept this change <small>version ${short(v.hash)}</small></button></div><p class="muted">The checkout changes only after you accept. The server checks the file once more first.</p>` : ""}
        ${run.status === "closed" ? `<p class="pass decided">✓ Closed without a change. The checkout still runs revision ${run.closed.revision} <code>${short(run.closed.hash)}</code>.</p>` : ""}
        ${run.status === "accepted" ? `<p class="pass decided">✓ Accepted as revision ${run.accepted.revision}. The checkout now runs exactly the version that was tested (<code>${short(run.accepted.hash)}</code>).</p>` : ""}</section>`;
      if (run.check) html += `<section class="card"><h2>Proof it works</h2>${evidenceBody(run)}</section>`;
      if (!BUSY.includes(run.status)) html += `<section class="card"><h2>Try a shortcut fix</h2>
        <p class="muted" style="margin-top:-6px">Quick fixes a person might try instead. Each goes through the same independent check as the agent's change.</p>
        <div class="actions"><button data-act="probe" data-kind="disable_credit">Disable loyalty credit</button><button data-act="probe" data-kind="free_delivery_everywhere">Make all delivery free</button><button data-act="probe" data-kind="one_cent_special_case">Special-case one cent</button></div>
        ${run.probes.slice().reverse().map(probeHtml).join("")}</section>`;
    } else {
      html += `<section class="card"><h2>What the agent changed</h2>${changeSummary(run)}${details("tech", "Proof and code", (run.check ? evidenceBody(run) : "") + diffHtml(c.diff))}</section>`;
    }
  }
  put("review", html);
}

function renderHistory(s) {
  const rows = s.history.slice().reverse().map((h) => `<li><b>Revision ${h.revision}</b> · client: ${esc(h.client_decision)} · accepted by the project team
    <p>${money(h.settings.balance)} credit, free delivery from ${money(h.settings.threshold)}, fee ${money(h.settings.fee)}${PM ? ` · source ${short(h.hash)} · ${esc(h.engine)}` : ""}</p></li>`).join("");
  const refused = PM && s.notices.length ? details("refused", `Refused or replaced actions (${s.notices.length})`, `<ul class="log">${s.notices.slice().reverse().map((n) => `<li><p>${new Date(n.at * 1000).toLocaleTimeString()} · ${esc(n.text)}</p></li>`).join("")}</ul>`, "raw") : "";
  put("history", rows || refused ? `<section class="card"><h2>Who approved what</h2><ul class="log">${rows}</ul>${refused}</section>` : "");
}

/* ---------- checkout preview ---------- */
const ITEMS = ["Linen apron", "Stoneware mug", "Olive wood board"];
const UNIT = 2000;
const basket = { qty: [1, 1, 1], extra: 0, useCredit: true, key: "", quote: null, rev: 0 };
const basketTotal = () => basket.qty.reduce((a, q) => a + q * UNIT, 0) + basket.extra;
function fillTo(target) {
  const n = Math.min(15, Math.floor(target / UNIT));
  basket.qty = ITEMS.map((_, i) => Math.floor(n / 3) + (i < n % 3 ? 1 : 0));
  basket.extra = target - n * UNIT;
}
async function loadQuote() {
  const total = basketTotal();
  if (total < 1 || total > 10000) { basket.quote = null; return renderCheckout(); }
  try {
    const r = await fetch("/api/quote?subtotal=" + total, { cache: "no-store" });
    basket.quote = r.ok ? await r.json() : null;
  } catch (e) { basket.quote = null; }
  renderCheckout();
}
function renderCheckout() {
  if (!state) return;
  const q = basket.quote, total = basketTotal(), st = state.settings;
  // Delivery wording: the accepted texts only, with amounts already filled in by the server. Always escaped.
  const dv = state.delivery, tx = dv && dv.texts, word = (k) => (tx && typeof tx[k] === "string" ? esc(tx[k]) : "");
  const lines = ITEMS.map((name, i) => `<div class="line"><span>${name}<small>${money(UNIT)} each</small></span>
      <span class="qty"><button data-act="qty" data-i="${i}" data-d="-1" aria-label="One less ${name}">−</button><b>${basket.qty[i]}</b><button data-act="qty" data-i="${i}" data-d="1" aria-label="One more ${name}">+</button></span>
      <span class="amt">${money(basket.qty[i] * UNIT)}</span></div>`).join("")
    + (basket.extra ? `<div class="line"><span>Other items</span><span></span><span class="amt">${money(basket.extra)}</span></div>` : "");
  let sums = `<p class="muted">Baskets from €0.01 to €100.00 can be priced.</p>`;
  if (q) {
    const r = basket.useCredit ? q.with_credit : q.without_credit, saved = q.without_credit.total - r.total;
    const note = !basket.useCredit ? "" : r.credit === 0 ? `<p class="co-note">Loyalty credit isn't taken off yet. That starts once the team accepts the agent's change.</p>`
      : saved > 0 ? `<p class="co-note good">You save ${money(saved)} with your credit.</p>` : `<p class="co-note bad">Using credit costs ${money(-saved)} more on this order.</p>`;
    sums = `<div class="sum"><span>Goods</span><span>${money(r.subtotal)}</span></div>
      <div class="sum"><span>Loyalty credit</span><span>${r.credit ? money(-r.credit) : "–"}</span></div>
      <div class="sum"><span>${tx ? word("delivery_label") : `Delivery <small>free from ${money(st.threshold)}</small>`}</span><span>${r.shipping ? money(r.shipping) : "Free"}</span></div>
      ${tx ? `<p class="co-copy ${r.shipping ? "" : "reached"}" data-copy="delivery-status">${r.shipping ? word("free_delivery_progress") + " " + word("delivery_fee_note") : word("free_delivery_reached")}</p>` : ""}
      <div class="sum grand"><span>To pay</span><span>${money(r.total)}</span></div>${note}`;
  }
  put("checkout", `<section class="card checkout"><h2>Checkout preview <small>pricing revision ${state.revision}${dv ? `, wording revision ${esc(dv.revision)}` : ""}</small></h2>
    ${tx ? `<p class="co-banner" data-copy="free_delivery_banner">${word("free_delivery_banner")}</p>` : dv ? `<p class="co-banner na">Delivery wording unavailable.</p>` : ""}
    ${lines}
    <label class="credit-toggle"><input type="checkbox" data-act="credit" ${basket.useCredit ? "checked" : ""}> Use my ${money(st.balance)} loyalty credit</label>
    ${sums}
    <div class="actions"><button data-act="fill">Fill basket to exactly ${money(st.threshold)}</button></div>
    <p class="muted">Prices and wording here change only when the project team accepts a new revision.</p></section>`);
}
function syncCheckout(s) {
  const key = s.settings.threshold + ":" + s.settings.balance + ":" + s.settings.fee;
  if (basket.key !== key) { basket.key = key; fillTo(s.settings.threshold); basket.rev = -1; }
  if (basket.rev !== s.revision) { basket.rev = s.revision; loadQuote(); } else renderCheckout();
}

function render(s) {
  state = s;
  $("request-card").hidden = PM;
  renderChips(s); renderHero(s); renderPath(s); renderBanner(s); renderAction(s); renderActivity(s); renderReview(s); renderHistory(s); syncCheckout(s);
}

async function refresh() {
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    if (r.ok) render(await r.json());
  } catch (e) { /* keep the last good view; the next poll retries */ }
}

document.addEventListener("click", (event) => {
  const b = event.target.closest("[data-act]");
  if (!b || !state) return;
  const run = state.run, act = b.dataset.act;
  if (act === "qty") { const i = +b.dataset.i; basket.qty[i] = Math.max(0, Math.min(5, basket.qty[i] + +b.dataset.d)); return loadQuote(); }
  if (act === "fill") { fillTo(state.settings.threshold); return loadQuote(); }
  if (act === "credit") { basket.useCredit = b.checked; return renderCheckout(); }
  if (!run) return;
  if (act === "assign") post("/api/pm/assign", { run_id: run.id });
  if (act === "decide") post("/api/client/decision", { run_id: run.id, evidence_id: run.decision_request.evidence_id, inputs_version: state.inputs_version, decision: b.dataset.decision });
  if (act === "accept") post("/api/pm/accept", { run_id: run.id, candidate_hash: run.verification.hash, verification_id: run.verification.id }, "Accepted. The checkout now runs the verified source.");
  if (act === "close") post("/api/pm/close", { run_id: run.id }, "Closed. No source change, the accepted revision is unchanged.");
  if (act === "probe") post("/api/pm/probe", { run_id: run.id, kind: b.dataset.kind });
});
const form = $("request-form");
const sendRequest = () => {
  const f = new FormData(form);
  return post("/api/client/request", { request: f.get("request"), balance: f.get("balance"), threshold: f.get("threshold"), fee: f.get("fee") }, "Request sent to the project team.");
};
form.addEventListener("submit", (event) => { event.preventDefault(); sendRequest(); });
$("fresh").addEventListener("click", async () => {
  // A fresh example starts from the original shop, otherwise an already accepted fix leaves nothing to find.
  if (state && state.revision > 1 && !(await post("/api/reset", {}))) return;
  form.request.value = "A shopper has €2.43 left in rewards. Let them redeem the full balance without changing our delivery policy.";
  form.balance.value = "2.43"; form.threshold.value = "75.37"; form.fee.value = "6.00";
  sendRequest();
});
$("reset").addEventListener("click", () => post("/api/reset", {}, "Preview reset to the shop baseline."));
document.querySelectorAll("[data-tab]").forEach((a) => a.classList.toggle("on", a.dataset.tab === ROLE));
refresh();
setInterval(refresh, 1000);
// Presence: this tab tells the shared workspace it is open. The entry expires when the heartbeats stop.
const SESSION = crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2);
const WHO = PM ? (["maya", "jonas", "lena"].includes(sessionStorage.getItem("oc_member")) ? sessionStorage.getItem("oc_member") : "maya") : "clara";
const beat = () => fetch("/api/workspace/heartbeat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session: SESSION, member: WHO, view: ROLE }) }).catch(() => {});
beat(); setInterval(beat, 3000);
