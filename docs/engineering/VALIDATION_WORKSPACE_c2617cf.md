# Independent validation — workspace baseline

Validation of the collaborative workspace on commit `c2617cf`. The application and the protected verifier were not modified. The model in these tests is the scripted double (`live` is false, `recording_path` is none, `background` is false). No live API was called.

## What was tested

Executable checks against `Workspace`, the HTTP role routes, `Project` run state, and `verifier.verify`.

| Claim | Result on c2617cf |
| --- | --- |
| 1. Two coding tasks cannot hold `shop/pricing.py` at once | Supported. A second start raises conflict 409 and leaves the first run in place. Four simultaneous starts produce one writer. A human task takes no reservation. |
| 2. A queued task cannot overwrite an accepted revision from stale source | Supported. After revision 2, a write with `base_revision` 1 returns "Stale base revision. The current revision is 2." The accepted file is unchanged. The staged candidate still has `delivery_basis = subtotal` and `credit = min(balance, subtotal)` from that revision. Accepting the new candidate moves the shop to revision 3 without restoring `delivery_basis = subtotal - credit`. |
| 3. Queued work is revalidated before it runs | Supported. The queue log says the task was revalidated against revision 2 and "was 1 when queued". A cancel that frees the file at revision 1 logs "unchanged since it was queued". The launched run's `base_revision` and `base_hash` match the accepted revision. |
| 4. Repeated start, retry, and accept do not duplicate | Supported. A second start while the run holds the file is 409, with the same run id, the same `model_calls`, and no extra scripted step. One retry adds one run id. A second `Project.accept`, and a second `POST /api/pm/accept`, are 409. Revision stays 2 and history stays one entry. Enqueue twice leaves a queue of one. |
| 5. Cancel, failure, and retry release reservations | Supported. A timed-out run leaves `writers` empty, including after a second failure. Cancel clears the reservation and does not change accepted `credit = 0`. A queued successor then holds the file as a live run; cancelling that successor leaves `writers` empty. Revision stays 1. |
| 6. A developer cannot approve a client decision | Supported on the HTTP gate. `POST /api/client/decision` with role `developer`, `pm`, or an empty role returns 403. The run stays `awaiting_decision` and `approval` stays empty. Role `client` records "Keep free delivery". |
| 7. A client cannot accept a source revision | Supported on the HTTP gate. `POST /api/pm/accept` with role `client`, `developer`, or an empty role returns 403. A mismatched hash returns 409 and leaves revision 1. One PM accept reaches revision 2. |
| 8. Questions stay with their task and run | Supported. The open question id on the task matches the run, and the run's `task_id` is that task. Answering the other task, a wrong question id, or answering as the client is 409 or 403. The stored answer keeps the question id and text. A second answer does not add a model call or a second answer. After a client request replaces the run, the old question cannot be answered. |
| 9. A new client request cannot destroy active work | Not supported. See the defect below. The two tests pass because they lock this behavior in. |
| 10. Presence expires after disconnect | Supported with the workspace clock and an 8 second TTL. Age equal to 8 seconds stays online. Age 8.01 seconds drops the session. One fresh session keeps the member after the other expires. `leave` drops the last session immediately. An unknown member is 403. Nobody is online without a heartbeat. |
| 11. Agent time and human waiting are distinct | Supported on an injected clock. Two scripted calls of 2.5 seconds give `model_seconds` 5.0, `active_seconds` 5.0, and `tool_calls` 2. A further 40 seconds while the run waits on the team gives `waiting_team_seconds` 40.0. `waiting_client_seconds` and `waiting_pm_seconds` stay 0. |
| 12. The verifier rejects misleading repairs | Supported when the violation is inside that call. Disabled credit: 0 increases, 10000 credit failures, `passed` false. Always-free delivery: 0 increases, delivery failures, `passed` false. A repair that is correct only for subtotal 6000 and balance 1: `passed` false, with credit failures and control failures. A quote that raises the amount due still fails when `compare` always returns true (`increases` > 0, `comparison_failures` 0). The goods-before-credit policy passes at threshold 6000, balance 1, fee 600. `balance=True` raises `ValueError`. |

## Commits

Tested tree: `c2617cf66693eb03469203d9e80496a33371aa0d` (`Neutral hero until real evidence, refused actions kept in history, workspace docs`).

Branch under test: `grok-workspace-validation`, created from that commit. The workspace implementation is in this commit (`app/workspace.py`, `app/server.py`, `app/project.py`, `tests/app/test_workspace.py`, and the static workspace files).

The protected verifier exercised by claim 12 is the one added in `2e23935` and integrated in `390abf3`. It is unchanged in this tree.

Not tested: `5ad5b0b`, `21d1f51`, `0a53284`, and any later tip on the other worktrees. Those worktrees were not switched or edited. `5ad5b0b` is titled as protection for active runs. This note does not treat that as done.

## Commands and results

From `D:\ONE_CENT\one-cent-grok`:

```
python -m unittest discover -s tests/adversarial -p "test_*.py"
python -m unittest discover -s tests/verifier -p "test_*.py"
```

Final adversarial run: 20 tests, OK, 1.302 seconds. TestClient prints a Starlette warning about `httpx`. The suite result is OK.

Existing verifier suite on the same commit, unmodified: 39 tests, OK, 2.547 seconds. Those 39 are not part of the 20.

A green adversarial run does not mean claim 9 holds. `test_new_client_request_discards_the_active_run` and `test_queued_task_replaces_the_new_client_request_in_the_same_call` pass by asserting the loss.

## Defect

Severity: high. Claim 9, commit `c2617cf`.

`POST /api/client/request` returns 200 while an unaccepted run is current. `Project.submit_request` replaces any run whose status is not `accepted`, deletes the staged file, and records "Run {id} was replaced by a new request. Its approvals are void."

Observed when a coding task was paused with a staged candidate and an open question:

- The response `run_id` is a new run. The old run id is no longer current.
- `shop/pricing.py` in the workspace staged directory is gone. Accepted revision stays 1. Accepted `credit` stays `0`.
- The old task becomes `needs_input`, waiting on `retry`, `run_status` `replaced`.
- Blocker text: "Its run was replaced by a newer request. Start it again when the file is free."
- The task log contains "a new client request replaced the run of {task}" and "{task} lost its run to a newer request".
- The file reservation is released. Answering the old question returns 409.
- A new task with `origin` `client` points at the returned run and is `up_next`.

Observed when a second coding task was already queued behind the active one:

- The same POST still returns 200.
- Before the handler returns, queue processing starts the queued task. That start calls `submit_request` again.
- The returned `run_id` is not `project.run["id"]` after the call.
- The surviving run belongs to the queued task. Its request text is the queued task's request, not the sentence just posted.
- The new client task is also `replaced` / `needs_input` / `retry`, and its log says it lost its run.
- The reservation is held by the queued task. Accepted revision and accepted hash stay as they were.
- The queued task's question can be answered on that task. The same question id is rejected on the holder and on the client task.

The loss is written into the task log and the server notice. It is still a destroyed active run: the client call succeeds, the staged candidate is gone, and a queued task can discard the new request inside that call.

The accepted shop file was not reverted in either case. Preserving an already accepted revision is separate from keeping the in-flight run.

## What has to be fixed before recording

Do not record claim 9 as satisfied on `c2617cf`.

Before recording it, a new client request must leave an unaccepted active run, its staged candidate, its open question, and its file reservation in place. The `run_id` in the HTTP response must still be the current run when the response is sent. A queued task must not start by replacing that new run inside the same call.

Claims 1–8, 10, and 11 can be recorded from the tests above, with the limitations in the next section. Claim 12 can be recorded for violations inside a single `verify` call, not as proof for every fee and every balance.

The two characterization tests should stay pinned to the behavior they measured. When the production path changes, they should fail until a new validation updates them.

## Limitations

- Roles are demo headers on the HTTP routes. `Project.decide` and `Project.accept` do not take a role. The tests show the routes refuse the wrong header. They do not show an authenticated account.
- File coordination is one protected path, `shop/pricing.py`. The workspace states that it does not judge whether two changes agree in meaning. That scope was not treated as a defect.
- Claim 11 uses an injected `time.time` and the scripted double. The numbers show the split between `model_seconds`, `active_seconds`, and `waiting_team_seconds`. They are not a live provider measurement. Client and PM waiting use the same clock buckets and were not given a separate pause in this run.
- One `verify` call scans subtotals 1 through 10000 at one threshold, one balance, and one fee, plus control balances whose largest is 500. `delivery_basis = subtotal + fee - 600` passes at fee 600 and fails at fee 490 (delivery failures, `passed` false). `credit = min(balance, subtotal, 500)` passes at balance 1 and fails at balance 600 (credit failures, `passed` false). A pass at the one-cent settings does not cover those other inputs. Acceptance still rechecks the candidate once, at the run's own settings.
- Integer cents only. The tests do not invent a business-cost or latency figure beyond the fields the trace returns.
- No browser session was driven. HTTP coverage is FastAPI's TestClient on the real routes.
- The first test run failed on import order and on an incorrect expectation that the first accepted repair would leave `credit = 0`. The repair keeps the investigated credit expression. The tests were corrected. Production code was not.

## What Grok Build contributed

Grok Build ran this validation as an independent pass: read the workspace and run interfaces, wrote the tests under `tests/adversarial/` and this note, and executed them on `c2617cf` without editing the app, the verifier, or the other worktrees.

Claim 12 calls the protected verifier added in `2e23935` and integrated in `390abf3`. The unmodified `tests/verifier` suite still passes on this commit (39 tests).

The suite distinguishes a supported mechanism from a green board. Twenty tests pass, and those results support claims 1–8, 10, 11, and the in-call half of claim 12. Claim 9 is a high, reproducible defect at the reviewed commit.
