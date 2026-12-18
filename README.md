# One Cent

**Spend €0.01. Pay €5.99 more.**

| | Without credit | First implementation | Approved repair |
| --- | ---: | ---: | ---: |
| Goods | €60.00 | €60.00 | €60.00 |
| Loyalty credit | €0.00 | −€0.01 | −€0.01 |
| Delivery | Free | €6.00 | Free |
| **Amount due** | **€60.00** | **€65.99** | **€59.99** |

**Demo:** `<video link, to be added>`

![Workspace during the live run of 18 December 2026: a checkout task and a wording task, each holding its own file](docs/evidence/live-2026-12-18/workspace-both-lanes-1440.png)

One Cent is a shared workspace for a client and a software agency working on the client's checkout. The
client asks for a change in plain language. A coding agent reads the shop's promises, writes a check and a
restricted change to `shop/pricing.py`, and an independent verifier tests 10,000 order subtotals. The client
decides the business question the evidence raises, the agent repairs the staged source, and the project team
accepts a verified revision. A second agent rewords the shop's delivery texts in `shop/delivery.json` under
its own check and its own acceptance step. Everyone sees the same tasks, owners, evidence, time and cost.

> **Status.** Branch `workspace-upgrade` holds the integrated build: the checkout agent, the content agent,
> the redesigned workspace and Grok Build's verifier and adversarial suites. Test counts are under "Tests".
> The checkout flow has been run live with `grok-4.7` through the xAI Responses API and the real verifier.
> Both agents have also been run live side by side, once, on 18 December 2026: a content task and a
> checkout task were started in the same second and each held its own file at the same time. The wording
> agent finished after about 6 seconds while the checkout agent was still working. A third task was refused
> on the file already in work, and both accepted changes are visible in the same checkout preview. The
> figures are in [TEAM_UPDATE.md](TEAM_UPDATE.md), section 6, and screenshots are in
> [`docs/evidence/live-2026-12-18/`](docs/evidence/live-2026-12-18/). No trace file of that run is committed.

## The problem

A small agency maintains a client's checkout. The store owner asks for something reasonable ("let customers
spend their last cent of loyalty credit"). The change quietly breaks another promise: the credit takes the
order below the free-delivery threshold, so a customer who spends €0.01 pays €5.99 more. A
[merchant reported this class of problem](https://community.shopify.com/t/how-can-i-avoid-this-embarassing-and-bizarre-situation-at-the-checkout/339407)
publicly. That is one report, not a measurement of frequency or lost revenue.

The work around such a change is spread over people: the client owns the policy, the project manager owns
the release, developers and a coding agent own the code. One Cent keeps that work in one place, so that it
is visible who is doing what, two pieces of work do not overwrite each other, and every accepted revision
can be traced to the request, the evidence, the approval and the cost.

## The challenge

One Cent was built at a hackathon in Vienna on 18 December 2026 for the **Imploa · Beyond the Terminal**
challenge: planning, coding and review of a client project shared between people who do not all work in a
terminal. The event also asks for a real tool-calling agent at runtime (here xAI `grok-4.7`) and scores the
use of Grok Build as a development tool separately; see "Development credits".

## What is implemented

- Three browser views on one server-side state: `/client`, `/pm` and `/workspace`.
- A real tool-calling agent with seven server-side tools and a bounded loop.
- A restricted patch engine: the agent edits two expressions in a real `shop/pricing.py`. Model text is
  parsed and interpreted, never passed to `eval`, `exec` or a shell.
- An independent verifier that enumerates 10,000 subtotals, applies protected business checks and owns
  pass/fail. Before a source counts as verified, and again at acceptance, the application runs the same
  unmodified verifier on a fixed list of ten threshold, balance and fee settings, skipping the task's own
  (nine for the default task).
- A second agent for delivery wording, with four tools, a deterministic content check and project-manager
  acceptance bound to the run and the candidate hash. The checkout shows accepted wording only.
- Client approval bound to the request, amounts, revision, evidence and frozen check. Project-team acceptance
  bound to the verified source hash.
- Shared workspace: tasks, owners, live presence, assignment to a person or to the agent.
- File-level conflict prevention with a queue per file. Tasks on different files run side by side.
- A task execution receipt for every agent task: agent, model, files, revisions, candidate hash, check
  result, human gates, calls, tokens, time and cost. A value the server does not have prints as "unavailable".
- Agent questions to the team, answered in the page.
- Per-run agent time, human waiting time, call counts, token usage and provider-reported API cost.
- Unsupported requests stop without a pricing edit. A request that is already satisfied closes without a new
  revision. A new client request never replaces active work.

## How the workspace operates

- **Roles** are demo identities, no sign-in: Clara (client), Maya (project manager), Jonas and Lena
  (developers), the checkout coding agent and the delivery content agent. Pick one with the "You are" menu
  or `/workspace?as=jonas`.
- **Tasks** have a stable id, title, description, human owner, who does the work (a person or the agent),
  status (Up next, In progress, Needs input, Done), target files, run id and timestamps. A request sent from
  `/client` appears as a task.
- **Real status.** A coding task follows its actual run in `app/project.py`, a content task its run in
  `app/content_agent.py`. Neither can be moved by hand. Human-only tasks are moved by people and execute
  nothing.
- **Presence.** Each open tab sends a heartbeat. A session silent for 8 seconds is dropped. Nobody is shown
  online without one.
- **Client decisions and acceptance.** Only the client view can answer the policy question. Only the
  project-team view can accept a pricing change, and only the verified hash. Changing any input voids an
  approval. A second click changes nothing. Delivery wording is accepted by the project manager in the
  workspace, next to its diff.

## How the agent decides

The agent receives the client's request, the task description, the shop's promises and the current source.
It does not receive the build brief, expected answers or the verifier's tests.

| Tool | What it does | Boundary enforced by the server |
| --- | --- | --- |
| `read_project` | Request, settings, revision, promises, editable source | Allowlisted files only |
| `propose_check` | Quotes one promise exactly and writes a comparison over `before.*` / `after.*` | Quote must match; an always-true or over-strict comparison is rejected; frozen before the first test |
| `write_candidate` | Replaces allowed expressions in a staged `pricing.py` | Two lines only; the delivery line is locked until the client approves |
| `run_checks` | Runs the verifier on the staged source | Returns counts and the earliest failing receipts |
| `request_decision` | Asks the client one policy question, backed by evidence | Pauses the run; only the client view can answer |
| `ask_team` | Asks a teammate about notes it cannot resolve | Offered once, before code is written; the agent decides whether to use it |
| `submit_for_review` | Hands a verified candidate to the project team | Requires a successful verification id |

Tools are offered only in the states where they apply. Limits: ten tool calls per phase, one retry per
phase, a visible model timeout (120 s by default). The agent can state that no edit is needed; that
statement is recorded separately from the verifier's result and the run closes on the existing revision.
Figures shown to the client come only from verified evidence, never from model prose.

## The content agent

A content task changes the wording of the five existing delivery texts in `shop/delivery.json` and nothing
else. The agent works on a disposable copy with four tools: `read_content`, `write_content`,
`validate_content` and `submit_for_review`. Limits: ten tool calls, two writes. A request outside delivery
wording ends with a stated reason and no edit.

The content check (`app/content_validate.py`, standard library only) is deterministic: same keys and
structure, plain text of at most 200 characters, no digits or currency symbols, only the placeholders
`{threshold}` and `{fee}`, no dropped placeholder, no markup. It checks structure and rules. It does not
judge meaning, so whether the new wording still makes the same promise is the reviewer's call.

Only a text that passed the check can be sent for review. The project manager sees the diff, the changed
entries and the check result, and accepts one specific run and candidate hash. At acceptance the server
re-reads the staged file, compares the hash and runs the check again. The checkout fills the placeholders
from the settings the checkout prices with, so the model never supplies an amount, and it shows accepted
wording only. The content agent has no question to the team and no client decision step.

The content agent has its own run, model client, working folder and revision counter. Pricing revisions and
delivery wording revisions are counted separately.

## Conflict prevention and queue handling

One task at a time may write a protected file: `shop/pricing.py` for coding tasks, `shop/delivery.json` for
content tasks. Starting a second writer on the same file returns a conflict that names the existing task,
owner, agent, file and revision, and offers view, queue or cancel. The check and the claim are one step
under the project lock. A queued task starts when its file is released (accepted, failed, stopped, held or
cancelled) and records the accepted revision it starts from. A coding task and a content task do not
conflict and can be in work at the same time; a queue for one file does not hold back the other. Reset is
refused while any agent task is active. This is file-level coordination; it does not detect semantic
conflicts.

## Independent verification

`verifier/` is written and tested separately from the application and imported in exactly one place
(`app/verifier_adapter.py`). For one threshold, balance and fee it enumerates subtotals €0.01 to €100.00,
builds the "before" receipt itself, and reports strict increases, failures of the agent's frozen comparison,
credit and delivery policy failures, zero-balance failures and additional controls. `passed` is true only if
every count is zero. Example: the fake fix "disable loyalty credit" shows 0 higher bills but fails "credit
applied at face value" on 10,000 of 10,000 order values, and is rejected.

One verifier run covers one threshold, balance and fee. A source can pass there and still be wrong
elsewhere, for example when the task's own numbers are written into a formula, or when a zero fee hides the
delivery question. The application therefore runs the unmodified verifier on a fixed list of ten settings,
skipping the task's own, which leaves nine for the default task
(`OTHER_SETTINGS` in `app/project.py`) before a source is marked verified, before acceptance and for manual
fixes. A failure at any of them blocks the source. This is a claim about those tested settings, not about
every possible one.

## Time and cost tracking

Each run records the time the agent worked, the time spent waiting on the client, on the team and on
acceptance, model and tool call counts, token usage as reported by the provider, files changed, the agent's
stated reason and the verification result. **API cost** is the provider's own figure:
`usage.cost_in_usd_ticks` from each distinct response, summed as integer ticks (10,000,000,000 per US
dollar) and converted once. If some responses carry no cost it is labelled partial; if none do, unavailable.
`XAI_PRICE_INPUT_PER_MTOK` and `XAI_PRICE_OUTPUT_PER_MTOK` add an optional figure that is always labelled an
estimate.

## Architecture

```mermaid
flowchart LR
  subgraph Browsers
    C["/client<br/>request, decision"]
    P["/pm<br/>assign, diff, accept"]
    W["/workspace<br/>tasks, presence, questions"]
  end
  C & P & W -->|"JSON polling, 1 s"| S["app/server.py<br/>FastAPI, port 8000"]
  S --> WS["app/workspace.py<br/>tasks, presence, file claims, queue, metrics"]
  S --> PR["app/project.py<br/>run state, tools, agent loop, authority"]
  WS <--> PR
  WS <--> CA["app/content_agent.py<br/>content run, tools, agent loop"]
  CA --> L
  CA --> CV["app/content_validate.py<br/>deterministic content check"]
  CA --> DJ["shop/delivery.json<br/>staged, then accepted wording"]
  PR --> L["app/llm.py<br/>model adapter"]
  L -->|HTTPS| X["xAI Responses API<br/>grok-4.7"]
  PR --> PE["app/patch.py + app/exprlang.py<br/>restricted patch and safe expressions"]
  PE --> SH["shop/pricing.py<br/>staged, then accepted revision"]
  PR --> VA["app/verifier_adapter.py"]
  VA --> V["verifier/<br/>independent, 10,000 subtotals"]
  V -. "quote callback" .-> PE
```

| Path | Role |
| --- | --- |
| `shop/` | Client project: `pricing.py`, `PROMISES.md`, `delivery.json` |
| `app/exprlang.py`, `app/patch.py` | Safe language and restricted patch engine |
| `app/project.py` | Run state, seven tools, bounded model loop, authority |
| `app/content_agent.py`, `app/content_validate.py` | Content agent: its run, four tools and bounded loop; the deterministic content check |
| `app/workspace.py` | Tasks, presence, file-level coordination for both files, run metrics, team questions |
| `app/verifier_adapter.py` | The only import of the protected verifier |
| `app/llm.py`, `app/probe.py` | Replaceable model adapter (xAI by default) and a live connection check |
| `app/server.py`, `app/static/` | One server; `/client`, `/pm`, `/workspace`; `receipt.js` builds the task execution receipt |
| `verifier/`, `tests/verifier/` | Independent verifier and its tests (Grok Build) |
| `tests/adversarial/`, `docs/engineering/` | Grok Build's independent adversarial suites and their notes |
| `tests/app/` | Application tests with a scripted model double and the real verifier |
| `tests/content/` | Content agent and content check tests |
| `tests/ui/` | Workspace page checks on labelled fixture data, and a fixture preview server (port 8001) |

State is held in memory on one server. There is no database.

## Install and start (Windows)

Python 3.11 or newer. In PowerShell, from the repository root:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env      # optional: put your key in .env (ignored by Git) for live runs
python -m app.probe              # optional, needs the key: model ID and one real tool round trip
python -m uvicorn app.server:app --port 8000
```

Open http://localhost:8000/client, http://localhost:8000/pm and http://localhost:8000/workspace.

If PowerShell refuses to run `Activate.ps1`, skip it and call the environment's Python directly, for example
`.\.venv\Scripts\python.exe -m uvicorn app.server:app --port 8000`.

### Without a key

The server starts and all three pages open. Tasks can be created and requests sent, but starting an agent
task is refused with "No model credentials are configured" and no run is started. All five test suites run
without a key.

To see populated screens without any model, start the fixture preview. It serves the real workspace page
with invented, labelled states and refuses every action:

```powershell
python -m uvicorn tests.ui.preview_server:app --port 8001
```

Open http://localhost:8001/workspace and switch scenes from the banner.

### Environment variables

| Variable | Value |
| --- | --- |
| `XAI_API_KEY` | `<your xAI API key>`. Required for live runs. Stays on the server and is removed from error messages. |
| `XAI_MODEL` | `grok-4.7` (default) |
| `XAI_BASE_URL`, `XAI_API`, `XAI_TIMEOUT`, `XAI_REASONING_EFFORT` | Optional overrides, see `.env.example` |
| `XAI_PRICE_INPUT_PER_MTOK`, `XAI_PRICE_OUTPUT_PER_MTOK` | Optional. Adds a labelled estimate next to the provider-reported cost. |
| `ONE_CENT_CONTENT` | Optional. `0` starts the server without the content agent. |

Without a key the app says why it cannot run. It never replays a scripted run as if it were live.

## Tests

No key or network is needed.

```powershell
python -m unittest discover -s tests/app -p "test_*.py"          # 137 tests
python -m unittest discover -s tests/verifier -p "test_*.py"     # 39 tests
python -m unittest discover -s tests/content -p "test_*.py"      # 56 tests
python -m unittest discover -s tests/adversarial -p "test_*.py"  # 50 tests
python -m unittest discover -s tests/ui -p "test_*.py"           # 11 tests
```

293 tests in total. Run each suite on its own, from the repository root.

- `tests/app`: a scripted model double and the real verifier. Language and patch boundaries, parity between
  the interpreter and the real Python file, the integration cases, stale approval and acceptance, repeat
  clicks, role enforcement, unsupported requests, model timeout, tool cap, key redaction, workspace tasks,
  presence, conflicts, queueing, questions, cost and time metrics, protection of active work, the check
  at other settings, and both agents in one workspace. `test_two_lanes.py` runs the two agent loops in real
  background threads with both model calls open at once; the models there are scripted doubles.
- `tests/verifier`: written and owned by the verifier engineer (Grok Build).
- `tests/content`: the content agent with a scripted model double, and the content check.
- `tests/adversarial`: two independent suites by Grok Build (30 and 20 tests) that attack the checkout and
  workspace claims. Their findings led to the protection of active runs and the check at other settings;
  six of the tests were updated after those fixes.
- `tests/ui`: static checks of the workspace page and the receipt script. The states under
  `tests/ui/fixtures/` are invented and labelled as fixtures. One test needs `node` and is skipped without it.

## Reproducing the demonstration

Live runs need `XAI_API_KEY` and spend model credit.

1. Start the server and open `/workspace?as=maya` and `/client` in two windows.
2. In `/client`, send the default request (€60.00 threshold, €0.01 credit, €6.00 fee). It appears as a task.
3. As Maya, assign the task to the coding agent. Watch the tool events: promise quoted, check frozen,
   candidate written, 1 of 10,000 subtotals fails (€60.00 → €65.99).
4. In `/client`, answer "Keep free delivery". The agent repairs the delivery line and the checks pass.
5. In `/pm`, review the diff and accept. The preview shows €59.99 and the task shows time and API cost.
6. Start a second coding task while the first is active to see the conflict card and the queue.
7. Create a task for the content agent ("Make the free delivery banner sound friendlier") and start it, also
   while a coding task is active. "Files in work" shows both files. As Maya, open the task, read the diff and
   accept. The banner in the `/client` checkout changes only then.
8. Send a request with new amounts (€75.37 threshold, €2.43 credit) to see 243 failing subtotals, or an
   unsupported request (confirmation language) to see the run stop without an edit.

"Reset preview" restores the shop baseline. The opening screen of `/client` replays the receipts of a saved
live run (`recordings/recorded_run.json`) and labels it "Recorded run".

### Two laptops (private, trusted network only)

Not yet tested on two physical machines. There is no sign-in and the server spends real model credit, so
keep it off the public internet: no port forwarding, no tunnels, no public Wi-Fi.

1. Put both laptops on the same private network (a phone hotspot you control works).
2. On the host: `ipconfig`, note the IPv4 address of that network.
3. On the host: `python -m uvicorn app.server:app --host <that address> --port 8000`. If Windows Firewall
   asks, allow Private networks only.
4. Host browser: `http://<that address>:8000/workspace?as=maya`. Second laptop: `...?as=jonas`. Each page
   should show "2 online".

## What is real and what is not

- **Live**: the first screen says "Live run" and the PM header shows `Model: live` and
  `Verifier: independent · production`.
- **Recorded run**: a replay of saved receipts from this build, labelled as such.
- **Mocked**: only the test suites use scripted model doubles. The server never does.
- **Fixture**: `tests/ui/preview_server.py` serves the workspace page with invented states on port 8001 for
  layout work. Every page carries a fixture banner and every action is refused.

## Known limitations

- Synthetic shop, integer cents, one flat delivery fee. No real orders, payments or customers.
- One project, two writable files: checkout pricing and delivery wording. Nothing else can be changed.
- The coding agent edits two expressions built from known variables, integers, `+`, `-`, `min` and `max`.
- The content agent rewords existing texts. It cannot add or remove a text, and its check does not judge
  meaning.
- A source is verified at the task's settings and on a fixed list of ten settings (skipping the task's own;
  nine for the default task), not at every possible one.
- Grok Build's follow-up work (commits `69e33c2` and `aadd63b`, on a local branch `grok-verifier-hardening`,
  not in this repository) moves the check at other settings into the verifier itself. It is not merged in
  this build because it changes the verifier's return contract.
- Two agents at once is tested with scripted models in threads and was run live once (one content task
  beside one checkout task, each holding its own file). The evidence for that run is the recorded figures
  and screenshots; no trace file is committed. One run is not a reliability figure.
- The amounts in the delivery wording are filled in from the settings of the latest client request, the
  same ones the checkout preview prices with. They are not a separately accepted record.
- State is in memory and is lost on restart. Roles are labels without authentication.
- Conflict prevention is per file, not semantic.
- Two physical laptops have not been tested.
- Model wording and timing vary between live runs.

## Development credits

- **Claude Code**: application, restricted patch engine, agent tools and loop, content agent and content
  check, workspace, UI, application, content and UI tests, integration.
- **Grok Build**: the independent verifier `verifier/__init__.py` and `tests/verifier/` (39 tests), built in
  parallel on branch `grok-checks` from the frozen interface in `PARALLEL.md`, without access to the
  application code (commit `2e23935`). It was integrated unmodified in `390abf3`, and the application's first
  contact with it passed the agreed handshake numbers without changes on either side. Grok Build also wrote
  two independent adversarial suites under `tests/adversarial/` (50 tests, notes in `docs/engineering/`).
- **Runtime model**: xAI `grok-4.7`.
- **Git authorship**: every commit has the same Git author, because all tools ran on one machine under one
  Git identity. The commits made in Grok Build sessions are `2e23935` (verifier), `70d7004` (adversarial
  checkout suite) and `44da854` (workspace validation suite). Git history alone cannot show which tool wrote
  a commit.
