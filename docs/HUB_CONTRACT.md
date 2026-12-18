# Hub contract | frozen interface for the parallel build

This is the shared contract for the Imploa "Beyond the Terminal" rebuild. Every parallel session builds
against it. Change it only through the lead. Development context only: never give it to a runtime model.

## Goal (the five must-haves of the Imploa brief)

1. **Who works on what.** Every task shows the person, the agent they work with, and a status
   (`up_next`, `in_progress`, `needs_input`, `done`).
2. **See every agent.** One panel: each agent, its owner, its current task and what it is doing right now.
3. **Steer without commands.** Anyone on the team creates a task, assigns it to a person and their agent, or
   answers an agent's question from the UI. Questions are cards with quick-reply buttons and a text field.
4. **One project, one place.** The client request, its tasks and the agents' progress on one page.
5. **Real teamwork.** Two or more people on their own laptops see the same state live, including who is online.

Strong demo: two laptops, one live project; an agent asks, a teammate answers in the UI, the agent continues;
at least one REAL coding agent (Claude Code or Grok Build CLI) connected through the bridge, not mock data.

## Ownership (one writer per file)

| Owner | Files |
| --- | --- |
| HUB (backend) | `app/hub.py`, `app/hub_routes.py`, the router registration lines in `app/server.py`, `tests/hub/` |
| BRIDGE core | `bridge/__init__.py`, `bridge/__main__.py`, `bridge/client.py`, `bridge/worktree.py`, `bridge/runner.py`, `bridge/protocol.py`, `bridge/drivers/__init__.py`, `bridge/drivers/fake.py`, `tests/bridge/test_core*.py`, `tests/bridge/fake_cli.py` |
| CLAUDE driver | `bridge/drivers/claude_code.py`, `tests/bridge/test_claude_driver.py`, `tests/bridge/fixtures/claude_*` |
| GROK driver | `bridge/drivers/grok_build.py`, `tests/bridge/test_grok_driver.py`, `tests/bridge/fixtures/grok_*` |
| UI | `app/static/project.html`, `app/static/project.js`, `app/static/project.css`, `tests/ui/test_project_page.py` |
| IN-APP agent | `app/project.py`, `app/workspace.py`, `tests/app/` (questions any time, addressed to a person) |
| Lead | this file, `bridge/drivers/base.py`, README, integration, merges |

Never edit another owner's file. `verifier/`, `tests/verifier/`, `tests/adversarial/` stay untouched.
Standard library plus the existing `requirements.txt` (fastapi, uvicorn, httpx). No new dependencies.

## People and agents (seeded identities; labels, not accounts)

| Person id | Name | Role | Agents |
| --- | --- | --- | --- |
| `maya` | Maya Okafor | pm | none |
| `jonas` | Jonas Weber | developer | `claude-jonas` (Claude Code, bridge) |
| `lena` | Lena Hofer | developer | `grok-lena` (Grok Build, bridge), `content` (Delivery content agent, server) |
| `sara` | Sara Ilic | developer | `checkout` (One Cent checkout agent, server) |
| `clara` | Clara Brandt | client | none |

`maya`, `jonas`, `lena`, `clara` already exist in `app/workspace.py` MEMBERS; IN-APP adds `sara`
(role developer). HUB defines the agent registry below.

```
Agent = {
  "id": str,                 # "claude-jonas", "grok-lena", "checkout", "content", or a bridge-registered id
  "name": str,               # "Claude Code", "Grok Build", "Checkout agent", "Content agent"
  "kind": "claude-code" | "grok-build" | "codex" | "checkout" | "content" | "fake",
  "owner": person id,
  "runtime": "bridge" | "server",
  "host": str | None,        # bridge: the laptop name it reported; server: None
  "online": bool,            # bridge: heartbeat within 15 s; server: True when its model is configured
  "live": bool,              # True only for a real model / real CLI, False for the fake driver
  "status": "idle" | "working" | "needs_input" | "offline",
  "task_id": str | None,     # current task
  "now": str | None,         # latest agent_update text, e.g. "Editing shop/receipt.py"
  "now_at": float | None,
}
```

A bridge registers with an `agent_id`. If it matches a seeded agent the bridge takes it over; otherwise HUB
creates it with the given owner.

## Tasks

HUB owns tasks executed by bridge agents and humans (`executor: "bridge" | "human"`). Tasks of the two
server agents stay in `app/workspace.py` (`executor: "server"`) and HUB maps them into the same shape.

```
HubTask = {
  "id": str,                 # bridge/human tasks: "H-1", "H-2"...; server tasks keep "T-1"...
  "title": str, "description": str,
  "assignee": person id,
  "agent_id": str | None,    # None = human-only task
  "executor": "bridge" | "server" | "human",
  "status": "up_next" | "in_progress" | "needs_input" | "done",
  "waiting_on": person id | "client" | "pm" | None,   # who must act when status is needs_input
  "waiting_text": str | None,                          # "Needs input from Sara"
  "question": Question | None,                          # the open question, if any
  "files": [str],            # files the agent reported touching
  "result": None | {"summary": str, "diff": str, "files": [str], "branch": str | None, "commit": str | None,
                    "cost_usd": float | None, "duration_s": float | None},
  "created_by": person id, "created_at": float, "updated_at": float,
  "started_at": float | None, "finished_at": float | None,
  "link": str | None,        # server tasks: "/workspace?task=T-1" for the detailed review
}
Question = {"id": str, "task_id": str, "agent_id": str, "for": person id | "team" | "client",
            "question": str, "options": [str], "asked_at": float}
```

## Events (one ordered log; every view reads it)

```
Event = {"seq": int, "at": float, "type": EventType, "task_id": str | None, "agent_id": str | None,
         "actor": str, "text": str, "data": dict}
EventType = "client_request" | "task_created" | "task_assigned" | "status_changed" | "agent_update"
          | "question" | "answer" | "done" | "presence"
```
`seq` increases by one per event, starting at 1 after a reset. HUB keeps the last 500.

## HTTP API (HUB)

Browser identity is the header `X-Demo-User: <person id>` (as today).

| Method, path | Body / query | Result |
| --- | --- | --- |
| `GET /project` | | serves `app/static/project.html` |
| `GET /api/hub/state` | `?session=&member=` doubles as presence heartbeat | `{"project", "people", "online", "agents", "tasks", "questions", "events" (last 100), "seq", "now"}` |
| `GET /api/hub/stream` | `?session=&member=&since=<seq>` | Server-sent events. On connect: `event: state` with the full state. Then `event: event` with each Event JSON, and `event: state` at most once per second when anything changed. A comment line `: ping` every 10 s. Presence is refreshed while the stream is open. |
| `POST /api/hub/tasks` | `{"title", "description", "assignee", "agent_id"}` | `{"task_id"}`. `agent_id` of a server agent creates the task in the workspace (kind `agent` needs `request` + amounts: pass `request`, `threshold`, `balance`, `fee` as in `/api/workspace/tasks`). |
| `POST /api/hub/tasks/{id}/assign` | `{"assignee", "agent_id"}` | `{ok}`; only while `up_next` |
| `POST /api/hub/tasks/{id}/start` | | bridge task: becomes claimable; server task: `workspace.start` |
| `POST /api/hub/tasks/{id}/move` | `{"status", "note"}` | human tasks only |
| `POST /api/hub/tasks/{id}/cancel` | | |
| `POST /api/hub/questions/{qid}/answer` | `{"text"}` | `{ok}`. Anyone on the team may answer a team or person question (the answer records who). A `client` question only by `clara`. Routed to the bridge, or to `workspace.answer` / `project.decide` for server agents. |
| `POST /api/hub/seed` | | loads the demo project (below); refused while an agent is working |
| `POST /api/hub/client/request` | `{"request"}` from `clara` | records a `client_request` event and sets `project.request` |

Errors: `{"error": str}` with 400/403/404/409, as `ActionError` today.

## Bridge API (HUB server side, BRIDGE client side)

Header `X-Bridge-Token`. The server reads `ONE_CENT_BRIDGE_TOKEN`; if unset it generates one at start and
prints `Bridge token: <token>` to stdout. Wrong token: 403.

| Method, path | Body | Result |
| --- | --- | --- |
| `POST /api/bridge/register` | `{"agent_id", "owner", "kind", "name", "host", "live"}` | `{"ok", "agent"}` |
| `POST /api/bridge/heartbeat` | `{"agent_id"}` | `{"ok"}` |
| `GET /api/bridge/work?agent_id=&wait=20` | long poll, at most `wait` seconds | `{"task": BridgeBrief | null, "answers": [{"task_id", "question_id", "text", "by"}], "cancel": [task_id]}` |
| `POST /api/bridge/events` | `{"agent_id", "task_id", "events": [BridgeEvent]}` | `{"ok"}` |

```
BridgeBrief = {"task_id", "title", "description", "client_request", "assignee", "project": {"name", "client"}}
BridgeEvent = {"type": "claimed" | "agent_update" | "question" | "done" | "failed", "text": str, "data": {...}}
  claimed:      {}                                        -> task in_progress
  agent_update: {"tool": str | None, "file": str | None}  -> agent.now = text
  question:     {"question_id", "question", "options": [str], "for": person id | "team"} -> needs_input
  done:         the HubTask.result fields                 -> status done
  failed:       {"error": str}                            -> needs_input, waiting_on = assignee
```
A task is handed to a bridge only when it is started, assigned to that `agent_id`, and the agent is idle.
An answer is delivered once (removed from the queue when returned by `/work`).

## Bridge client (BRIDGE + drivers)

Run on each teammate's laptop:
`python -m bridge --server http://<host>:8000 --token <t> --as jonas --agent claude-code --repo <path>`
(`--agent-id` defaults to `<kind short>-<person>`, e.g. `claude-jonas`; `--agent fake` for offline demos.)

For each task: a git worktree of `--repo` at `.bridge-work/<task_id>` on branch `agent/<task_id>`; the driver
runs there; on `done` the runner commits the changes and sends `git diff <base>..HEAD` (max 60 KB) and the
changed file list. The repo itself is never modified outside its worktree.

Driver interface: `bridge/drivers/base.py` (lead-owned). Drivers yield normalized `DriverEvent`s. Questions use
structured output: the driver passes the JSON schema `FINAL_SCHEMA` (in base.py) with `--json-schema`, and the
appended instruction `AGENT_PROTOCOL`. A `{"status": "question"}` final answer becomes a question; the answer
resumes the same CLI session (`--resume <session_id>`).

## Demo seed (`POST /api/hub/seed`)

Project "Checkout loyalty credit" for client Clara Brandt (synthetic shop). Client request: "Let customers spend
their remaining loyalty balance at checkout, even a single cent. Keep our existing delivery rules unless I
approve a change." Seeded tasks (labelled `seeded: true` and shown with a "seeded" tag in the UI):
- H-1 "Show the loyalty balance on the checkout page": Lena with Grok Build, done.
- H-2 "Add receipt line for loyalty credit": Jonas with Claude Code, up_next (to be started live).
- H-3 "Test checkout with 50 sample baskets": Lena, human, up_next.
Plus the real server task created through the workspace for Sara's checkout agent (not seeded; started live).
Seeded items never claim to be live runs.
