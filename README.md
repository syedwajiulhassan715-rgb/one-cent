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

> **Status: pre-integration.** This branch holds the application. The independent verifier is built
> separately on branch `grok-checks` and is not merged yet. Until it is, the server refuses to start an
> agent run. No live model run has been made from this branch yet, because no model key was available
> while building. Everything under "Tests" is mocked and says so.

## Quickstart

```
python -m pip install -r requirements.txt
copy .env.example .env        # then put XAI_API_KEY in .env
python -m app.probe           # one genuine tool call, confirms key and model ID
python -m uvicorn app.server:app --port 8000
```

Open http://localhost:8000/client and http://localhost:8000/pm in two windows. Both roles are demo
identities on one server-side revision. "Reset preview" restores the shop baseline.

## What is real and what is not

- **Live**: a run is live only when the header shows `Model: live · …` and `Verifier: independent ·
  production`, and the first screen says "Live run".
- **Mocked**: the test suite uses a scripted model double and a small fixture verifier in `tests/app/`.
  Neither is ever used by the server in normal operation.
- **Development fixture**: `ONE_CENT_DEV_FIXTURE=1` loads the fixture verifier only when the production
  one is absent. The UI labels it in red and approval and acceptance stay blocked. This switch is removed
  at integration.
- **No fallback**: without a key or verifier the app shows why it cannot run. It never replays a scripted
  run as if it were AI.

## Supported scope

- Synthetic shop, integer cents, one flat delivery fee, subtotals €0.01 to €100.00 per run.
- The agent may replace the right-hand side of two lines in `shop/pricing.py`: `credit` and
  `delivery_basis`. The second is locked until the client approves a delivery policy change.
- Expressions: known variable names, integer literals, `+`, `-`, `min`, `max`. Checks: one comparison
  over `before.*` and `after.*`. Model text is parsed, validated and interpreted (`app/exprlang.py`).
  It is never passed to `eval`, `exec` or a shell.
- The staged file is re-read from disk. The diff, the verifier callback and the preview come from that
  same text and hash.
- Limits: ten tool calls per phase, one retry per phase, a visible model timeout.

## Human decisions

- Only the client view can answer "Should customers keep free delivery when loyalty credit takes their
  goods below the threshold?" The approval is bound to the request, amounts, revision, evidence and
  frozen check. Changing any input voids it.
- Only the project-team view can accept, and only the verified hash. The server rechecks the staged file
  first. A second click changes nothing.

## Tests

```
python -m unittest discover -s tests/app -p "test_*.py"
```

33 application tests, all mocked: language and patch boundaries, parity between the interpreter and the
real Python file, the failing €65.99 receipt, approval and repair, stale approval and acceptance, repeat
clicks, role enforcement across two clients, hold, rejected fake fixes, the €75.37 / €2.43 case (243
increases, repaired bill €72.94), the €6.00 tie, unsupported requests, model timeout and the tool cap.

The verifier has its own suite under `tests/verifier/` on `grok-checks`.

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

Application, UI, agent tools and integration: Claude Code. Independent verifier and its tests: Grok Build
on `grok-checks` (details are added here after integration, from its actual commits).
