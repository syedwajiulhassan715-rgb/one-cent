# One Cent | Submission

## Pitch (under 140 characters)

One shared page where a client, a PM and developers run their own Claude Code and Grok Build agents together, live.

## Description (under 1000 characters)

Coding agents live in one person's terminal; the rest of the team cannot see who works on what or where an
agent is stuck. One Cent is one shared project page. The client request, tasks and agent progress sit
together; every task shows the person, the agent and a live status. Developers connect their real Claude Code
or Grok Build from their own laptops with a small bridge that runs the agent headless in a git worktree and
streams its work. When an agent needs a decision it asks on the page, and anyone on the team answers with one
click; the agent resumes the same session. An in-app checkout agent proves its changes with an independent
verifier over 10,000 order values and asks the client when a change would break a promise (€0.01 of credit,
€5.99 more delivery). Two or more laptops see the same state live.

## How it meets the brief

| Brief | One Cent |
| --- | --- |
| See who works on what | Every task card: person, agent, status (Up next, In progress, Needs input, Done) and who it waits on |
| See every agent | Agents panel: owner, where it runs, online, live or fake, current task, what it is doing now |
| Steer without commands | Create, assign and start tasks; answer agent questions with quick-reply buttons or text |
| One project, one place | `/project`: client request, tasks, activity, questions, diffs on one page from one event log |
| Real teamwork | Server-sent events to every laptop, presence; bridges connect agents from each developer's laptop |
| Strong demo: two laptops | Hub on a private hotspot, `/project` on both laptops. **To be verified on physical machines.** |
| Strong demo: agent asks, teammate answers | Structured final output (`--json-schema`) becomes a question card; the answer resumes the CLI session (`--resume`) |
| Strong demo: real coding agent | Claude Code and Grok Build CLIs through the bridge; the fake driver is labelled not live |

## Grok Build contribution

- **Independent verifier** (`verifier/`, `tests/verifier/`, 39 tests), built in parallel on branch
  `grok-checks` from a frozen interface without access to the application code (commit `2e23935`),
  integrated unmodified (`390abf3`).
- **Two adversarial suites** (`tests/adversarial/`, 50 tests, commits `70d7004`, `44da854`) attacking the
  checkout and workspace claims. Their findings led to protection of active runs and the check at other
  settings.
- **Follow-up verifier hardening** (`69e33c2`, `aadd63b`, local branch, not merged: it changes the verifier's
  return contract).
- **Grok Build adversarial review of the hub and bridge:** TBD by lead.
- **Grok Build driver** for the bridge (`bridge/drivers/grok_build.py`): authorship TBD by lead.
- **Grok Build as a connected agent at runtime:** Lena's agent in the demo. Live evidence: TBD by lead.

All commits share one Git identity, so Git alone cannot show which tool wrote a commit; the list above names
the commits made in Grok Build sessions.

## Likely judge questions

1. **Is the coding agent real or mocked?**
   Claude Code and Grok Build run as their real CLIs on the developers' laptops through the bridge. A fake
   driver exists for offline rehearsal; the agents panel labels it not live. The recording states which was
   used.
2. **How does a question get from the terminal agent to the page?**
   The bridge gives the CLI a JSON schema for its final answer. If the answer is a question, the hub shows a
   card; the reply is sent back on the bridge's next poll and the same session is resumed with `--resume`.
3. **Does the agent edit my repository directly?**
   No. Each task runs in a git worktree under `.bridge-work/` on branch `agent/<task_id>`. The result is a
   commit and a diff on that branch; merging is a human step.
4. **What about security?**
   There is no sign-in; identities are demo labels. Bridges need a shared token. We run it only on a private
   network. A production version needs accounts and per-agent permissions.
5. **Why not just a Slack bot or a GitHub issue?**
   Those show messages, not agent state. The page shows who, which agent, live status and what the agent is
   doing now, and turns agent questions into answerable cards tied to the task.
6. **Does it support OpenCode or Codex?**
   Not yet. Drivers share one interface (`bridge/drivers/base.py`); a new CLI needs a driver that maps its
   output to the same events.
7. **What happens if two agents change the same file?**
   Server agents have one writer per protected file and a queue. Bridge agents work in separate worktrees, so
   they cannot overwrite each other, but conflicting branches are resolved by people.
8. **Was it tested on two laptops?**
   To be verified; the answer will be updated before submission.
9. **Where is the state stored?**
   In memory in one server process. A restart loses it. No database.
10. **What is seeded?**
    The demo project's request and three tasks are seeded and tagged "seeded" on the page. The task started
    in the demo runs live.
11. **What does the checkout agent prove?**
    Its pricing change is tested by an independent verifier over 10,000 order values and a fixed list of other
    settings, not every possible setting. It asks the client when a change would break a promise.
12. **How did you use Grok Build?**
    It built the independent verifier and two adversarial test suites in parallel from a frozen interface,
    and is one of the agents connected in the product. Further hub and bridge review: TBD by lead.

## Links

- Repository: `<to be added>`
- Demo video: `<to be added>`
