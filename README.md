# One Cent

**Spend €0.01. Pay €5.99 more.**

| | Without credit | First implementation | Approved repair |
| --- | ---: | ---: | ---: |
| Goods | €60.00 | €60.00 | €60.00 |
| Loyalty credit | €0.00 | −€0.01 | −€0.01 |
| Delivery | Free | €6.00 | Free |
| **Amount due** | **€60.00** | **€65.99** | **€59.99** |

One Cent is a shared checkout project for a client and a software agency. The client asks for loyalty
redemption. A coding agent reads the shop's promises, writes a check and a restricted change to
`shop/pricing.py`, and an independent verifier tests 10,000 order subtotals. The client decides whether
free delivery is preserved, the agent repairs the staged source, and the project team accepts a verified
revision.

> **Status: integrated and run live.** The independent verifier from branch `grok-checks` is merged
> (`2e23935`, merge `390abf3`). On 18 December 2026 the full flow ran with the real model (`grok-4.7`
> through the xAI Responses API) and the real verifier in two separate browser contexts. See "Live runs".

## Quickstart

```
python -m pip install -r requirements.txt
copy .env.example .env        # then put XAI_API_KEY in .env (the file is ignored by Git)
python -m app.probe           # live check: key, model ID and one real tool round trip
python -m uvicorn app.server:app --port 8000
```

Open http://localhost:8000/client and http://localhost:8000/pm in two windows. Both roles are demo
identities on one server-side revision. "Reset preview" restores the shop baseline.

Model settings: `XAI_MODEL` (default candidate `grok-4.7`), `XAI_BASE_URL`, `XAI_API` (`responses` or
legacy `chat`), `XAI_TIMEOUT`, `XAI_REASONING_EFFORT`. The key never leaves the server and is removed
from error messages.

## Live runs (real model, real verifier)

Both were driven through the UI on port 8000. The model chose the promise and wrote the check itself; its
wording differs between runs.

| | Case 1 | Case 2 (fresh wording and amounts) |
| --- | --- | --- |
| Settings | €60.00 threshold, €0.01 credit, €6.00 fee | €75.37 threshold, €2.43 credit, €6.00 fee |
| Agent's check | `before.total - after.total >= 0` | `after.total <= before.total` |
| Higher bills, of 10,000 order values | 1 | 243 |
| Smallest failing order | €60.00 → €65.99 | €75.37 → €78.94 |
| After the client's approval and repair | €59.99, all checks pass | €72.94, all checks pass |
| Time to the client question / repair | 67 s / 6 s | 55 s / 6 s |

One successful trace (case 1): `read_project` → `propose_check` → `write_candidate`
(`credit = min(balance, subtotal)`) → `run_checks` (1 higher bill) → `request_decision` → client "Keep
free delivery" → `write_candidate` (`delivery_basis = subtotal`) → `run_checks` (pass) →
`submit_for_review` → PM accepts revision 2, tested hash = accepted hash.

One rejected patch: the fake fix "Disable loyalty credit" (`credit = 0`) shows 0 higher bills but 10,000
of 10,000 order values fail "Credit applied at face value". The verifier rejects it and the agent's
verified candidate stays untouched.

Other live observations: an unsupported request (confirmation language) stopped after one tool call with
no pricing edit. Early live attempts exposed two real problems that are now handled: the model asked its
question in prose instead of through a tool (the server now tells it to continue with a tool), and the
venue network dropped connections (the adapter retries a dropped connection; a timeout is shown as a
failed run with a retry button).

## What is real and what is not

- **Live**: a run is live when the first screen says "Live run" and the PM header shows
  `Model: live · …` and `Verifier: independent · production`.
- **Recorded run**: the opening screen replays the receipts of the first accepted live run from this
  build (`recordings/recorded_run.json`) and labels it "Recorded run".
- **Mocked**: `tests/app/` uses a scripted model double. It is never used by the server. The verifier in
  those tests is the real one.
- **No fallback**: without a key or verifier the app says why it cannot run. It never replays a scripted
  run as if it were AI. Approval and acceptance only work with the production verifier.

## Supported scope

- Synthetic shop, integer cents, one flat delivery fee, subtotals €0.01 to €100.00 per run.
- The agent may replace the right-hand side of two lines in `shop/pricing.py`: `credit` and
  `delivery_basis`. The second is locked until the client approves a delivery policy change.
- Expressions: known variable names, integer literals, `+`, `-`, `min`, `max`. Checks: one comparison
  over `before.*` and `after.*`. Model text is parsed, validated and interpreted (`app/exprlang.py`).
  It is never passed to `eval`, `exec` or a shell.
- A fresh example starts from the original shop, because an accepted fix leaves nothing to find.
- The staged file is re-read from disk. The diff, the verifier callback and the preview come from that
  same text and hash.
- Limits: ten tool calls per phase, one retry per phase, a visible model timeout (120 s by default).

## Human decisions

- Only the client view can answer "Should customers keep free delivery when loyalty credit takes their
  goods below the threshold?" The approval is bound to the request, amounts, revision, evidence and
  frozen check. Changing any input voids it.
- Only the project-team view can accept, and only the verified hash. The server rechecks the staged file
  first. A second click changes nothing.

## Tests

```
python -m unittest discover -s tests/app -p "test_*.py"
python -m unittest discover -s tests/verifier -p "test_*.py"
```

- `tests/app`: 50 tests. Scripted model double, real verifier. Language and patch boundaries, parity
  between the interpreter and the real Python file, the handshake numbers, the five integration cases
  (one cent, €75.37 / €2.43, disabled credit, zero balance, preserved revision), stale approval and
  acceptance, repeat clicks, role enforcement across two clients, hold, unsupported requests, model
  timeout, tool cap, key redaction.
- `tests/verifier`: 39 tests, written and owned by the verifier engineer (Grok Build).

## Layout

| Path | Role |
| --- | --- |
| `shop/` | Client project: `pricing.py`, `PROMISES.md` |
| `app/exprlang.py`, `app/patch.py` | Safe language and restricted patch engine |
| `app/project.py` | Shared state, six tools, bounded model loop, authority |
| `app/verifier_adapter.py` | The only import of the protected verifier |
| `app/llm.py` | Replaceable model adapter (xAI by default) |
| `app/server.py`, `app/static/` | One server, `/client` and `/pm` |

## Development credits

- **Claude Code**: application, restricted patch engine, agent tools and loop, UI, app tests, integration.
- **Grok Build**: the independent verifier `verifier/__init__.py` and `tests/verifier/` on branch
  `grok-checks` (commit `2e23935`), built in parallel from the frozen interface in `PARALLEL.md` without
  access to the app code. It was merged unmodified. The app's first contact with it passed the handshake
  numbers without changes on either side.
- Runtime model: xAI `grok-4.7`. Simulation limits: synthetic shop, no real orders, payments or customers.

## Shared workspace (`/workspace`)

One project, one server-side state, any number of browser sessions.

- **Tasks**: stable id, project id, title, description, human owner, who does it (a person, or the checkout
  coding agent), status (Up next, In progress, Needs input, Done), target files, run id and timestamps.
  Team members create and reassign tasks in the page. A request sent from `/client` appears as a task.
- **Real status**: a coding task follows its actual run in `app/project.py`. It cannot be moved by hand.
  Human-only tasks are moved by people and execute nothing.
- **Presence**: each open tab sends a heartbeat (the 1 s state poll on `/workspace`, a 3 s beat on `/client`
  and `/pm`). A session that stays silent for 8 s is dropped. Nobody is shown online without one.
- **Identities**: Maya (project manager), Jonas and Lena (developers), Clara (client). Demo labels, no sign-in.
  Pick one with the "You are" menu or `/workspace?as=jonas`.
- **Questions**: when a coding task has notes the agent cannot resolve, it can call `ask_team`. The run pauses,
  the question shows under "Needs input" with the agent's own answer options and a text field, and the
  teammate's answer is the next message the agent receives. Client policy decisions and PM acceptance stay in
  `/client` and `/pm` with their existing rules.
- **Overlap**: one coding task at a time may write `shop/pricing.py`. Starting a second one returns a conflict
  with the existing task, owner, agent, file and revision, and offers view, queue or cancel. The check and the
  claim are one step under the project lock. A queued task starts when the file is released (accepted, failed,
  stopped, held or cancelled) and records the accepted revision it starts from. This is file-level
  coordination only; it does not detect semantic conflicts.
- **Traceability**: per run, time the agent worked, time waiting on client, team and acceptance, model and tool
  call counts, token usage as reported by the provider, files changed, the agent's stated reason and the
  verification result. **API cost** is the provider's own figure: `usage.cost_in_usd_ticks` from each distinct
  response of the run, summed as integer ticks (10,000,000,000 per US dollar) and converted once. If some
  responses carry no cost it is labelled partial; if none do, unavailable. `XAI_PRICE_INPUT_PER_MTOK` and
  `XAI_PRICE_OUTPUT_PER_MTOK` add an optional figure that is always labelled an estimate, never billed cost.
- **Active work is protected**: a new request from `/client` never replaces a run that is assigned, working,
  waiting for an answer, waiting for the client or verified. It is saved as its own pending task. Reset is
  refused while a coding task is active.
- **Clarification**: the agent is offered `ask_team` once, before it writes code, on every run. It decides
  whether to use it.

Not supported: more than one project, more than one writable file, coding work outside the checkout pricing
workflow, persistence across a server restart, real accounts. Two separate laptops have not been tested; the
state is shared by any browser that can reach the server (start it with `--host 0.0.0.0` for that).

### Trying it on two laptops (private, trusted network only)

There is no sign-in and the server spends real model credit, so keep it off the public internet: no port
forwarding, no tunnels, no public Wi-Fi.

1. Put both laptops on the same private network (a phone hotspot you control works).
2. On the host: `ipconfig`, note the IPv4 address of that network (for example 192.168.43.17).
3. On the host: `python -m uvicorn app.server:app --host <that address> --port 8000`. Binding to the one
   address keeps it off other networks. If Windows Firewall asks, allow Private networks only.
4. Host browser: `http://<that address>:8000/workspace?as=maya`.
5. Second laptop: `http://<that address>:8000/workspace?as=jonas`. Each page should show "2 online".
6. Create a task on one laptop and watch it appear on the other within a second. Close the tab on one and
   watch that person drop to "Not connected" within about 8 seconds.
7. Stop the server with Ctrl+C when done.
