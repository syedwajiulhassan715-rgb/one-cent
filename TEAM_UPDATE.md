# One Cent | Team update

Current status for a teammate joining the code. The product description, setup and limitations are in
[README.md](README.md); the interface every session builds against is [docs/HUB_CONTRACT.md](docs/HUB_CONTRACT.md).

## Direction change

The earlier build (`/client`, `/pm`, `/workspace`) was a pricing workflow with one server-side agent. The
Imploa brief asks for something else: one place where a team of two or more people and **their own coding
agents** (Claude Code, Grok Build, OpenCode) run a client project together, live on several laptops. We now
build that:

- `/project`: one shared page with the client request, tasks (person, agent, status), an agents panel and
  question cards, updated live over server-sent events.
- `bridge/`: a small client each developer runs on their laptop to connect their real CLI agent to the hub.
- The checkout agent, content agent and verifier stay as server agents on the same page.

## Status

| Work | Owner (see HUB_CONTRACT) | State |
| --- | --- | --- |
| Hub backend and bridge API | HUB | In progress |
| Bridge core, worktrees, fake driver | BRIDGE | In progress |
| Claude Code driver | CLAUDE driver | In progress |
| Grok Build driver | GROK driver | In progress |
| `/project` page | UI | In progress |
| Questions addressed to a person in the server agents | IN-APP | In progress |
| README, demo script, submission text | Docs | Drafted |
| Integration, test counts | Lead | TBD |
| Two-laptop run, live question round trip with a real CLI | Everyone | To be verified |
| Grok Build adversarial review of hub and bridge | Lead | TBD |

## Where to look

- Demo: [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md)
- Submission text and judge questions: [docs/SUBMISSION.md](docs/SUBMISSION.md)
- Earlier evidence (live server-agent runs of 18 December 2026): `docs/evidence/live-2026-12-18/` and the git
  history of this file.

## Rules

One writer per file as listed in `docs/HUB_CONTRACT.md`. `verifier/`, `tests/verifier/` and
`tests/adversarial/` stay untouched. No new dependencies. No force pushes, no secrets or `.env` files in Git,
nothing merged without the lead.
