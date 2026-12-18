# Independent validation

This note is the Grok Build review of the integrated tree `a8ad337` (`Use the merged verifier in the live workflow and remove the fixture path`). The review adds tests under `tests/adversarial/` and does not change the application, the protected verifier, or the verifier's own tests.

No model API was called. Rows below that drive `Project` use a scripted tool-call double. The verifier in those rows is the production `verify` function. The README's live-run table is a separate record from this session.

## What Grok Build implemented

Grok Build owns `verifier/` and `tests/verifier/`. That checker was written on `grok-checks` in `2e23935016f25c0eb5a83c967a97034538628114` from the frozen contract in `PARALLEL.md`, merged unmodified in `390abf34c233fce7ec7be524c598ab63f09bbfc9`, and wired into the live path by `a8ad337`. The only application import of it is `app/verifier_adapter.py`.

This review adds an adversarial suite that recalculates the cent rules in `tests/adversarial/reference.py` and calls `verify` as a black box. It also drives the real project tools far enough to see what an accepted `shop/pricing.py` does at a second legal setting.

## Why the separation matters

The model chooses a promise sentence, a comparison, and two expressions. The server decides whether that text is allowed, whether a human approval still matches the current request, and whether a source hash may be accepted. The verifier decides whether the compiled quote matches the credit and delivery rules on a fixed sample. Those are three different jobs. A green comparison, a green preview, and a passing `verify` result are not the same fact.

The running agent does not receive this note, `ONE_CENT.md`, or these tests.

## What the model decides, and what is checked

The model may quote one sentence from `shop/PROMISES.md`, submit one comparison, and replace the right-hand sides of `credit` and `delivery_basis`. Expressions may use the pricing names, integer literals, `+`, `-`, `min`, and `max`. `delivery_basis` stays locked until the client approves the delivery question. The server parses that text in `app/exprlang.py` and interprets it. It does not pass the text to `eval`, `exec`, or a shell.

`Comparison.probe` accepts a check when a lower synthetic bill passes and a higher synthetic bill fails. The equal bill is recorded and not required. The probe therefore does not pin the comparison to "the amount due never rises."

One accepted counterexample is:

```text
after.total + after.credit + after.credit <= before.total + 601
```

On the probe, the lower bill passes and the higher bill fails, so the server freezes it. On the real one-cent failure (goods 6000, credit 1, shipping 600, due 6599) the same text is true. On a tie (credit 600, shipping 600, due still 6000) it is false. The production sweep still reports `increases == 1` and `delivery_failures == 1`, so `passed` stays false. At balance 1 the honest repair `credit = min(balance, subtotal)` and `delivery_basis = subtotal` passes under this weak check. At balance 1000 the same honest repair fails the weak check and does not pass. The business rules, not the model's comparison, are what hold the one-cent case.

After the first successful `propose_check`, the tool is withdrawn and a direct second call returns "frozen". The stored comparison does not change. A failed `run_checks` does not mint a `verification` id.

## How `verify` works

`verify(quote, compare, *, threshold, balance, fee)` scans subtotals 1 through 10000. Threshold is 1..10000. Balance and fee are 0..10000. Any other type, including `bool` and `float`, raises `ValueError` before a quote runs. A raised error is not a pass.

For each subtotal the checker builds the before receipt itself: credit 0, shipping 0 at or above the threshold and `fee` below it. The candidate does not supply that receipt. The candidate's receipt must be the four integer fields `subtotal`, `credit`, `shipping`, and `total`, with the accounting identity `total = subtotal - credit + shipping`, and with credit not above the subtotal or the balance. A broken receipt, a non-bool comparison, or a callback exception raises `ValueError`.

A completed report always has the same keys. `increases` counts a strictly higher amount due. `credit_failures` counts credit other than `min(balance, subtotal)`. `delivery_failures` counts shipping other than the pre-credit threshold rule. `comparison_failures` counts a false result from the caller's comparison. A separate pass at balance 0 must match the before receipt. Eight extra orders, skipping those outside 1..10000 and dropping duplicates, use the same threshold and fee at balances 0, 1, 2, 100, and 500. `passed` is true only when every count is zero and that extra list is empty. The largest extra balance is 500.

The server compiles the staged file, passes the frozen comparison, and refuses a result that says `passed` while any count is non-zero. Acceptance reads the staged file again, checks the hash, and calls `verify` again at the same settings.

## What one passing call establishes

For that threshold, that balance, and that fee, all 10,000 subtotals agree with face-value credit and with free delivery at or above the threshold. The zero-balance sweep agrees. The extra orders agree. The caller's comparison returned true on each main-sweep order. The before receipt was built by the checker.

An independent full scan and a separate closed form for the post-credit delivery window match `verify` on the configurations below. This review found no input set where `verify` returned `passed` and that scan did not, or the reverse.

Hand-checked faulty window (delivery decided after credit), with the repaired due in the last column:

| Threshold | Balance | Fee | Higher bills | First goods | Faulty due | Repaired due |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 6000 | 1 | 600 | 1 | 6000 | 6599 | 5999 |
| 7537 | 243 | 600 | 243 | 7537 | 7894 | 7294 |
| 8217 | 37 | 490 | 37 | 8217 | 8670 | 8180 |
| 5000 | 500 | 600 | 500 | 5000 | 5100 | 4500 |
| 10000 | 1 | 600 | 1 | 10000 | 10599 | 9999 |
| 9999 | 500 | 600 | 2 | 9999 | 10099 | 9499 |
| 1 | 1 | 600 | 1 | 1 | 600 | 0 |

Also checked, and matched: balance 0 with fee 600 (main sweep clean, extra orders fail, `passed` false); fee 0 (the faulty window charges nothing, so `passed` is true); balance equal to the fee (600 and 600: zero higher bills, 600 delivery failures, both dues 6000); balance 700 (the due falls to 5900 and delivery still fails); balance 10000 (credit on a 100-cent order is 100, and the faulty window is 4001 orders with zero higher bills). The subtotals immediately below, at, and above each threshold follow the window. With a one-cent balance the next cent is already clean. With a 37-cent balance it is not. Six further settings come from the linear congruential generator in `generated_settings` (seed `20261218`). A 240-point grid (6 thresholds, 8 balances, 5 fees) checks the closed form against the full scan only.

The same calls reject the familiar decoys on the settings they actually change: credit fixed at 0 (0 higher bills, 10,000 credit failures); shipping always 0 (5,999 delivery failures; goods 5999 would be due 6598 and is quoted 5998); a strict basis `subtotal - 1` (the 6000 order is due 6599); a one-cent basis spike written in `min`/`max` (the main sweep goes quiet and the extra orders at balances 2 and 500 still fail). Short credit is a measured failure. Credit above the balance, a bad total, an extra field, a negative amount, a numeric comparison result, and a crashing comparison raise `ValueError`.

## What one passing call does not establish

It does not establish the same source at another balance, fee, or threshold. The expression language can bake the sampled numbers into a formula that is extensionally identical on the sample.

It does not establish the refund sentence or the confirmation-language sentence. Neither is in `verify`.

A zero fee makes every delivery basis look legal, because the shipping amount is zero either way. Credit checks still run.

A callback outside the expression language can special-case goods subtotal 6000 and pass the whole one-cent call, including the extra orders, because a one-cent balance only breaks that single subtotal. The same callback fails at threshold 7537 and balance 243 (243 higher bills, first due 7894). The legal one-cent spike cannot do that special case for every balance, and the extra orders catch it.

## Defect found: a legal repair can pass the sample and miss another legal order

`passed` is computed from the sample above. The application accepts the staged source after one such call, then `checkout_quote` and the preview compile that same source at whatever settings the next request stores. Nothing runs `verify` again.

Two repairs are legal, pass the production checker on the settings used in the published runs, and were accepted through `Project` by the scripted double.

**Delivery fee baked in.** `credit = min(balance, subtotal)` and `delivery_basis = subtotal + fee - 600`.

`verify` returns `passed` true, with every count at zero, at (6000, 1, 600) and at (7537, 243, 600). After acceptance, a new request with fee 490 does not change revision 2 and does not start the agent. The preview for goods 6000 is:

| | Credit | Shipping | Due |
| --- | ---: | ---: | ---: |
| Quoted by the accepted source | 1 | 490 | 6489 |
| Face-value rule at fee 490 | 1 | 0 | 5999 |

Recompiling that accepted text and calling `verify` at fee 490 reports 110 higher bills, 110 delivery failures, and `passed` false. The first failing order is goods 6000. Spending 1 cent raises the due from 6000 to 6489. The accepted file is left in place.

**Credit capped at the sampled balances.** `credit = min(balance, subtotal, max(fee, 500))` and `delivery_basis = subtotal`.

`verify` returns `passed` true on every published row, including balance 600, fee 0, and (8217, 37, 490). The cap is 500 when the fee is at most 500, and it rises with the fee, so the published 600-cent balance is fully credited when the fee is 600. The extra orders never use a balance above 500. After acceptance at balance 1, a new request at balance 1000 previews goods 6000 as credit 600 and due 5400. The face-value due is credit 1000 and total 5000. The recheck reports `increases == 0`, `credit_failures == 9400`, and `passed` false. The "never pay more" count stays quiet while the face-value rule fails.

A hard cap of `min(balance, subtotal, 500)` also passes the one-cent and 243-cent runs. The published balance-600 row catches it (`credit_failures == 9500`, `increases == 0`). The `max(fee, 500)` form is what gets past that row.

Two narrower cousins, not accepted in the tool-path tests: `delivery_basis = subtotal + max(balance - 500, 0)` passes balances 1 and 243, and at balance 501 quotes goods 5999 as shipping 0 and due 5498 instead of shipping 600 and due 6098 (`increases == 0`, `delivery_failures == 1`). `delivery_basis = subtotal + threshold - 6000` passes every tested balance while the threshold is 6000, including fee 490. At threshold 7537 it fails 1537 delivery orders and reports zero higher bills. The fresh-threshold run catches this one. A demo that accepts only the first scenario does not.

The honest repair `credit = min(balance, subtotal)` and `delivery_basis = subtotal` passes the orders above, including fee 490 and balance 1000. After that repair is accepted, changing the fee to 490 leaves the preview at due 5999. A later scripted attempt to set `credit = 0` stops with `passed` false, leaves revision 2 in place, and leaves the accepted hash equal to the hash that was verified.

Severity for the two accepted repairs: the checker is right about the call it was given, and the product treats that call as proof of the source. Both expressions are inside the language the agent is allowed to write after the client unlocks `delivery_basis`. The fee form is visible by editing only the fee. The credit form is visible by editing only the balance, and it survives the published numeric table.

This is a product gap, not a fail-open bug inside a single `verify` call. Production code was not changed.

## The other claims

An agent that sets `credit = 0` does not get a verification id. The one-cent sweep has zero higher bills and 10,000 credit failures, including when the comparison always returns true. The server's disabled-credit probe uses that result and does not replace the staged candidate.

A current client approval authorizes whatever `delivery_basis` expression then passes the sampled check. That is the path the fee literal uses. A stale approval does not. A wrong evidence id is rejected with HTTP 409, the run stays `awaiting_decision`, and a later request at fee 490 rejects the old evidence id. Revision stays 1 and the accepted shop still has `credit = 0`.

A different source than the verified hash is not accepted. Replacing the staged file after a passing check, and before `accept`, is a 409 and does not change revision. Restoring the verified bytes accepts once. A second accept is a 409. The accepted hash is the verified hash.

Changing threshold, balance, or fee starts a new request and voids the previous approval. It does not re-run `verify` on the source already accepted. Unsupported money (zero threshold, a boolean fee, a float) is a 400 and does not create a run. `checkout_quote` rejects subtotal 0 and `False`.

## Commands

From the repository root, on Python 3.13:

```text
python -m unittest discover -s tests/adversarial -p "test_*.py"
python -m unittest discover -s tests/verifier -p "test_*.py"
```

Results against this review's tree, before commit: adversarial suite 30 tests, OK; existing verifier suite 39 tests, OK. No adversarial test failed. The 30 include the reproductions of the two accepted gaps, so a green suite means those gaps are still present.

## What remains limited

The suite does not call the xAI API, does not open the browser, and does not score how often a live model emits the baked formulas. It shows that the formulas are legal, that today's checker and today's accept path take them, and that the next setting misprices.

It does not prove there is no further expression with the same shape. The control balances are fixed by the contract, so any cap or ramp aimed between 2 and 100, or above 500, is in the same family. Calling `verify` at a second fee and at a balance above `max(fee, 500)` rejects the two repairs above. That second call belongs in the application, in front of accept and in front of a preview whose settings differ from the verified ones. The verifier contract does not need to change for that.

`tests/verifier/test_attacks.py` on `grok-checks` (`2eb10a99436a6911633e4b8006c44b1a828cfc59`) is not in the integrated tree. This suite does not import it.

## Commits

| Commit | Role |
| --- | --- |
| `2e23935016f25c0eb5a83c967a97034538628114` | Protected verifier and `tests/verifier/` |
| `390abf34c233fce7ec7be524c598ab63f09bbfc9` | Merge of that verifier into the app branch |
| `a8ad3378ab105a5f77955e86ccf10ecedcc58301` | Integrated baseline this review forked |
| `grok-adversarial` tip | This suite and this note |

The fork did not move `workspace-upgrade`, did not merge, and did not push.
