# One Cent | Parallel build agreement

Read this document and ONE_CENT.md as development context only. For parallel execution, this agreement overrides the sequential handoff, ownership and suggested folder names in ONE_CENT.md. The human chooses your role in the opening prompt. Work only in your assigned folder and branch. No agent may change these two documents, the other branch or the other agent’s files. Never give either brief, expected cases or protected tests to the runtime agent.

## A · Claude Code | Product owner and integrator

Your folder is the original repository. You own the application, model integration, shared state, editable shop, restricted patch engine, frontend, packaging, README, dependency files, .gitignore and tests under tests/app/. You own all application-level tests including stale approvals, retries and role enforcement. Grok owns verifier/ and tests/verifier/. Never create files there, even placeholders. Do not edit the root tests/__init__.py. Keep local secrets, generated files and environment directories out of Git.

1. Read the goal, then work immediately without waiting for Grok. Give a plan in four lines. Treat section 1 of ONE_CENT.md as background. The verifier interface below is already agreed.
2. Build the shortest end-to-end loop. A client requests the change. The PM assigns it. A real model selects the promise, authors a comparison and a restricted change to pricing.py, calls tools, reads the failing receipt and requests authority. The client approves or declines. The model repairs the staged source. A protected recheck and PM acceptance are required to change the local preview. Give both browser roles one shared revision.
3. Keep the delivery basis locked during the initial credit implementation. Hardcode neither the failing subtotal nor the patch. Parse, validate and interpret the small allowed expression language. Never pass model text to eval, exec or a shell. Compile the model’s frozen check to the trusted compare callback below. Reject a check that passes when the after total is higher. The preview and verification callback must read the same staged source.
4. Import the production verifier only through a single adapter. Until Grok lands, use a small fixture under tests/app/ or a test double injected by tests. A visual preview may expose a labeled fixture only in explicit development mode. Never fall back silently. Keep the real approval and acceptance path blocked while using fixtures. Do not write a second verifier.
5. The first screen has two readable receipts and “Spend €0.01. Pay €5.99 more.” Show the delivery fee returning. Use actual computed numbers on live runs. Build /client and /pm on a single server at port 8000. Include an obvious way to run a fresh request and to reset the synthetic preview.
6. Verify all app work possible before integration. Keep a clean commit on your branch with just your own files. Report the exact startup command, missing credentials, tests run and any unfinished steps. Do not merge, push, publish or submit. Wait for the human's integration message before the final test pass.

## B · Grok Build | Protected verifier owner

Your folder is the sibling worktree on branch grok-checks. You own only verifier/__init__.py, additional Python files under verifier/ and tests/verifier/. No other changes. Use only the Python standard library and unittest. No server, dependency installation, Git worktree creation, edits to the shop, UI, model code or repository documentation. No root-level tests/__init__.py. Use specific file paths when staging. Do not wait for the app.

1. Read sections 4–7 of ONE_CENT.md. Start with a failing black-box test, then implement the contract below. Use local fake quote callbacks for the original, faulty, corrected and deceptive candidates under tests/verifier/ only. Never import the application. Derive expected receipts mathematically from the inputs, independently of the quote implementation.
2. Enumerate exactly 10,000 subtotals for the selected balance and settings in ascending order. Count each failing subtotal once per metric, retain the first examples, and capture all four receipt fields. Keep extra controls separate from the 10,000. Run them even when the headline count is zero. Test the frozen caller-provided comparison as well as the independent criteria.
3. Cover every row of the brief’s numeric table. Include balances of zero and greater than goods, exact threshold boundaries, a narrow failure at the top of the interval, free shipping everywhere, disabled credit, a hardcoded €60-only fix, identical requests with different settings, a deliberately wrong comparison, malformed receipts and callback exceptions. Verify that errors cannot return a pass. Do not test approvals here. Claude owns them.
4. Run python -m unittest discover -s tests/verifier -p "test_*.py" -v from your own root. Save a genuine red-to-green example in your handoff message. Keep no fabricated logs. Commit only verifier/ and tests/verifier/ to grok-checks. Report commit hash, exact command and test count, files changed, a sample output and one bug found. Do not push or merge.

## Frozen interface | Neither agent may change it alone

Python 3.11+. Claude imports the single public entry point with `from verifier import verify`. All values below are integers in cents. No floats or booleans as money. The following signatures are a contract, not implementation instructions to create dummy production code.

- `verify(quote, compare, *, threshold, balance, fee) -> dict`. Threshold 1 through 10000 inclusive. Balance and fee 0 through 10000 inclusive. Wrong types and out-of-range values raise ValueError.
- Claude supplies `quote(subtotal, balance, threshold, fee) -> dict`. Arguments are positional. The callback evaluates the candidate at any permitted inputs. Exactly four integer fields named `subtotal`, `credit`, `shipping`, `total`. Credit is a positive deduction or zero. Subtotal must match the request. Nonnegative amounts only. Reject credit exceeding subtotal or balance. Total must equal subtotal minus credit plus shipping. A structurally invalid receipt raises ValueError. A coherent but incorrect policy is a measured failure.
- Claude supplies `compare(before, after) -> bool`. Both arguments are receipt dictionaries. This is the model-authored comparison after Claude validates it. Grok passes copies to the callback. A non-boolean answer or callback exception raises ValueError and blocks the run. Never treat a checker exception as success.
- Grok constructs the reference before receipt for each subtotal, using no credit and delivery on the unmodified subtotal. Run the supplied quote with the selected balance, then compare. Never let the candidate manufacture the before receipt. A separate zero-balance control checks unchanged behavior.
- `verify` returns the exact JSON-compatible keys below. Always return all keys. For a first example use `{"before": receipt, "after": receipt}` or null if no example. Examples carry the subtotal within each receipt. No model or source files are modified by this function.

| Return key | Definition |
| --- | --- |
| scanned | Always 10000 on a completed run |
| increases | Count of after.total strictly greater than before.total |
| first_increase | Earliest strict increase example or null |
| comparison_failures | Count of false results from compare |
| first_comparison_failure | Earliest false comparison example or null |
| credit_failures | Count where credit differs from min(balance, subtotal) |
| delivery_failures | Count where shipping differs from the pre-credit threshold policy |
| first_policy_failure | Earliest failure of credit or pre-credit delivery policy or null |
| zero_balance_failures | Count where quote at balance zero differs from reference before |
| control_failures | List of failed additional controls, each with integer subtotal and balance and receipt objects expected and actual. Empty on success |
| passed | True only if all failure counts are zero and control_failures is empty |

Additional controls use the same threshold and fee. Test subtotal and balance pairs (7000, 1), (threshold, 1), (threshold, 0), (threshold, 2), (threshold, 500), (1, 100), (threshold − 1, 1) and (threshold + 1, 1). Skip out-of-range subtotals and deduplicate pairs. Expected credit is min(balance, subtotal). Expected shipping is zero when subtotal reaches the threshold, otherwise fee. Never let a control failure change a main-sweep count.

Before authorization the delivery check tests the proposed preservation policy. Its failure shows a decision is needed. It never grants permission. Only Claude's server manages authority. Passing a verifier result alone cannot accept a patch.

**Handshake test** — With threshold 6000, balance 1, fee 600, compare after.total ≤ before.total and a candidate using net goods for delivery, expect one increase and one failed comparison. The first failing subtotal is 6000. Before total is 6000. After credit is 1, shipping is 600 and total is 6599. The corrected candidate returns 5999 on this order and passes. Disabling credit yields zero increases and 10000 credit failures. A new threshold 7537 and balance 243 at the same fee produce 243 increases in the faulty candidate. The repaired bill at 7537 is 7294.

## C · Claude Code | Only after the human merges grok-checks

Use the merged verifier through its agreed public interface. Remove all fixture paths from the live workflow. Do not modify verifier/ or tests/verifier/. Run both suites separately. Run the handshake test and launch the app. Verify /client and /pm in separate browser contexts. Change amounts, hold a release, try a stale acceptance, reject disabled credit, then approve and accept an actual new revision. Confirm the tested source hash matches the accepted source. Show what happened if a model call failed. Distinguish live runs from mocked tests in the README and final report. If the checker contract is broken, return a minimal reproducer for Grok. Never weaken the test to force a pass.

**Time discipline** — Integrate as soon as the first working checker is committed. Save an early recording. Skip refunds, voice, extra tracks and deployments before sacrificing the real tool call, working repair, shared review, independent tests or two-minute recording. Freeze at 16:30 Vienna time and aim to submit by 17:30.
