# One Cent | Team update

Status of branch `workspace-upgrade` on 18 December 2026. Written for a teammate joining the code.
For installation and the feature reference see [README.md](README.md).

## 1. Product and purpose

One Cent is a shared workspace for a client and a software agency working on the client's checkout. The
client requests a change in plain language. A coding agent implements it in a restricted way, an independent
verifier tests it on 10,000 order values, the client decides the policy question the evidence raises, and the
project manager accepts a verified revision. A second agent rewords the shop's delivery texts under its own
check and acceptance step. The headline case: a customer spends €0.01 of loyalty credit,
drops below the free-delivery threshold and pays €5.99 more.

## 2. The challenge

We are entering **Imploa · Beyond the Terminal**: planning, coding and review of a client project shared
between people who do not all work in a terminal. The event asks for a real tool-calling agent at runtime and
scores the use of Grok Build as a development tool separately.

## 3. What the workspace view answers

The `/workspace` view was built around four needs:

| Need | What we built |
| --- | --- |
| Visibility: who is working on what | Task list with owner, executor and real status; live presence |
| Coordination between people and the agent | Assignment to a person or the agent; agent questions answered in the page; client decision and PM acceptance as explicit steps |
| Overlapping work | One writer per file (`shop/pricing.py`, `shop/delivery.json`), conflict card, a queue per file, "Files in work" strip |
| Traceability | Per run: request, evidence, approval, accepted hash, agent time, waiting time, calls, tokens, provider-reported cost; a task execution receipt per agent task |

## 4. Architecture

One FastAPI server on port 8000 holds all state in memory. Browsers poll it once a second.

- `app/server.py`: routes for `/client`, `/pm`, `/workspace` and their JSON APIs.
- `app/workspace.py`: tasks, presence, file claims and queue for both files, run metrics, team questions.
- `app/project.py`: run state machine, the seven agent tools, the bounded model loop, approval and acceptance,
  and the check of a passing source on a fixed list of ten settings.
- `app/content_agent.py`, `app/content_validate.py`: the content agent (own run, four tools, own model
  client, own revision counter) and its deterministic content check.
- `app/llm.py`: model adapter (xAI Responses API, `grok-4.7`).
- `app/patch.py`, `app/exprlang.py`: restricted edit of two expressions in `shop/pricing.py`; model text is
  parsed and interpreted, never executed.
- `app/verifier_adapter.py`: the only import of `verifier/`.
- `app/static/`: the three views; `receipt.js` builds the task execution receipt.
- `verifier/`: independent verifier, standard library only.

The README has a Mermaid diagram of the same structure.

## 5. Completed functionality

Committed on `workspace-upgrade` and covered by tests.

- Shared collaborative workspace on one server-side state.
- Team presence by heartbeat, and task assignment to a person, the coding agent or the content agent.
- Real Grok 4.7 tool-calling integration through a replaceable server-side adapter.
- Independent pricing verification over 10,000 subtotals, including rejection of deceptive fixes.
- Check at other settings: a source that passes is run through the unmodified verifier on a fixed list of ten
  threshold, balance and fee settings before it is verified, before acceptance and for manual fixes. A zero
  fee can no longer hide the delivery question, and a formula with the task's numbers built in is refused.
  The claim is limited to those tested settings.
- Client approval bound to request, amounts, revision, evidence and check; PM acceptance bound to the
  verified source hash.
- Content agent for `shop/delivery.json`: rewording of the five existing delivery texts, a deterministic
  check (structure, length, placeholders, no amounts, no markup; not meaning), PM acceptance bound to the run
  and candidate hash with a recheck at acceptance. The checkout shows accepted wording only and fills
  `{threshold}` and `{fee}` on the server.
- File-level conflict prevention and a queue per file. A coding task and a content task run side by side.
- Workspace design: "Files in work" strip, review block with diff and changed entries for content tasks, and
  a task execution receipt per agent task. Missing values print as "unavailable".
- Agent clarification (`ask_team`) and human responses in the page.
- Provider-reported API cost per run, labelled partial or unavailable when the provider omits it.
- Agent execution time and human waiting time, recorded separately.
- Task-specific context: the agent receives the full task description and instructions.
- Unsupported task handling: the run stops without an edit.
- Verified financial evidence: figures shown to the client come only from verifier results.
- No-change completion: when the request is already satisfied the agent says so, stages nothing and the run
  closes on the existing revision.
- Protection of active work: a new client request is saved as its own pending task and never replaces a
  running one; reset is refused while an agent task is active.

## 6. Progress and important commits

| Commit | What |
| --- | --- |
| `4b8dd6c` | Project definition, ownership and verifier contract |
| `451e31f` | Application: restricted patch engine, agent tools, client and PM views |
| `2e23935` | Independent verifier and its tests (Grok Build) |
| `7176c9d` | Live model adapter and visible agent activity |
| `390abf3`, `a8ad337` | Verifier integrated; fixture path removed from the live workflow (`main` is here) |
| `2201485`, `4d6a55b` | Workspace model and `/workspace` view |
| `5ad5b0b` | Protection of active runs, provider-reported cost, agent decides when to ask the team |
| `0a53284` | Full task handed to the model, verified-only figures, no-change runs close without a revision |
| `da52759` | Over-strict checks rejected, explicit "no edit needed" statement recorded separately |
| `2076553` | A passing source is checked at other thresholds, balances and fees |
| `0b1402c`, `07d855d` | Grok Build's adversarial checkout suite and workspace validation suite merged |
| `3b50f08`, `509600b` | Six adversarial tests updated to the fixed behaviour |
| `fee974f` | Content agent merged (`content-agent` `7521bce`) |
| `a26ca34` | Workspace design merged (`workspace-design` `2c4e728`) |
| `34d7144`, `a89f359` | Content agent wired into the workspace, server and checkout preview; two-agent tests |

### Test results

Run on `workspace-upgrade` at `a89f359`, Python 3.13, Windows, each suite on its own:

| Suite | Result |
| --- | --- |
| `tests/app` | 137 passed |
| `tests/verifier` | 39 passed |
| `tests/content` | 56 passed |
| `tests/adversarial` | 50 passed |
| `tests/ui` | 11 passed |
| Total | 293 passed |

None of these calls a live model. `tests/app/test_two_lanes.py` runs both agent loops in real background
threads with both model calls open at the same time; the models are scripted doubles.

### Live execution evidence

Live runs with `grok-4.7` and the production verifier, as shown by the workspace's run metrics. Live runs are
not stored in the repository and vary between sessions.

| | Task A | Task B | Run at 15:08 |
| --- | --- | --- | --- |
| Model calls | 10 | 5 | 8 |
| Agent execution time | 183 s | 39 s | 123.5 s |
| Provider-reported API cost | $0.2808 | $0.0416 | $0.158 |
| Outcome | Accepted as revision 2 | Agent recognised the requested change was already satisfied, staged zero edits, revision 2 retained | Reached the client decision |

Task A and B were two consecutive runs on `da52759`. The 15:08 run was made by the lead session on the
build with the check at other settings. All three are checkout runs.

One live run of both agents at once was made on 18 December 2026 at 15:13 on commit `34d7144` (model
`grok-4.7`, production verifier, a separate runtime folder on port 8030):

| | Content task T-1 | Checkout task T-2 |
| --- | --- | --- |
| Run | `crun_1c7c42421e` | `run_9db8493d13` |
| File | `shop/delivery.json` | `shop/pricing.py` |
| Started | 15:13:32 | 15:13:32 |
| Model calls · tool calls | 4 · 4 | 11 · 11 |
| Agent execution time | 5.7 s | 126.9 s |
| Provider-reported API cost | $0.0175 | $0.2574 |
| Outcome | Accepted as delivery wording revision 2 | Client decision, repair, accepted as revision 2 |

Both tasks were started in the same second and each held its own file at the same time (writers:
`shop/pricing.py` and `shop/delivery.json`). The wording agent finished after 5.7 s of agent time while the
checkout agent was still working, and the wording change was accepted while the pricing decision was still
pending. These figures were read from the workspace's run metrics by the session that made the run. No
trace file of the run is committed, and the screenshots do not show two model calls open at the same
instant. A third task (T-3, also on
`shop/delivery.json`) was refused with a file conflict while T-1 held the file. The checkout preview kept
the original banner until the project manager accepted; a developer's attempt to accept was refused, and a
second acceptance was refused. After both acceptances the same preview shows the new banner ("Enjoy free
delivery on every order of €60.00 or more — our treat.") and charges €59.99 for a €60.00 basket with €0.01
credit. Screenshots: `docs/evidence/live-2026-12-18/`. This is one run, not a reliability figure.

## 7. Running it locally

```powershell
git clone <repository URL>
cd one-cent
git switch workspace-upgrade
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env      # optional, for live runs: add XAI_API_KEY=<your key>; never commit this file
python -m app.probe              # optional, needs the key
python -m uvicorn app.server:app --port 8000
```

Without a key the server still starts and all three pages open; starting an agent task is refused with a
clear message. `python -m uvicorn tests.ui.preview_server:app --port 8001` shows populated workspace screens
from labelled fixture data at http://localhost:8001/workspace.

## 8. Testing

```powershell
python -m unittest discover -s tests/app -p "test_*.py"
python -m unittest discover -s tests/verifier -p "test_*.py"
python -m unittest discover -s tests/content -p "test_*.py"
python -m unittest discover -s tests/adversarial -p "test_*.py"
python -m unittest discover -s tests/ui -p "test_*.py"
```

No suite needs a key or network. The models are scripted doubles; the verifier and the content check are the
real ones. `tests/ui` works on labelled fixture states and needs `node` for one test (skipped without it).

## 9. Demonstrating the workflow

1. Open `/workspace?as=maya` and `/client`.
2. Client sends the default request. It appears as a task.
3. Maya assigns it to the coding agent. The agent finds 1 failing subtotal of 10,000 (€60.00 → €65.99).
4. Client answers "Keep free delivery". The agent repairs the source and the checks pass.
5. Maya accepts in `/pm`. The task shows revision, time and cost.
6. Start a second coding task during a run to show the conflict card and queue.
7. Create a content task ("Make the free delivery banner sound friendlier") and start it while a coding task
   is active. Both files appear under "Files in work". Maya opens the task, reads the diff and accepts; the
   banner in the `/client` checkout changes only then.
8. Send the same request again to show a no-change completion, or a request about confirmation language to
   show an unsupported task.

## 10. Limitations and outstanding work

- Synthetic shop; one project; two writable files (`shop/pricing.py`, `shop/delivery.json`); two editable
  pricing expressions; five existing delivery texts that can be reworded but not added or removed.
- State is in memory. No sign-in; roles are labels.
- Conflict prevention is per file, not semantic.
- A source is verified at the task's settings and on a fixed list of ten settings (skipping the task's own;
  nine for the default task), not at every possible one.
- Grok Build's follow-up work (commits `69e33c2` and `aadd63b`, on a local branch `grok-verifier-hardening`,
  not in this repository) moves the check at other settings into the verifier itself. It is not merged in
  this build because it changes the verifier's return contract.
- The content check covers structure and rules. A person judges whether the meaning is kept.

Not done or not confirmed:

| Work | State |
| --- | --- |
| Live run of the content agent | Done once (section 6). |
| Live run of both agents at the same time | Done once (section 6). Otherwise covered by tests with scripted models in threads. |
| Test on two physical laptops | Not done. Procedure in the README. |
| Publishing | `workspace-upgrade` is pushed to GitHub and is the repository's default branch. `main` is not pushed. |

## 11. Parallel development and file ownership

Work is split by files so that sessions do not overwrite each other. The agreement is in `PARALLEL.md`.

| Area | Owner |
| --- | --- |
| `app/`, `shop/`, `tests/app/`, `tests/content/`, `tests/ui/`, README, dependency files | Claude Code sessions (application, content agent, design, integration) |
| `verifier/`, `tests/verifier/` | Grok Build. The application never edits these. |
| `tests/adversarial/`, `docs/engineering/` | Grok Build's independent suites and notes. Updated by the lead only where a fixed defect changed the expected behaviour. |
| `verify(quote, compare, *, threshold, balance, fee)` | Frozen interface. Changed only by agreement of both sides. |

Rules we follow: one branch per line of work, no force pushes, nothing merged into `main` without the
lead's explicit go-ahead, no secrets or `.env` files in Git. When several sessions share one working tree,
each stages its own files by explicit path; no `commit -a`, `add -A`, stash, reset or checkout.

## 12. What you can safely work on next

- Run the demonstration end to end with a key, including a content task, and note what a first-time viewer
  finds unclear.
- Run a coding task and a content task at the same time with live models and record what the workspace shows.
- Run the two-laptop procedure and record what happens.
- Review this document and the README against the running app and report mismatches.
- Draft the two-minute recording script and the submission text from what the app actually shows.
- Add application tests for behaviour you find untested, in a new file under `tests/app/`.

Please coordinate before editing `app/project.py`, `app/workspace.py`, `app/server.py`, `app/static/` or
anything under `verifier/`.
