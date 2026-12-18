# One Cent

**One shared page where a client, a project manager, developers and their coding agents run one client
project together.**

**Demo video:** `<to be added>`

## The problem (in the words of the Imploa brief)

Coding agents such as Claude Code, OpenCode and Grok Build live in a terminal made for one person. The rest of
the team cannot see who works on what, with which agent, and where an agent is stuck. The brief asks for one
user-friendly place where a team of two or more people and their AI agents run a client project together.

## Our answer

One Cent is the shared project page, **`/project`**. The client request, the tasks and the agents' progress
are on one page, and every teammate sees the same state live on their own laptop.

- **Jonas** works with **Claude Code** and **Lena** with **Grok Build**. Each runs their real CLI agent on
  their own laptop and connects it with a small bridge: `python -m bridge ...`. The bridge picks up tasks
  started from the page, runs the agent headless in a git worktree, streams what it is doing, and turns the
  agent's questions into cards that anyone on the team can answer with one click.
- **Sara** works with the in-app **checkout agent**. It changes the shop's pricing in a restricted way and
  proves every change with an independent verifier that tests 10,000 order values.
- **Maya** (project manager) creates and assigns tasks. **Clara** (the client) sends the request and answers
  the business decisions addressed to her.

Nobody has to open a terminal to steer an agent. The only terminal command is starting the bridge once per
laptop.

## The five must-haves

| Must-have from the brief | What One Cent does | Where |
| --- | --- | --- |
| 1. See who works on what | Every task card shows the person, the agent and the status: Up next, In progress, Needs input, Done. When a task needs input, the card says from whom ("Needs input from Sara"). | Task board on `/project` |
| 2. See every agent | One agents panel: each agent, its owner, where it runs (laptop name or server), online or offline, live or fake, its current task and what it is doing right now ("Editing shop/receipt.py"). | Agents panel on `/project` |
| 3. Steer without commands | Anyone creates a task, assigns it to a person and their agent, and starts it from the page. Agent questions appear as cards with quick-reply buttons and a text field. | Task form, question cards |
| 4. One project, one place | Client request, tasks, agent activity, questions, diffs and results on one page, fed by one ordered event log. | `/project` |
| 5. Real teamwork | Two or more people on their own laptops see the same state live over server-sent events, including who is online. Bridges connect agents from each developer's own laptop. | `/project` on every laptop, bridges |

## The client project: €0.01 credit, €5.99 more

The demo project is a synthetic shop for the client Clara Brandt. Her request: let customers spend their
remaining loyalty balance at checkout, even a single cent, and keep the existing delivery rules unless she
approves a change.

The trap in that request:

| | Without credit | First implementation | Approved repair |
| --- | ---: | ---: | ---: |
| Goods | €60.00 | €60.00 | €60.00 |
| Loyalty credit | €0.00 | −€0.01 | −€0.01 |
| Delivery | Free | €6.00 | Free |
| **Amount due** | **€60.00** | **€65.99** | **€59.99** |

Spending one cent of credit takes the order below the free-delivery threshold, and the customer pays €5.99
more. A [merchant reported this class of problem](https://community.shopify.com/t/how-can-i-avoid-this-embarassing-and-bizarre-situation-at-the-checkout/339407)
publicly; that is one report, not a measurement of frequency. Sara's checkout agent finds the failing order
value with the verifier and asks the client the policy question instead of guessing. Clara answers on the
page, the agent repairs the change and the checks pass.

The pricing story is the client's project, not the product. The product is the shared page around it.

## Quickstart

Python 3.11 or newer. From the repository root (PowerShell shown; any shell works):

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env      # optional: XAI_API_KEY for the in-app server agents
```

### 1. Start the hub (one laptop)

```powershell
python -m uvicorn app.server:app --host <lan ip> --port 8000
```

At start the server prints `Bridge token: <token>` (or uses `ONE_CENT_BRIDGE_TOKEN` if set). Open
`http://<lan ip>:8000/project` and load the demo project with "Seed demo project" (`POST /api/hub/seed`).

### 2. Connect an agent (each developer's laptop)

Each developer needs their own clone of the client repository and their coding agent CLI installed and
signed in.

```powershell
# Jonas, Claude Code
python -m bridge --server http://<host>:8000 --token <token> --as jonas --agent claude-code --repo <path to client repo clone>

# Lena, Grok Build
python -m bridge --server http://<host>:8000 --token <token> --as lena --agent grok-build --repo <path to client repo clone>
```

The agent id defaults to `<kind>-<person>` (for example `claude-jonas`) and takes over the seeded agent of
that name. Within a few seconds the agent shows as online in the agents panel on every open page.

**Offline demo:** `--agent fake` runs a scripted driver with no model. The agents panel marks it as not live
("fake"). It is for rehearsals and for a fallback only, never presented as a real agent.

### 3. Open the page on every laptop

`http://<host>:8000/project`, then pick who you are (Maya, Jonas, Lena, Sara or Clara). Each browser sends
the header `X-Demo-User`; these are demo identities, not accounts.

## Two laptops on a private hotspot

There is no sign-in, and the hub can start agents with edit permission on a developer's laptop. Keep it off
the public internet: no port forwarding, no tunnels, no public Wi-Fi.

1. Put all laptops on one private network, for example a phone hotspot you control.
2. On the host laptop: `ipconfig`, note the IPv4 address on that network.
3. Start the hub with `--host <that address>`. If Windows Firewall asks, allow Private networks only.
4. On every laptop open `http://<that address>:8000/project`. The page shows who is online.
5. On each developer laptop start the bridge with the token the hub printed.

Two-laptop operation: **to be verified** on physical machines before submission.

## Architecture

```mermaid
flowchart LR
  subgraph Laptops["Each teammate's laptop"]
    B1["Browser /project<br/>Maya, Clara, Sara"]
    B2["Browser /project<br/>Jonas"]
    BR1["bridge (Jonas)<br/>python -m bridge"]
    BR2["bridge (Lena)"]
    CC["claude CLI, headless<br/>in a git worktree"]
    GB["grok CLI, headless<br/>in a git worktree"]
  end
  B1 & B2 <-->|"SSE stream + HTTP actions"| H["FastAPI hub<br/>app/hub.py, app/hub_routes.py<br/>tasks, agents, questions, event log, presence"]
  BR1 & BR2 <-->|"HTTP: register, heartbeat,<br/>long-poll work, events"| H
  BR1 --> CC
  BR2 --> GB
  H <--> WS["app/workspace.py<br/>server tasks, file claims"]
  WS <--> PR["app/project.py<br/>checkout agent"]
  WS <--> CA["app/content_agent.py<br/>content agent"]
  PR --> VA["app/verifier_adapter.py"] --> V["verifier/<br/>independent, 10,000 subtotals"]
  PR & CA --> L["app/llm.py"] -->|HTTPS| X["xAI Responses API"]
```

- **Hub** (`app/hub.py`, `app/hub_routes.py`): people, agents, tasks, questions and one ordered event log.
  Browsers get the full state on connect and every event after it over server-sent events. Server-agent tasks
  stay in `app/workspace.py` and are shown in the same task shape.
- **Bridge** (`bridge/`): registers the agent, sends a heartbeat, long-polls for work, answers and cancels,
  and posts the agent's events back. For each task it creates a git worktree of `--repo` at
  `.bridge-work/<task_id>` on branch `agent/<task_id>`. The developer's checkout itself is never modified.
  On completion the runner commits in the worktree and sends the diff (at most 60 KB) and the changed files.
- **Drivers** (`bridge/drivers/`): `claude_code.py`, `grok_build.py` and `fake.py`, behind one interface in
  `bridge/drivers/base.py`. They normalize each CLI's streamed output into the same events.

The full interface is in [`docs/HUB_CONTRACT.md`](docs/HUB_CONTRACT.md).

## How a question round trip works

1. Maya (or anyone) starts a task assigned to Jonas and `claude-jonas` from the page. The task becomes
   claimable.
2. Jonas's bridge receives it on its long poll, creates the worktree and runs the CLI headless with the task
   brief, the client request and an appended protocol instruction (`AGENT_PROTOCOL` in
   `bridge/drivers/base.py`).
3. The CLI is given a JSON schema for its final answer (`FINAL_SCHEMA`, passed with `--json-schema`). The final
   answer is either `done` with a summary or `question` with the question, quick-reply options and who it is
   for.
4. While it works, the bridge streams `agent_update` events ("Reading shop/receipt.py"); the agents panel and
   the task card update on every screen.
5. A `question` final answer sets the task to Needs input and shows a question card. Anyone on the team can
   answer a team or person question; a client question only Clara. The answer records who gave it.
6. The bridge receives the answer on its next poll and resumes the same CLI session with `--resume
   <session_id>`. The agent continues with its context intact.
7. On `done` the task shows the summary, the diff, the changed files and the branch.

The in-app checkout agent asks its questions through the same cards: a team question addressed to Sara, and a
client decision for Clara.

## What is real, what is fixture, what is seeded

| Item | What it is |
| --- | --- |
| Bridge agents with `--agent claude-code` or `--agent grok-build` | Real CLI agents on a real laptop, marked live. Whether a given recording used them is stated in that recording. |
| Bridge agents with `--agent fake` | Scripted driver, no model. Marked not live in the agents panel. |
| Checkout agent and content agent | Real tool-calling agents on the server, using xAI (`grok-4.7`) when `XAI_API_KEY` is set. Without a key they refuse to start and say why. |
| Seeded tasks H-1, H-2, H-3 | Loaded by "Seed demo project" and tagged "seeded". H-1 is shown as done; it was not run live. H-2 and H-3 start as Up next and can be run live. |
| `tests/ui` fixture preview (port 8001) | Invented, labelled states for layout work. Every action is refused. |
| Test suites | Scripted model doubles and fake CLIs. No suite calls a live model. |

## The server agents

These run inside the hub process and are unchanged from the earlier build.

**Checkout agent** (Sara). It receives the client's request, the task and the shop's promises, and works with
seven server-side tools: read the project, propose a check quoted from a promise, write a restricted change to
two expressions in `shop/pricing.py`, run the verifier, request a client decision, ask the team, and submit
for review. Model text is parsed by a small expression language and never passed to `eval`, `exec` or a
shell. Limits: ten tool calls per phase, one retry per phase, a visible model timeout.

**Independent verifier** (`verifier/`, written by Grok Build). For one threshold, balance and fee it
enumerates subtotals €0.01 to €100.00, builds the "before" receipt itself and reports strict increases,
failures of the agent's frozen check and policy failures. `passed` is true only if every count is zero. A
passing source is checked again at a fixed list of other settings (nine for the default task) before it is
marked verified and again at acceptance. That is a claim about those settings, not every possible one.

**Content agent** (Lena). Rewords the five existing delivery texts in `shop/delivery.json` with four tools
and a deterministic content check (structure, length, placeholders, no amounts, no markup; it does not judge
meaning). The project manager accepts a specific run and candidate hash.

**Coordination.** One writer per protected file, a queue per file, and a conflict card naming the task, owner
and agent already holding the file. This is file-level coordination, not semantic conflict detection.

**Time and cost.** Each server run records agent time, waiting time, call and token counts and the
provider-reported API cost (labelled partial or unavailable when the provider omits it). Bridge tasks carry
`cost_usd` and `duration_s` when the CLI reports them.

### Environment variables

| Variable | Value |
| --- | --- |
| `ONE_CENT_BRIDGE_TOKEN` | Optional. Shared token for bridges. If unset the hub generates one and prints it. |
| `XAI_API_KEY` | Needed for the server agents. Stays on the server. |
| `XAI_MODEL` | `grok-4.7` (default) |
| `XAI_BASE_URL`, `XAI_API`, `XAI_TIMEOUT`, `XAI_REASONING_EFFORT` | Optional overrides, see `.env.example` |
| `ONE_CENT_CONTENT` | Optional. `0` starts without the content agent. |

The other views of the earlier build, `/client`, `/pm` and `/workspace`, are still served for the detailed
review of server-agent runs; a server task card on `/project` links to it.

## Tests

No key or network is needed. Run each suite on its own from the repository root.

```powershell
python -m unittest discover -s tests/app -p "test_*.py"
python -m unittest discover -s tests/verifier -p "test_*.py"
python -m unittest discover -s tests/content -p "test_*.py"
python -m unittest discover -s tests/adversarial -p "test_*.py"
python -m unittest discover -s tests/ui -p "test_*.py"
python -m unittest discover -s tests/hub -p "test_*.py"
python -m unittest discover -s tests/bridge -p "test_*.py"
```

Test counts for this build: **TBD by lead.**

- `tests/hub`: hub state, tasks, questions and answers, event log, presence, bridge API and token.
- `tests/bridge`: the bridge runner and worktree handling against a fake CLI, and the Claude Code and Grok
  Build drivers against recorded output fixtures.
- `tests/app`, `tests/content`: server agents with scripted model doubles and the real verifier.
- `tests/verifier`, `tests/adversarial`: written by Grok Build.
- `tests/ui`: static checks of the pages on labelled fixture data. One test needs `node`.

## Development credits

- **Claude Code**: application, hub, bridge, drivers, project page, server agents, restricted patch engine,
  content check, application and UI tests, integration.
- **Grok Build**: the independent verifier `verifier/__init__.py` and `tests/verifier/` (39 tests), built in
  parallel on branch `grok-checks` from the frozen interface in `PARALLEL.md`, without access to the
  application code (commit `2e23935`). It was integrated unmodified in `390abf3`, and the application's first
  contact with it passed the agreed handshake numbers without changes on either side. Grok Build also wrote
  two independent adversarial suites under `tests/adversarial/` (50 tests, notes in `docs/engineering/`).
  Their findings led to the protection of active runs and the check at other settings.
- **Grok Build adversarial review of the hub and bridge:** TBD by lead.
- **Grok Build as a connected agent:** Lena's agent in the demo runs the Grok Build CLI through the bridge.
- **Runtime model** of the server agents: xAI `grok-4.7`.
- **Git authorship**: every commit has the same Git author, because all tools ran on one machine under one Git
  identity. The commits made in Grok Build sessions are `2e23935` (verifier), `70d7004` (adversarial checkout
  suite) and `44da854` (workspace validation suite). Git history alone cannot show which tool wrote a commit.
- Grok Build's follow-up work (`69e33c2`, `aadd63b`, local branch `grok-verifier-hardening`, not in this
  repository) moves the check at other settings into the verifier. It is not merged because it changes the
  verifier's return contract.

## Known limitations

- **Demo identities.** People are picked from a menu and sent as `X-Demo-User`. There is no sign-in. Use a
  private network only.
- **In memory.** Hub and workspace state live in one server process and are lost on restart. There is no
  database.
- **Bridge permissions.** The bridge runs the agent CLI with edit permission, but only inside a git worktree
  under `.bridge-work/` on its own branch. It never edits the developer's checkout directly. It still runs
  with the developer's own user rights; only connect a bridge to a hub you trust.
- **Coordination is file-level** for the server agents and absent between bridge agents working in separate
  worktrees; merging the resulting branches is a human step.
- **Agents.** Drivers exist for Claude Code, Grok Build and a fake driver. There is no OpenCode driver yet.
- **Shop scope.** Synthetic shop, integer cents, one flat delivery fee. The checkout agent edits two
  expressions; the content agent rewords five existing texts.
- **Verification** covers the task's settings and a fixed list of other settings, not every possible one.
- **Not yet verified:** a full run on two physical laptops, and a live question round trip with each real CLI.
  Both are **to be verified** before the recording.
- Model wording and timing vary between live runs.
