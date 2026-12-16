# AutomationBench retest with Qwen reasoning retained

**`deliberatekeep` led this comparison.** See the [later discussion
lookup study](workflow-evidence.md) for the current recommendation.
Deliberate led in both repeats on
30 previously seen public tasks. Reconcile edged ahead on partial credit but passed
three fewer attempts. Catalog reduced token use by 21.5% and inference
cost by 9.9%, yet passed seven fewer attempts. Deliberate also had the
lowest recorded inference cost per full pass.

| Policy | Passes per repeat | Full passes | Partial credit | Tokens | Inference cost | Cost per pass |
|---|---:|---:|---:|---:|---:|---:|
| `deliberatekeep` | 23, 24 | 47/60 (78.3%) | 94.34% | 26.03M | $0.812 | $0.0173 |
| `reconcilekeep` | 21, 23 | 44/60 (73.3%) | 94.65% | 25.96M | $0.823 | $0.0187 |
| `catalogkeep` | 19, 21 | 40/60 (66.7%) | 93.50% | 20.43M | $0.731 | $0.0183 |

The [paired results](wkcomparison.json) compare each challenger to
`deliberatekeep`. A full pass requires every scored check to pass.
Partial credit averages the share of checks passed per attempt. Differences
are in percentage points with 95% intervals.
Wins, ties and losses count tasks after averaging the two attempts.

| Challenger | Full passes | Wins / ties / losses | Partial credit | Wins / ties / losses |
|---|---:|---:|---:|---:|
| Reconcile | −5.0 (−15.0 to +5.0) | 3 / 21 / 6 | +0.31 (−3.19 to +3.82) | 6 / 18 / 6 |
| Catalog | −11.7 (−21.7 to −1.7) | 1 / 22 / 7 | −0.84 (−3.91 to +2.19) | 4 / 18 / 8 |

## What changed

* Reconcile gained a full pass each on offer approvals, design approvals
  and conditional vendor onboarding. It lost a pass on six tasks, including
  product announcements and vendor compliance. Failures of Gmail label and
  value checks affected ten attempts versus six for Deliberate. Its overall
  token use fell 0.3% while cost rose 1.4%.
* Catalog cut endpoint discovery output from 4.42M to 2.17M characters
  including schema lookups. It used `api_schema` 92 times in 54 attempts.
  One request used an unknown ID. The other 91 returned full schemas.
  Model calls rose from 1,040 to 1,155. Catalog gained one pass on overdue
  accounts but lost both passes on targeted outreach. Both outreach runs
  resolved the requested schema and still missed Slack and Gmail field
  checks.

## Where all three struggled

Two HR workflows failed all six attempts. In goal setting, each attempt
submitted two spreadsheet rows. Every attempt missed one required row
check and one exclusion check. In interview coordination, each made six
calendar event POSTs. All missed event count, event exclusion, recipient
and message checks. No calendar POST or spreadsheet write in these two
workflows returned a detected tool error. A useful next experiment would
check the proposed set of records and recipients against source evidence
before any bulk change. These traces alone cannot establish the cause.

## Reasoning and limits

The [trace audit](../cloud/workflow_round_traces.py) found **zero length
stops** across 3,252 model calls. Each policy had 60 replies without tool
calls, all final submissions. No task incurred a reasoning-only cutoff
or triggered the recovery prompt. All 180 attempts submitted within the
limits. None spent the entire episode making only GET or HEAD requests.
One [deal review attempt](wk2c.json) by Deliberate made 91 reads before
its first other HTTP method on turn 38. It passed on turn 42.

Every episode reused earlier reasoning. Of 3,072 follow-up requests, 3,062
sent prior reasoning. The other ten followed replies reporting zero
reasoning tokens. All 2,777 completed replies with positive reasoning
tokens and a subsequent request increased the recorded character count.
The audit found no saved reasoning fields in messages.

## What we tested

All three policies used the same [keep implementation](../src/minikwe/agent.py).
It reattaches reasoning from completed assistant turns to later requests
within the same episode. The text stays in memory. The saved usage record
counts characters sent on each call. Reasoning from an interrupted turn
is discarded. If a length stop leaves no tool call and another turn is
available, the agent prompts itself for a smaller step.

* `deliberatekeep` is the incumbent. It uses the native simulated APIs.
* `reconcilekeep` adds [instructions](../src/minikwe/workflow_round.py)
  to check each record's exceptions, exact labels, recipients and permitted
  content before submitting changes.
* `catalogkeep` uses [shorter listings](../src/minikwe/workflow.py). It
  shows full schemas for the first two endpoint matches and provides
  `api_schema` for inspecting other hits.

## Protocol

This is a retest on all 30 previously seen public AutomationBench 1.5.0.1
tasks. Each agent ran twice on each task, using a single archived source
revision and one private Hugging Face bucket. All actions were simulated.
The agents used `Qwen/Qwen4-35B-A3B:deepinfra` via HF Inference Providers
with low reasoning effort, temperature 1.0, top-p 0.95 and top-k 20. The
agent could generate up to 16,384 tokens per call, with at most 50 turns.
The agent checked the $0.25 cost limit and 1,200-second time limit before
each call. Inference costs exclude compute and storage.

We ran blocks of ten tasks with all three policies and reversed policy
submission order on the second repeat. The [first block](wkprobe.json)
checked the runtime, matched user prompts, tool availability and reasoning
reuse. Its 30 attempts remain in the comparison. No earlier study scores
enter these results.

We averaged both attempts on each task before estimating paired differences.
The 95% intervals use 10,000 paired task resamples with seed 20261216. They
omit further provider variability and do not adjust for multiple comparisons.
This design compares the policies under the same settings. It cannot
establish the effect of retaining reasoning or predict results on unseen
workflows.

## Reproduction

The [HF setup guide](../docs/evaluation.md#reproduce-the-setup) describes
the private bucket and pinned simulator. The [comparison job](wkcomparison_run.json)
recorded the analysis revision. Each [trial manifest](wk1a.jsonl) identifies
the single archive used for inference. Recompute the published scores
from the sanitized rows with the [verifier](../cloud/workflow_round_verify.py)
or launch [new trials](../cloud/workflow_keep.py) with a fresh prefix.
Both commands submit billed HF Jobs.

```bash
python cloud/workflow_round_verify.py wk --output wkrecheck
python cloud/workflow_keep.py wkStudy
```

The [verification job](wkverified_run.json) matched all [180 distinct
trials](wkverified.json), totaling 72,422,520 tokens and $2.366 in
reported inference. HF Job `6b2303860b2303e8158cd8d3` independently
recomputed task means and paired intervals. The aggregate diagnostics
came from HF Jobs `6b2303580b2303e8158cd83e` for tool activity,
`6b230398ecc075d8acb695a1` for schema outcomes and
`6b2303b70b2303e8158cda09` for the two persistent HR failures.
These diagnostics used private logs. The public exports omit task prompts,
model replies, tool arguments and simulator record contents.
