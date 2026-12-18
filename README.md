<div align="center">

<img src="app/static/favicon.svg" alt="One Cent logo: a one-cent coin" width="96" height="96">

# One Cent

**Your coding agents live in one person's terminal. One Cent puts them on the whole team's page.**

Each developer connects their own Claude Code, Grok Build or Codex.<br>
Everyone sees who and which agent is on every task, and anyone can answer an agent's question with one click.

**[Open the read-only preview](https://one-cent-preview.vercel.app)** · <sub>No sign-in. Recorded demo state; every action is refused.</sub>

[![Imploa challenge](https://img.shields.io/badge/Grok%20Build%20Hackathon%20Vienna-Imploa%20·%20Beyond%20the%20Terminal-1f2328?style=flat-square)](docs/SUBMISSION.md)
![3 real agent CLIs](https://img.shields.io/badge/real%20agent%20CLIs-Claude%20Code%20·%20Grok%20Build%20·%20Codex-f2b441?style=flat-square)
![Grok Build review](https://img.shields.io/badge/Grok%20Build%20hub%20attack%20suite-14%2F14-3ccf8e?style=flat-square)
![Verifier](https://img.shields.io/badge/verifier-10%2C000%20subtotals%20per%20check-3ccf8e?style=flat-square)
![Python](https://img.shields.io/badge/Python-FastAPI%20·%20SSE-141831?style=flat-square&logo=fastapi&logoColor=white)

<img src="docs/media/one-cent-live.webp" alt="Animation of a real run: Maya starts task H-2; Claude Code on Jonas's laptop goes In progress, stops to ask a product question that appears as a card on every page, Jonas answers with one click, the same session asks a follow-up, and the task lands in Done with its branch, commit and diff" width="100%">

**[▶ Watch the live round trip](docs/media/one-cent-live.mp4)** · <sub>A real recording, played at 1.5×. Claude Code is running headless; nothing is mocked.</sub><br>
**▶ Narrated demo video:** `<link to be added>`

</div>

---

## About

One Cent is a shared project room for a team and their AI coding agents, built at the Grok Build Hackathon Vienna for Imploa's challenge *Beyond the Terminal*. A small bridge on each laptop runs that developer's own agent CLI headless, in a separate git worktree, and turns its work into events. One hub streams those events to every teammate's browser. The agents are real: Claude Code, Grok Build and Codex all plug in through the same interface.

**Read-only preview:** <https://one-cent-preview.vercel.app> · **Code:** this repository, branch `imploa-hub`

## For judges: the 3-minute path

1. Open the **[preview](https://one-cent-preview.vercel.app)**. Switch *You are* between Maya (PM), Jonas (Claude Code), Lena (Grok Build) and Clara (client).
2. Read the open question card, the task board (person + agent + status on every card) and the agents panel.
3. Watch the video for the live round trip: a real agent asks, a teammate answers in the page, and the agent continues.
4. Check [Evidence](#evidence) for the commits and tests behind each claim.

## The problem

A coding agent today is a private conversation. It runs in one developer's terminal, and when it gets stuck it asks *that* person, even if the answer belongs to the PM or the client. Nobody else can see which agent is on which task, what it is doing now, or that it has been waiting for twenty minutes. With three people and three agents on one client project, the team loses track.

## What One Cent does

Maya, the PM, starts task H-2 for Jonas and his Claude Code. Seconds later, on every laptop:

- **The task moves to In progress** with the agent's live "now" line: what it is reading or editing.
- **The agent asks instead of guessing.** Claude Code hits a decision it can't make: *"When no loyalty credit is applied, should the receipt show a 'Loyalty credit' line at €0.00, or leave the line out?"* The question becomes a card at the top of everyone's page, with the agent's suggested answers.
- **Anyone answers with one click.** The same Claude Code session resumes with the answer and keeps its context. It finishes with a summary, a diff, the changed files, its branch and commit, and its step-by-step transcript.

Everything else is on the same page: the client's request at the top, a board with four columns (Up next, In progress, Needs input, Done), an agents panel showing who runs each agent, on which laptop and what it is doing now, a live activity feed, and who is online. The client, Clara, sees her request and progress and answers only the questions addressed to her.

## The five must-haves

| Must-have from the brief | How One Cent covers it | See |
| --- | --- | --- |
| **Who works on what** | Every task card shows the person, the agent, whether the agent is live, and the status. A waiting card says who it is waiting on. | [Board](docs/evidence/project-ui/live-1440-team.png) |
| **See every agent** | The agents panel lists each agent, its owner, its laptop, whether it is online, whether it is live or fake, its task and its current step. | [Agents](docs/readme/project-maya-full.png) |
| **Steer without commands** | Create, assign and start tasks from the page. Agent questions are cards with quick replies and a text field. | [Question](docs/evidence/project-ui/live-1440-needs-input.png) |
| **One project, one place** | Client request, progress, tasks, questions, diffs and activity on one page, fed by one ordered event log. | [Client view](docs/evidence/project-ui/live-1440-client.png) |
| **Real teamwork** | Every browser gets the full state on connect and every event after it, including presence. | [Two sessions](docs/evidence/rehearsal/02-h2-question-jonas.png) |

## A real run, step by step

Captured from the live hub on 18 December 2026, with a real Claude Code on Jonas's bridge. It asked two questions, both were answered in the page, and it finished on `agent/H-2` (commits `c609ab60` and `92473749`, from two runs).

<table>
  <tr>
    <td width="33%" align="center"><img src="docs/media/01-board.webp" alt="The board before the run: client request, four columns, five agents online"><br><sub><b>1</b> · The project: request, board, five agents online</sub></td>
    <td width="33%" align="center"><img src="docs/media/02-in-progress.webp" alt="H-2 in progress: Claude Code's live line reads 'Reading shop/pricing.py'"><br><sub><b>2</b> · Maya presses Start; Claude Code works live</sub></td>
    <td width="33%" align="center"><img src="docs/media/03-question-maya.webp" alt="Needs input from Jonas: Claude Code's question with three quick replies"><br><sub><b>3</b> · The agent stops and asks the team</sub></td>
  </tr>
  <tr>
    <td width="33%" align="center"><img src="docs/media/03-question-jonas.webp" alt="The same question on Jonas's page"><br><sub><b>4</b> · Same card on Jonas's laptop, live</sub></td>
    <td width="33%" align="center"><img src="docs/media/04-follow-up.webp" alt="After the answer, the same session asks which label to use"><br><sub><b>5</b> · Answered; the same session asks a follow-up</sub></td>
    <td width="33%" align="center"><img src="docs/media/05-done.webp" alt="H-2 done: summary, changed files, branch and commit, Agent steps (14), Show diff"><br><sub><b>6</b> · Done: files, branch @ commit, 14 agent steps, diff</sub></td>
  </tr>
  <tr>
    <td width="33%" align="center"><img src="docs/media/06-client.webp" alt="The client's view: her request and the project's progress"><br><sub><b>7</b> · The client sees her project</sub></td>
    <td width="33%" align="center"><img src="docs/media/07-join.webp" alt="Join page: one link per person and the bridge command for each agent owner"><br><sub><b>8</b> · <code>/join</code>: one link per person for a second laptop</sub></td>
    <td width="33%" align="center"><img src="docs/media/08-phone.webp" alt="The project page on a phone-sized screen" width="60%"><br><sub><b>9</b> · Works on a phone too</sub></td>
  </tr>
</table>

## More screens

<table>
  <tr>
    <td width="25%" align="center"><img src="docs/evidence/project-ui/live-1440-needs-input.png" alt="Needs input: the agent's question as a large card with quick replies"><br><sub>An agent's question, for the whole team</sub></td>
    <td width="25%" align="center"><img src="docs/evidence/project-ui/live-1440-team.png" alt="Task board with person, agent and status on every task, and the agents panel"><br><sub>Person + agent + status on every task</sub></td>
    <td width="25%" align="center"><img src="docs/evidence/project-ui/live-1440-done-diff.png" alt="A done task with summary, changed file, branch and commit, and the diff"><br><sub>Done: summary, branch, commit, diff</sub></td>
    <td width="25%" align="center"><img src="docs/evidence/project-ui/live-1440-client.png" alt="The client's view: request box, client questions and read-only progress"><br><sub>The client sees her project</sub></td>
  </tr>
  <tr>
    <td width="25%" align="center"><img src="docs/evidence/rehearsal/02-h2-question-maya.png" alt="Maya's session showing the open question"><br><sub>Maya's laptop…</sub></td>
    <td width="25%" align="center"><img src="docs/evidence/rehearsal/02-h2-question-jonas.png" alt="Jonas's session showing the same open question"><br><sub>…and Jonas's: the same state, live</sub></td>
    <td width="25%" align="center"><img src="docs/evidence/checkout-ui/client-decision-1440.png" alt="Receipts side by side: €60.00 without credit, €65.99 with one cent of credit"><br><sub>€0.01 of credit, €5.99 more to pay</sub></td>
    <td width="25%" align="center"><img src="docs/evidence/checkout-ui/iter2-pm-verified-1440.png" alt="The PM view with a verified revision ready to accept"><br><sub>The PM accepts only a verified run</sub></td>
  </tr>
</table>

<sub>The step-by-step gallery above is the live hub with real agents. These come from rehearsal runs on the same build, with the scripted driver, and from labelled preview data. The page always marks which is which.</sub>

## Results

Measured on this build on 18 December 2026. Commands are under [Tests](#tests).

| What | Result |
| --- | --- |
| Real agent CLIs connected to one hub through the same bridge | **3**: Claude Code (Jonas), Grok Build (Lena), Codex (Sara) |
| A real agent asked a question that was answered in the page | **Yes, twice in one run.** Claude Code on H-2 asked about the €0.00 line, then about the label; both answered with one click; it finished on `agent/H-2` |
| A real agent finished a task live | **Yes.** Grok Build, task H-4: an item-count line on the receipt, with a test, in its own worktree |
| Grok Build's black-box attack on the hub contract | **2 real defects found, both fixed.** Now 14 / 14 pass (`3ea2a42` → `95ea90c`) |
| Verifier coverage per check | **10,000 subtotals** (€0.01–€100.00), control orders, and a recheck at fixed other settings |
| The €0.01 trap | Caught: a €60.00 basket with €0.01 of credit costs **€65.99**. The agent asks the client instead of guessing |
| Two physical laptops | **Not yet filmed.** Tested with several browser sessions on one machine; the setup is scripted |

## How it works

```mermaid
flowchart LR
  subgraph L["Each developer laptop"]
    CLI["Agent CLI<br/>Claude Code · Grok Build · Codex<br/>headless, own git worktree"]
    BR["bridge<br/>python -m bridge"]
  end
  subgraph H["Hub · FastAPI"]
    S["tasks · agents · questions<br/>presence · one event log"]
  end
  subgraph B["Every teammate's browser"]
    P["/project"]
  end
  CLI -- "streamed output" --> BR
  BR -- "register · heartbeat<br/>long-poll work · events" --> S
  S -- "server-sent events" --> P
  P -- "start task · answer question" --> S
  S -- "answer on next poll" --> BR
  BR -- "resume same session" --> CLI
```

| Component | Path | What it does |
| --- | --- | --- |
| Hub | `app/hub.py`, `app/hub_routes.py` | People, agents, tasks, questions, presence and one ordered event log. The bridge API (register, heartbeat, long-poll work, events) and the live stream. Refuses events that break the contract, such as `done` before `claimed`. |
| Project page | `app/static/project.*` | Board, needs-input cards, agents panel, activity feed and presence, for PM, developers and client. |
| Join page | `app/join_routes.py` | One link per person and the exact bridge command for each agent owner on a second laptop. |
| Bridge | `bridge/runner.py`, `bridge/worktree.py` | Picks up work, creates a worktree per run on `agent/<task>`, streams progress, posts questions, resumes on answers, commits and reports. Registers again after a restart. |
| Drivers | `bridge/drivers/` | `claude_code.py` (`claude -p`, stream-json), `grok_build.py` (`grok -p`, allowlist), `codex.py` (`codex exec --json`), `fake.py` (rehearsal). All share `base.py`. |
| Checkout agent | `app/project.py`, `app/workspace.py` | The in-app agent (`grok-4.7`) that may change only authorized pricing expressions, proves its change and asks the client about policy. |
| Verifier | `verifier/` (Grok Build) | Independent checker: 10,000 subtotals, control orders, counts of higher bills, wrong credit and wrong delivery. Reached only through `app/verifier_adapter.py`. |
| Contract | `docs/HUB_CONTRACT.md` | The frozen interface every part was built against. |

## How an agent asks, and how the answer gets back

- **The final answer has a fixed shape.** The bridge gives each CLI one JSON schema: `done` with a summary, or `question` with the question, quick replies and who it is for. Questions arrive as data, never guessed from free text, so any CLI's question becomes a clickable card.
- **The answer resumes the same session.** It travels back on the bridge's next poll, and the same session continues with its context intact.
- **Work is isolated and traceable.** Each run has its own git worktree and branch. The developer's checkout is never touched, nothing is pushed, and merging is a human step.
- **Restarts are survivable.** A restarted bridge registers again. Unclaimed work is offered again, and a run it had claimed is marked stopped so a person can restart it.

## The checkout agent that proves its work

The demo client, Clara, runs a synthetic shop. Her request: let customers spend their remaining loyalty balance, even one cent, and keep the delivery rules unless she approves a change. The trap: **€0.01** of credit takes a €60.00 basket under the free-delivery threshold, so the customer pays **€5.99 more**.

| Step | What decides it |
| --- | --- |
| The agent freezes a check tied to one sentence of the client's promises | Server: the check must fail a higher bill and pass a lower one, and cannot be replaced afterwards |
| It writes the literal change, touching only the credit expression | Server: the delivery rule is locked until the client approves |
| The verifier sweeps 10,000 subtotals, then rechecks a pass at other fixed settings | Grok Build's verifier, called as a black box |
| On a delivery conflict, its only move is to ask the client | Server: every figure the client sees comes from the verifier; the agent's own text may not contain numbers |
| The client's "Keep free delivery" unlocks the delivery rule, and the repair must pass again | Client approval, then the same frozen check |
| The PM accepts that exact verified version | Hash and verification id must match |

## Where AI is used, and where it is not

| Step | Who decides |
| --- | --- |
| Writing code for a task | The developer's own agent CLI, in its own worktree |
| Whether to stop and ask | The agent. The question's shape and who receives it are fixed by the schema |
| Who may answer a client question, and when a task counts as done | The hub's code |
| Whether a pricing change is correct | The independent verifier's code, never a model |
| Changing the delivery policy, accepting a change, merging | People: the client, the PM, the developer |

## Built with Grok Build

- **Independent reviewer during the build.** Grok Build wrote the verifier (`verifier/`, `tests/verifier/`, `2e23935`) from a frozen interface, without seeing our code, using the standard library only. We merged it unchanged (`390abf3`).
- **Three black-box suites in `tests/adversarial/`.** Each one led to a fix:
  - The checkout suite showed that a repair could pass the tested settings and still misprice at another fee. We added the recheck at other settings before acceptance.
  - The workspace suite led to protecting an active run from being replaced.
  - The hub suite (`3ea2a42`) found that a bridge could report `done` for a task it never claimed, and that answering a closed question returned 404 instead of 409. Both were fixed in `95ea90c`.
- **Written reviews.** [`docs/engineering/`](docs/engineering) records each review and its limitations.
- **Runtime agent.** Lena's agent on the board is Grok Build, run headless by `bridge/drivers/grok_build.py` with `--permission-mode dontAsk` and an explicit allowlist.
- **Rules.** `AGENTS.md` (role guard) and `PARALLEL.md` gave Grok its own branch and folders. Claude Code never edits them.
- **Claude Code** built the hub, bridge, drivers, page, checkout agent and integration. It ran several agents in parallel in separate worktrees, each owning its own files, and merged them one branch at a time.

## Evidence

| Claim | Where to check |
| --- | --- |
| Real Claude Code asked a product question as a card | [`docs/readme/project-maya-1440.png`](docs/readme/project-maya-1440.png), captured from the live hub |
| Start → question → answer → done, seen in two sessions | [`docs/evidence/rehearsal/`](docs/evidence/rehearsal) |
| The hub contract holds under black-box attack | `tests/adversarial/hub/` (Grok Build): 14 tests pass |
| A restarted bridge gets work again; each run has its own worktree | `tests/hub/`, `tests/bridge/test_worktree_reuse.py` |
| €0.01 makes a bill go up, and the repaired change does not | `verifier/`, `tests/verifier/`, `tests/adversarial/` |
| Checkout run: before, proposed, accepted | [`docs/evidence/live-2026-12-18/`](docs/evidence/live-2026-12-18) |
| Independent reviews and their limits | [`docs/engineering/`](docs/engineering) |

## Run it

Python 3.11+. Keep everything on a **private network**: the live hub has no sign-in.

```powershell
py -m venv .venv; .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env        # optional: XAI_API_KEY for the in-app checkout agent

# Host laptop: runs the hub, prints the join link and bridge commands
.\scripts\start-host.ps1

# Each developer laptop: connects a real agent
.\scripts\join-laptop.ps1 -Server http://<host>:8000 -Token <token> -As jonas -Agent claude-code -Repo C:\path\to\client-repo
# or: python -m bridge --server http://<host>:8000 --token <token> --as jonas --agent claude-code|grok-build|codex|fake --repo <client repo>
```

Open `http://<host>:8000/project` and pick who you are, or open `/join` on a second laptop. The agent's CLI must be installed and signed in on that laptop. `--agent fake` is a scripted driver for trying the full round trip without any model; the page labels it not live.

### Tests

No key or network needed. Suites use scripted model doubles and fake CLIs; none calls a live model.

```powershell
python -m unittest discover -s tests/hub -p "test_*.py"
python -m unittest discover -s tests/bridge -p "test_*.py"
python -m unittest discover -s tests/adversarial/hub -t . -p "test_*.py"   # Grok Build's hub attack suite
python -m unittest discover -s tests/verifier -p "test_*.py"
python -m unittest discover -s tests/adversarial -p "test_*.py"
python -m unittest discover -s tests/app -p "test_*.py"
python -m unittest discover -s tests/content -p "test_*.py"
python -m unittest discover -s tests/ui -p "test_*.py"                  # one test needs node
```

<details>
<summary><b>Repository layout</b></summary>

```
app/            hub, hub routes, join page, checkout agent, workspace, server, static pages
bridge/         runner, worktrees, drivers (claude_code, grok_build, codex, fake)
verifier/       independent checker (Grok Build)
tests/          hub, bridge, app, content, ui, verifier (Grok), adversarial (Grok)
scripts/        start-host.ps1, join-laptop.ps1
api/            the read-only Vercel preview entry point
docs/           hub contract, demo script, submission, engineering reviews, evidence
```

</details>

## Safety

- **Private network only.** There is no sign-in; people are demo identities. Bridges need a shared token. The public preview is fixture data and refuses every action.
- **Agents edit only inside a git worktree** on their own branch. Nothing is pushed.
- **Grok Build:** its `--sandbox workspace` flag is not enforced on Windows. There the allowlist is the boundary: `git push`, `rm -rf` and network fetches are denied.
- The bridge runs with the developer's own user rights. Connect it only to a hub you trust.

## Limitations

- No accounts: demo identities only, so the hub stays on a private network.
- State lives in memory in one process; a restart of the hub loses it.
- Merging agent branches is a human step.
- The verifier covers the task's settings and a fixed list of others, not every setting. The refund promise is not verified.
- Two physical laptops are scripted but not yet filmed.
- Model wording and timing vary between live runs.

## Roadmap

- Sign-in and persistent storage, so the hub can leave the private network.
- One-click merge of an accepted agent branch into the client repository.
- More drivers (OpenCode, Aider): one file each, implementing `bridge/drivers/base.py`.
