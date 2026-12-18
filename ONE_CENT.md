# One Cent | Build brief for Claude Code and Grok Build

Vienna · 18 December 2026 · Solo-friendly · Local demo · Submit by 17:30 CET · Published cutoff 18:00 CET

**The first frame should work with the sound off.** A customer spends €0.01 of loyalty credit. Their bill jumps from €60.00 to €65.99. The delivery line turns red. The client sees the order that proves the problem, approves a policy change and watches a coding agent fix it.

## 1. Start here | For the builder

Save this file in a new project directory. Keep it as a task brief. It contains examples, answers and judging strategy that the running product must never receive. Do not copy it into a runtime system prompt. Start Claude Code from the project directory using your Max account. Paste the following instruction.

> Read @ONE_CENT.md completely. Build One Cent in this workspace. Follow the build order, acceptance tests and scope cuts below. Inspect existing files first. Give me a five-line implementation plan, then start immediately. Preserve unrelated work. Use the actual time remaining. First prove a real model can choose a promise and call a local check on a novel input. Build the shortest working path through two browser views. Run tests after each slice and verify the actual UI. At the first milestone, show me the Grok Build handoff and identify the files you have reserved for it. Keep working on the non-overlapping tasks. Keep the protected checker separate from the model. Never label fixtures as live AI. Continue independent work if credentials are unavailable. Finish with run commands, verified results, unfinished items and the exact two-minute recording route. Do not push, publish, spend on infrastructure or submit anything for me.

**Use Grok Build during development.** The event scores this separately. Once Claude has defined the data contracts, give Grok Build the independent checker and the regression work below. Keep the two tools on different files. If working sequentially, finish the model probe, use Grok Build for the checker, then have Claude integrate the UI. Do not overwrite another tool's work.

> Read @ONE_CENT.md, especially sections 4–8. Own the protected verifier and its tests only. Inspect the team's interface first. Implement integer-cent enumeration, find the smallest failing order, reject the deceptive fixes and test stale approvals with the public service interface when available. Derive expected answers independently of the candidate. Start with a failing test. Run it, implement the checker, rerun it and report exact commands, outputs and limitations. Do not change the app's pricing code or lower the test standard. If another tool has already implemented the verifier, independently attack it with the edge cases and fix genuine gaps.

**Keep evidence as you work.** Save one real failing test, the change Grok Build made and the passing run. Capture the relevant diff or commit ID. A runtime Grok API call and a Grok Build development session are different evidence. Record both honestly. An AGENTS.md file alone proves little.

## 2. Why build this

A [merchant reported this exact class of problem](https://community.shopify.com/t/how-can-i-avoid-this-embarassing-and-bizarre-situation-at-the-checkout/339407). A coupon pushed the order below a shipping threshold, leaving the buyer paying more. This is one public report of a policy conflict. It does not establish a general platform defect, frequency or lost revenue. One Cent uses a fictional shop and a loyalty credit to make the failure reproducible.

The customer for the product is a small software agency maintaining a client's checkout. A store owner asks for a change. The team needs to discover which existing promise the change breaks, get the owner's decision and deliver a tested revision. The distinguishing evidence is an actual receipt, an approval bound to a specific change and a source edit that survives a second test.

**The hard objection** — “A for-loop could find that.” The loop counts cases. The agent has to interpret an unseen request, locate the relevant promises, author the comparison and candidate code, use the result to identify the policy conflict, request authority, and repair the source. If the demo still completes when all model calls are removed, the agent has too little responsibility.

## 3. Product and scope

Build one client project with two browser roles sharing one server-side revision. One laptop and two windows are enough. Keep roles plainly labeled as demo identities. The people reviewing the change need no terminal. There are no real orders, customer records, payment gateways or production deployments.

- **Client** enters a request and settings, examines the receipt, approves changing delivery eligibility or holds the release. They never have to understand a diff.
- **Project team** assigns the request to the coding agent, sees the exact evidence and source changes, tests the preview and accepts a verified revision. The team cannot approve the client's business decision.
- **Coding agent** operates on a disposable working copy of the client project. It can read the brief and relevant sources, propose and test restricted Python changes, and save a candidate. It cannot change the approved policy, checker or role permissions.
- **Independent verifier** reruns the frozen comparison and protected business checks against the same candidate used for the preview. It owns the pass/fail decision.

Target **Imploa · Beyond the Terminal** if the two browser views genuinely share planning, coding and review of a client project. Enter **Open** if only the agent and receipt demo work. Every project competes for the overall prize. The form allows one challenge choice. No assumption about collecting both awards.

## 4. Exact shop model

Represent every amount as integer cents. Parse money at the boundary, reject more than two decimals and format consistently as €60.00. The synthetic order is three €20 items. There is one flat delivery fee, no taxes and no other discounts. The sweep also tests hypothetical goods subtotals outside this particular basket.

| Policy input | Initial value | Meaning |
| --- | ---: | --- |
| Goods subtotal | 6000 | Three items at 2000 cents each |
| Loyalty balance | 1 | Spendable amount, capped at goods subtotal |
| Free delivery threshold | 6000 | Free at or above the threshold, inclusive |
| Delivery fee | 600 | Charged below the threshold |
| Search interval | 1–10000 | Inclusive integer-cent subtotals, one fixed balance and policy per run |

The existing shop has no credit redemption. Its existing delivery calculation uses goods after reductions. The request authorizes redemption only. Keep the delivery basis locked during the first attempt. This gives the initial failure a real business reason. Do not secretly tell the model to write a bad patch.

**Client request**

> Let customers spend their remaining loyalty balance at checkout, even a single cent. Keep our existing delivery rules unless I approve a change.

**Create PROMISES.md in the sample project** with these four sentences. Do not add a solution, target subtotal or selected promise ID.

- Spending available loyalty credit must never increase the amount due.
- A valid credit must reduce the price of goods by its face value up to the merchandise subtotal.
- Returning all items separately must refund exactly what was paid for those goods.
- The order confirmation should preserve the customer's selected language.

| Receipt line | Before request | First implementation | Approved repair |
| --- | ---: | ---: | ---: |
| Goods | €60.00 | €60.00 | €60.00 |
| Loyalty credit | €0.00 | −€0.01 | −€0.01 |
| Delivery | Free | €6.00 | Free |
| **Amount due** | **€60.00** | **€65.99** | **€59.99** |

**Avoid a credibility mistake.** The bill rose by €5.99 compared with no credit. The repair removes €6.00 from the broken bill. The buyer saves €0.01 compared with no credit. Display the correct comparison for each state. Never claim the €5.99 increase is a €5.99 overcharge against the repaired bill.

## 5. Agent contract

Use one real tool-calling model with a bounded loop. A good default is the event's Grok API through a replaceable server-side adapter. Verify the model ID and endpoint with the credits provided on site. Claude Max can power your coding session. It does not provide API credits for the app. Never copy a subscription token into a backend or send secrets to the browser.

**Runtime instruction for the agent** — Start with the paragraph below and the tool schemas. Keep test answers, the build brief, demonstration script and hidden acceptance cases outside the model context.

> You are the coding agent for one shop. Implement only the change the client authorized. Read the current source, request and promises. Quote the relevant sentence exactly. Write a comparison that would reveal a broken promise. Use tools for arithmetic and evidence. Keep unrelated policies unchanged. If fulfilling the request conflicts with another rule, show the smallest failing example and ask one concrete question. Never assume permission. After approval, edit only authorized expressions, rerun the original comparison and inspect independent failures. Stop on unsupported requests, ambiguous authority or repeated failure. Report only tool-observed results. Never claim a change has been applied until the server confirms it.

| Tool | Input and output | Enforced boundary |
| --- | --- | --- |
| read_project | Return request, settings, revision, promises and editable pricing source | Allowlisted project files only |
| propose_check | Exact promise quote, comparison, plain explanation, variable to scan | Validate quote and comparison, freeze before first test |
| write_candidate | Base revision, allowed expression replacements, short rationale | Write a real staged pricing.py, return source hash and unified diff |
| run_checks | Candidate hash, frozen check ID | Server returns first failure, two receipts, failure count, coverage and protected results |
| request_decision | Evidence ID, proposed policy change and what stays unchanged | Pause the run. Only the client view can supply a decision |
| submit_for_review | Candidate hash and successful verification ID | PM sees the diff and receipt. Only the PM can accept |

Give tools to the model only when available in that state. Return structured tool outcomes to the next model turn. Cap at ten tool calls per phase, one repair retry and a visible timeout. Preserve the last good revision. If the API fails, show a labeled retry or saved run. No fabricated tool events or hidden fallback pretending to be live.

**Test authorship** — Let the model express its comparison in a tiny safe language over before.total, after.total, subtotal, balance and credit. It must reference both receipts. Support integer arithmetic and one comparison. For example, the expected interpretation of the first promise is after.total ≤ before.total. The verifier still checks actual credit and delivery independently. Reject a comparison that always passes, even on a deliberately higher bill. Test the comparison itself with a lower, equal and higher total before accepting it.

**Authority** — The independent delivery check below represents the proposed alternative until approved. Flag it as a decision for the client. A rejection keeps the existing preview unchanged.

**Mandatory decision** — “Should customers keep free delivery when loyalty credit takes their goods below the threshold?” Offer “Keep free delivery” and “Hold release.” Do not silently change a conflicting policy. Approval covers this request, settings, source revision, proposed delivery change and frozen test. Invalidate it on any input change. Bind PM acceptance to the verified repaired hash. Repeat clicks must not apply a second change.

**Genuinely fresh demo** — Have a teammate supply new wording during the recording. A rehearsal example is “A shopper has €2.43 left in rewards. Let them redeem the full balance without changing our delivery policy.” Change the threshold and credit. Pass only the new request and policy inputs to the agent. The model must select evidence and author a check again or explain why a frozen check still applies. An unsupported request such as changing the confirmation language must not run a pricing repair.

## 6. Implementation choices for speed

Prefer the team's familiar stack. If starting empty, use Python 3.11+, FastAPI, one small frontend served from the same origin, local files for the synthetic client and a single in-memory project with versioned updates. Polling once a second is enough for the two views. A database, background queue, sign-up flow and multi-agent framework are unnecessary for this demo.

Suggested boundaries are shop/pricing.py and shop/PROMISES.md for client source, agent.py for the model loop, tools.py for validated actions, verifier.py and tests/ for independent checks, and app.py for shared revision state. Never mount the repository, environment or project directory as static assets.

**Use a real edit with a narrow execution boundary.** Start with a trusted Python quote function whose editable lines assign credit and the delivery eligibility basis. The model writes expressions from known variable names, integer literals, addition, subtraction, min and max. Parse and validate a small syntax tree, reject everything else and interpret only approved nodes. Keep the function shell and all other statements immutable. Never execute arbitrary model text. If using a genuinely isolated runner instead, give it only a disposable copy, no credentials or network and a hard timeout.

The source rendered in the diff, the tested candidate and the checkout preview must share one hash and semantics. Re-read the staged file. Reject edits outside the authorized lines. Run a parity test on trusted fixtures. Never show a diff beside unrelated display arithmetic. Label the restricted editing scope in the README and demo.

**State path** — Request → assigned → testing → client decision → repairing → verified → PM acceptance. Hold, failure and stale revision are explicit outcomes. If no promise fails, show the evidence and allow ordinary review with no invented conflict. Only acceptance updates the local preview. Give the demo a clean reset.

## 7. Independent acceptance tests

For each subtotal s, balance b, threshold t and fee f, the independent reference after authorization is amount due = s − min(b,s) + (f if s < t else 0). Implement the oracle independently from the editable source. Freeze the original test. Preserve the first failure as a regression case. Count strict increases and policy mismatches separately.

| Threshold | Balance | Fee | Increased bills before repair | First failing goods subtotal | Bad bill → corrected bill |
| ---: | ---: | ---: | ---: | ---: | ---: |
| €60.00 | €0.01 | €6.00 | 1 | €60.00 | €65.99 → €59.99 |
| €60.00 | €0.02 | €6.00 | 2 | €60.00 | €65.98 → €59.98 |
| €50.00 | €5.00 | €6.00 | 500 | €50.00 | €51.00 → €45.00 |
| €75.37 | €2.43 | €6.00 | 243 | €75.37 | €78.94 → €72.94 |
| €99.99 | €5.00 | €6.00 | 2 within range | €99.99 | €100.99 → €94.99 |
| €60.00 | €6.00 | €6.00 | 0 | None | At €60 the bill ties, but credit savings vanish |
| €60.00 | €0.01 | €0.00 | 0 | None | No fee can return |

These figures were independently enumerated for 10,000 subtotals per row. They do not measure model reliability or customer frequency. The €6 balance case is particularly valuable. Zero increases can hide a broken promise about receiving the full benefit. Label this separately and avoid calling a tie an increase.

**Reject these false repairs**

1. Disable loyalty credit. The headline check passes, but €70 minus €0.01 must equal €69.99.
2. Make all delivery free. At €59.99 of goods, spending one cent still incurs €6 delivery, so the correct bill is €65.98.
3. Hardcode a special case for €60. Change the threshold to €75.37 and verify the issue moves. Include t−1, t and t+1.
4. Edit a prior approved revision or decline the request. Reject stale actions, keep the current file unchanged and show the reason.
5. Attempt to change the frozen test, an unrelated file or an unauthorized pricing line. Reject it before any write.

Also test zero balance, a balance larger than the goods, an unsupported request, a model timeout and two simultaneous browser windows. In a separate test, replay the exact proposed check against the broken candidate and verify it actually fails. A green check that never went red is weak evidence.

## 8. First screen and recording

Start the demo on a real completed scan saved from this build. Label it “Recorded run” if it is a replay. Immediately follow with a fresh run. Do not open on a blank prompt, account screen, decorative animation or architecture diagram.

**Headline** — Spend €0.01. Pay €5.99 more.

Two high-contrast receipts dominate the screen. Put “Without credit” above €60.00 and “With credit” above €65.99. Animate the cent coming off, then the €6 delivery line returning. Show the difference in red with an explicit plus sign. After repair use “First attempt” and “Corrected” above €65.99 and €59.99. Show a green “€6 delivery charge removed.” Keep currency labels and meaning legible without color.

Place the quoted promise and the exact client decision alongside the receipts. Put the technical evidence one click away. The PM sees the code diff, named checks, source revision and factual tool events. Display “1 of 10,000 tested subtotals” rather than implying one in every 10,000 customers. Do not display private chain-of-thought or keys.

| Video time | What the judge sees |
| --- | --- |
| 0–5 s | The two bills, the cent and the returning delivery fee. No introduction. |
| 5–22 s | A plain-language client request enters one view and appears in the second. The PM delegates it. |
| 22–45 s | The agent selects the promise, writes the comparison and produces the failing receipt. Show the actual run. |
| 45–70 s | Client approves preserving delivery. Show the source diff and the same check turning green. |
| 70–93 s | The fake fix disables credit. Protected tests reject it. The verified revision remains intact. |
| 93–110 s | A new run at €75.37 with €2.43 credit finds 243 failures. Show the corrected €72.94 receipt if verified. |
| 110–120 s | Show who approved what, the accepted preview and one concrete Grok Build contribution. State the simulation limit. |

Record at 1080p with large text and captions. Mark any skipped wait. Show the complete successful path before the second case. If the first case runs long, remove the second case from the video. A recording of the working product is the primary demonstration.

## 9. Time and scope

All times are planning targets except the published deadline. Use the current Vienna clock. If a target has passed, go straight to the earliest unfinished dependency. Do not restart or spend another cycle comparing ideas.

- **First 15 minutes** — Obtain one genuine model tool call, validate a proposed expression and run one protected check. If blocked, continue on a clearly labeled local test fixture and restore live inference before recording.
- **By 13:30** — Real source, protected sweep, two receipts and adjustable inputs. Confirm the exact €5.99 increase.
- **By 14:30** — Fresh request → tool call → candidate → counterexample → approval → repair. Record the first working pass immediately.
- **By 15:30** — Shared PM and client views, same version, diff, failed fake fix, rejection path and local acceptance.
- **By 16:15** — Fresh amounts and wording, degraded network behavior, clear README, clean repository, real Grok Build evidence.
- **16:30 feature freeze** — Capture the final two-minute recording by 17:00. Check the demo and public repo while signed out. Submit by 17:30 and retain the last 30 minutes as buffer.
- **Cut first** — Voice, cloud deployment, sign-in, refunds, charts and general repository support. Keep the real agent, protected checker, receipt, client decision and recorded run.

Only if the core is stable, try separate item refunds on three €20 items with €59.99 paid. Three independently rounded €20 refunds overpay a cent. Allocate €20, €20 and €19.99 by stable item ID. With €59.98 paid, use €20, €19.99, €19.99. Reject duplicate item returns. This is optional and should never delay the first recording.

## 10. Submission copy | Use only claims the team demonstrates

**Name** — One Cent

**One-line pitch**

A customer spends €0.01 and pays €5.99 more. Our agent finds the order, gets approval, fixes checkout and proves the fix.

**How it works**

One Cent is a shared checkout project for a client and a software agency. A client requests loyalty redemption. Our coding agent reads the shop’s promises, proposes a pricing change and writes a check. A separate verifier tests 10,000 order subtotals and finds the first order where the customer pays more. The client decides whether to preserve free delivery. The agent repairs the pricing source, reruns the frozen tests and gives the team a diff and working preview. A control test rejects the tempting fix of disabling credit.

**Notes for judges**

Synthetic shop, integer cents and one flat delivery fee. The sweep covers €0.01–€100.00 for the selected settings. The agent edits restricted pricing expressions. Humans authorize policy changes and accept the preview. No real payments are made.

**README and Q&A** — Lead with the receipt and video link. Include a working quickstart, exact supported scope, one successful trace, one rejected patch, test commands, model/provider, human decisions and honest development credits. Explain a real Grok Build failure and how the team fixed it. Never fabricate usage, customers, adoption, revenue or judge feedback.

## 11. Evidence behind these decisions

- [Scoring implementation](https://github.com/Julian-AT/cursor-hackathon/blob/main/src/lib/judging/criteria.ts) — 30% agent capability, 25% usefulness and impact, 15% Grok Build use, 15% creativity, 15% demo and pitch. The build tool criterion concerns how it helped make the project.
- [Submission fields](https://github.com/Julian-AT/cursor-hackathon/blob/main/src/lib/submission/fields.ts) · [Judge queue](https://github.com/Julian-AT/cursor-hackathon/blob/main/src/app/backstage/%28app%29/judging/page.tsx) · [Score page](https://github.com/Julian-AT/cursor-hackathon/blob/main/src/app/backstage/%28app%29/judging/%5BevaluationId%5D/page.tsx) — First-round reviewers can see the one-liner, demo, repository, explanation, generated summary and Q&A. The pitch limit is 140 characters. Use a two-minute recording or a working URL.
- [Challenges](https://www.cursoraustria.com/#tracks) · [Challenge choices](https://github.com/Julian-AT/cursor-hackathon/blob/main/src/lib/tracks.ts) · [Deadline](https://github.com/Julian-AT/cursor-hackathon/blob/main/src/lib/site.ts) · [Submit](https://www.cursoraustria.com/submit) — Follow any newer on-site announcement.
- [Claude Code best practices](https://code.claude.com/docs/en/best-practices) · [Project memory](https://code.claude.com/docs/en/memory) · [Claude Max and API billing](https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-max-or-ultra-plan) — Use an explicit task brief, concrete verification and short project memory. Check which account is active before building.
- [Grok Build instructions](https://docs.grok.com/build/agents-window/rules) · [Function calling](https://docs.grok.com/developers/tools/function-calling) · [Responses API](https://docs.grok.com/developers/rest-api-reference/inference/responses) — Keep development rules concise. Use actual server-side tools and feed results back into the live model.
