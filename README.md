<div align="center">

# One Cent

**One shared page where a team and their coding agents run a client project together.**

Built for the Imploa challenge *Beyond the Terminal*.

**Demo video:** `<link to be added>` &nbsp;·&nbsp; **Read-only preview:** [one-cent-preview.vercel.app](https://one-cent-preview.vercel.app) (recorded demo state, every action refused)

<img src="docs/readme/project-maya-1440.png" alt="The One Cent project page: a Claude Code question card at the top, the client request, the task board and the agents panel" width="100%">

<sub>The project page as Maya, the project manager. Claude Code, running on Jonas's laptop, has stopped to ask a question. Anyone on the team can answer it here.</sub>

</div>

## What it is

Coding agents live in a terminal built for one person. One Cent puts them on one shared page.
Each developer connects their own Claude Code, Grok Build or Codex with a small bridge. The page shows every
task, every agent and every open question, live, to everyone on the project.

## The five must-haves

| Must-have from the brief | How One Cent covers it | See |
| --- | --- | --- |
| **Who works on what, with which agent, in what status** | Every task card shows the person, the agent, whether the agent is live, and the status: Up next, In progress, Needs input, Done. A waiting card says who it waits on. | [Task board](docs/readme/project-clara-1440.png) |
| **One view of every agent** | The agents panel lists each agent, its owner, where it runs (laptop name), online or offline, live or fake, its current task and what it is doing now. | [Agents panel](docs/readme/project-maya-full.png) |
| **Steer agents and answer their questions from the UI** | Create, assign and start tasks from the page. An agent question becomes a card with quick-reply buttons and a text field. The answer resumes the same agent session. | [Question card](docs/readme/project-maya-1440.png) |
| **Client request, tasks and progress in one place** | The client's request, the progress bar, the task board, agent activity, questions, diffs and results sit on one page, fed by one ordered event log. | [Client view](docs/readme/project-clara-1440.png) |
| **Two or more laptops, live** | Every browser gets the full state on connect and each event after it over server-sent events, including who is online. Tested with several browser sessions on one machine; the two-laptop setup is scripted in [`scripts/`](scripts/README.md). | [Run it](#run-it) |

## See it in 60 seconds

The question round trip, as verified live on this build with Claude Code.

1. Maya assigns task H-2, "Add receipt line for loyalty credit", to Jonas and his Claude Code, and starts it from the page.
2. Jonas's bridge picks the task up and runs Claude Code headless in its own git worktree. The card moves to In progress; the agents panel shows what it is reading.
3. Claude Code hits a product decision and stops: *"When no loyalty credit is applied, should the receipt show a 'Loyalty credit' line at €0.00, or leave the line out?"*
4. The question appears as a card at the top of every open page, with the agent's suggested answers. The task moves to Needs input.
5. Anyone on the team clicks an answer. The bridge resumes the same Claude Code session, which finishes the change and reports a summary, a diff and its branch.

<img src="docs/readme/project-maya-full.png" alt="Full project page: question card, client request, task board with person, agent and status on every card, and the agents panel" width="100%">

## Run it

Python 3.11 or newer. Keep everything on a private network: there is no sign-in.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env      # optional: XAI_API_KEY for the in-app checkout agent
```

**Host laptop** (runs the hub):

```powershell
.\scripts\start-host.ps1
# or by hand:
python -m uvicorn app.server:app --host <private lan ip> --port 8000
```

The script picks a private address, generates the bridge token and prints the join link, the page links and the
exact bridge commands. Open `http://<host>:8000/project` and pick who you are. On a second laptop, open
`http://<host>:8000/join`: one link per person and the bridge command for each agent owner.

**Each developer laptop** (connects a real agent):

```powershell
.\scripts\join-laptop.ps1 -Server http://<host>:8000 -Token <token> -As jonas -Agent claude-code -Repo C:\path\to\client-repo
# or by hand:
python -m bridge --server http://<host>:8000 --token <token> --as jonas --agent claude-code --repo <client repo clone>
```

`--agent` is `claude-code`, `grok-build`, `codex` or `fake`. The agent's CLI must be installed and signed in on
that laptop. Within seconds the agent shows as online on every open page. `fake` is a scripted driver for
rehearsal; the page labels it not live.

## How an agent becomes visible

```mermaid
flowchart LR
  subgraph L["Developer laptop"]
    CLI["Agent CLI<br/>Claude Code / Grok Build / Codex<br/>headless, in a git worktree"]
    BR["bridge<br/>python -m bridge"]
  end
  subgraph H["Hub (FastAPI)"]
    S["tasks, agents, questions,<br/>presence, one event log"]
  end
  subgraph B["Every teammate's browser"]
    P["/project"]
  end
  CLI -- "streamed output" --> BR
  BR -- "register, heartbeat,<br/>long-poll work, events" --> S
  S -- "server-sent events" --> P
  P -- "start task, answer question" --> S
  S -- "answer on next poll" --> BR
  BR -- "resume same session" --> CLI
```

- The bridge gives the CLI a JSON schema for its final answer. The answer is either `done` with a summary, or
  `question` with the question, quick replies and who it is for. A question becomes a card on the page.
- The answer travels back on the bridge's next poll. The bridge resumes the same CLI session, so the agent keeps
  its context.
- Each run gets its own git worktree under `.bridge-work/` on its own `agent/<task>` branch. The result is a
  commit, a diff, the changed files and the agent's step-by-step transcript, shown under "Agent steps" on the
  done card. The developer's own checkout is never touched; merging is a human step.
- If a bridge or the hub restarts, the bridge registers again by itself. Work it never claimed is offered again;
  a run it had claimed is marked stopped so a person can restart it.

The full interface is in [`docs/HUB_CONTRACT.md`](docs/HUB_CONTRACT.md).

## The checkout agent that proves its work

The demo client, Clara, runs a synthetic shop. Her request: let customers spend their remaining loyalty
balance, even one cent, and keep the delivery rules unless she approves a change.

The trap: spending **€0.01** of credit takes a €60.00 basket under the free-delivery threshold. The customer
pays **€5.99 more**.

<img src="docs/readme/checkout-decision-1440.png" alt="Client decision view: two receipts side by side, €60.00 without credit and €65.99 with €0.01 credit, and a decision card for the client" width="100%">

<sub>Client decision view, shown on labelled preview data ("Not a live run").</sub>

1. Sara's in-app checkout agent (`grok-4.7`) writes a restricted change to two pricing expressions.
2. An independent verifier enumerates 10,000 order values (€0.01 to €100.00) and finds every one where the bill goes up.
3. The agent does not guess the policy. It sends Clara a decision card on the page.
4. Clara answers. The agent repairs the change and the verifier passes again, at the task's settings and a fixed list of other settings.
5. Maya, the project manager, accepts the specific verified run.

## What is real

| Item | Status |
| --- | --- |
| Claude Code (Jonas), Grok Build (Lena), Codex (Sara) through `python -m bridge` | **Live.** Real CLIs connected to one hub. Claude Code asked the question above as a card. Grok Build completed task H-4, an item-count line on the receipt with a test, in its own git worktree. |
| Checkout agent and content agent | **Live** on the server with `XAI_API_KEY` set (`grok-4.7`). Without a key they refuse to start and say why. |
| Seeded tasks | **Seeded** by "Seed demo project" and labelled "seeded" on the page. |
| `tests/ui` preview (port 8001) and the decision image above | **Fixture.** Invented, labelled states for layout work. Every action is refused. |
| `--agent fake` | **Fake driver.** Scripted, no model. The page labels it not live. |
| Two physical laptops | **Not yet verified.** Tested with several browser sessions on one machine; setup scripted in `scripts/`. |

## Repository map

| Path | What it is |
| --- | --- |
| `app/hub.py`, `app/hub_routes.py` | The hub: people, agents, tasks, questions, presence, event log, bridge API, live stream |
| `app/static/project.*` | The shared project page |
| `app/join_routes.py`, `app/static/join.html` | The join page for a second laptop |
| `bridge/` | The bridge and its drivers: `claude_code.py`, `grok_build.py`, `codex.py`, `fake.py` |
| `app/project.py`, `app/workspace.py` | The in-app checkout agent, its run state, client decision and acceptance |
| `verifier/` | The independent verifier (Grok Build) |
| `scripts/` | `start-host.ps1` and `join-laptop.ps1` for the two-laptop setup |
| `docs/HUB_CONTRACT.md` | The interface every part was built against |

## Safety

- **Private network only.** There is no sign-in; people are demo identities. Bind to a private address, never expose the hub to the internet. Bridges need a shared token.
- **Agents edit only inside a git worktree** on their own branch. Nothing is pushed.
- **Grok Build:** its `--sandbox workspace` flag is not enforced on Windows. There the allowlist of permitted commands is the boundary; `git push`, `rm -rf` and network fetches are denied.
- The bridge still runs with the developer's own user rights. Only connect it to a hub you trust.

## Tests

No key or network needed. From the repository root:

```powershell
python -m unittest discover -s tests/app -p "test_*.py"
python -m unittest discover -s tests/verifier -p "test_*.py"
python -m unittest discover -s tests/content -p "test_*.py"
python -m unittest discover -s tests/adversarial -p "test_*.py"
python -m unittest discover -s tests/ui -p "test_*.py"
python -m unittest discover -s tests/hub -p "test_*.py"
python -m unittest discover -s tests/bridge -p "test_*.py"
```

Suites use scripted model doubles and fake CLIs; none calls a live model. One UI test needs `node`.

## Built with

- **Claude Code** built the application: hub, bridge, drivers, project page, server agents, restricted patch engine and integration.
- **Grok Build** wrote the independent verifier (`verifier/`, `tests/verifier/`) from a frozen interface without access to the application code, and the two adversarial suites in `tests/adversarial/`. Their findings led to protection of active runs and the check at other settings.
- **Runtime model** of the checkout agent: xAI `grok-4.7`.
- All commits share one Git identity, so Git history alone cannot show which tool wrote a commit.

## Limitations

- No accounts: demo identities over `X-Demo-User`, private network only.
- State lives in memory in one process; a restart loses it.
- Bridge agents in separate worktrees cannot overwrite each other, but merging their branches is a human step.
- No OpenCode driver yet. New CLIs plug in through `bridge/drivers/base.py`.
- The verifier covers the task's settings and a fixed list of others, not every possible setting.
- The two-laptop run on physical machines is not yet verified.
- Model wording and timing vary between live runs.
