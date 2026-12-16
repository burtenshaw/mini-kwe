# AutomationBench workflow retest

**This 4K comparison retained `deliberate`.** See the [later discussion
lookup study](workflow-evidence.md) for the current recommendation.
Reconcile passed one more of 72
attempts while using 18.1% more tokens. Both paired intervals include
zero. The lead also changed across repeats.

| Policy | Full passes by repeat | Total | Partial credit | Tokens | Inference cost |
|---|---:|---:|---:|---:|---:|
| Deliberate | 9, 10, 11 | 30/72 (41.7%) | 76.2% | 28.10M | $0.899 |
| Reconcile | 11, 10, 10 | 31/72 (43.1%) | 78.9% | 33.19M | $0.963 |

Across 24 tasks, Reconcile gained **1.4 percentage points** in full passes
(95% paired interval −12.5 to +16.7). It improved five tasks, tied 13 and
lost six. Partial credit rose **2.7 points** (−4.8 to +10.5), with nine
wins, five ties and ten losses. [Paired results](a4confirm.json) and
[run record](a4confirm_run.json) cover all 144 attempts.

## Gains and regressions

* Reconcile passed all three attempts at merging duplicate leads and
  Deliberate passed none. On overdue accounts it passed three times versus
  once. On calendar buffer enforcement and returns processing, Reconcile
  passed once versus three times on each task.
* The number of missed Gmail body-content checks fell from 133 to 99.
  Missed Gmail field-label checks stayed at 75. Missed Slack message
  existence checks rose from 20 to 35. These counts describe the failures
  and give more weight to tasks with many checks.
* In [repeat two](a4confirm2.json), Reconcile used all 50 turns on deal
  review preparation. It made 22 endpoint searches and 106 GET requests,
  including 77 Gmail reads. It never tried an update and scored zero.

## Output limits

The [cutoff audit](a4cutoffs.json) found 11 responses that used all 4,096
completion tokens for reasoning. Each ended the episode with no text or
tool calls. Ten scored zero. One Reconcile run on task 22 passed because
the simulator had already recorded the requested changes.

| Policy | Calls | Replies without tools | Length stops | Reasoning tokens in those stops | Affected indices |
|---|---:|---:|---:|---:|---|
| Deliberate | 1,297 | 72 | 7 | 28,672 | 7, 13, 16, 22, 25 |
| Reconcile | 1,400 | 71 | 4 | 16,384 | 22, 23, 25 |

Among the 62 pairs where neither agent hit the output limit, Reconcile
passed 28 versus 29 and scored 82.0% versus 84.7%. In the other ten pairs
it passed three versus one and scored 59.6% versus 23.4%. This breakdown
depends on the agents' behavior and cannot establish causation. The
primary scores include every attempt.

## Development

The [earlier development traces](a4prior.json) cover 18 attempts by
`deliberate` across six tasks. It always passed the same two. The other
four never passed. There were 15 failed checks for labeled Gmail values,
eight for Slack and four for CRM notes. All 33 simulated mail requests
used an exact output from the encoding tool. That rules out a copying
error in those payloads. The agent still had to choose the right recipients
and content.

We tested two changes independently and together. [Reconcile](../src/minikwe/workflow_round.py)
keeps the native tools. It asks the agent to resolve exceptions per record and
check field labels, recipients and permitted content before sending.
[Catalog](../src/minikwe/workflow.py) tackles a separate cost. Endpoint
discovery accounted for 982,393 of 1,487,454 characters returned by tools
in the earlier runs. Catalog shows complete details for the first two hits,
with a short listing and an on-demand schema lookup for each remaining hit.
Runbook combines both changes.

| Policy | Full passes by repeat | Total | Partial credit | Tokens |
|---|---:|---:|---:|---:|
| Deliberate | 3, 4, 2 | 9/18 | 83.5% | 6.50M |
| Reconcile | 5, 3, 2 | 10/18 | 88.7% | 7.12M |
| Catalog | 3, 2, 2 | 7/18 | 82.3% | 5.54M |
| Runbook | 3, 2, 4 | 9/18 | 87.2% | 5.82M |

[Selection](a4dev.json) ranked challengers by full passes, breaking ties by
partial credit and then fewer tokens. Reconcile gained a pass each on sales
and HR and lost one on marketing. Its mean partial credit on support fell
from 63.6% to 57.2%. Catalog cut token use by 14.7% and lost two passes.

## Protocol

[Confirmation](a4confirm.json) compares the selected challenger with
`deliberate` on the other 24 public tasks, each run three times. All 30 cases
had been seen in [previous studies](tools.md#follow-up-on-reasoning-effort).
This retest cannot establish performance on unseen workflows.

All trials used Hugging Face Jobs with a private bucket and the
AutomationBench 1.5.0.1 simulator. The development and confirmation trials
used one [source archive](a4confirm1.jsonl). The model was
`Qwen/Qwen4-35B-A3B:deepinfra` via HF Inference
Providers at temperature zero and low reasoning effort. Limits were 50
turns, 4,096 generated tokens per turn, $0.25 per episode and 1,200 seconds.
The [trace audit](../cloud/workflow_round_traces.py) checked matched user
prompts, scores, usage and budgets. We averaged attempts within each task
before computing differences and 95% paired bootstrap intervals with
10,000 task resamples and seed 20261216. These intervals do not include
an additional round of provider variability. Inference costs exclude
compute and storage.

The [verification job](a4verified_run.json) reconciled [234 archived
trials](a4verified.json), including 18 from the earlier study.
Across development, confirmation and the separate pilot below, the 240
new attempts used 4,482 model calls, 94,937,243 tokens and $2.90 in
reported inference. HF Job `6b22fcc6ecc075d8acb66e81` checked all 240
job IDs for duplicates, reproduced both reports and passed all eight
workflow tests.

[Recompute](../cloud/workflow_round_verify.py) the scores from the sanitized
exports with `python cloud/workflow_round_verify.py a4 --output a4recheck`.
Use the [HF setup](../docs/evaluation.md#reproduce-the-setup) and a private
bucket. To run new trials, use a fresh prefix and the pinned AutomationBench
runtime. These commands submit billed work.

```bash
python cloud/workflow_round.py trial
python cloud/workflow_round.py trial --selection results/trialdev.json
```

## Appendix · Development pilot on long read-only stretches

The deal review failure motivated a separate test on the six development
tasks. [Progress](../src/minikwe/workflow_round.py) adds a reminder to
Reconcile after at least ten turns and twelve GET or HEAD requests without
another HTTP method since the previous reminder or task start. It asks for
the smallest verified action or a targeted check of the missing fact.
It leaves every tool available and never initiates a write itself.

The [pilot](a5pilot.json) used two new paired repeats. Both arms shared
the same starting instructions, model and limits. The first request using
another HTTP method is a timing indicator. A POST can also be a query.

| Policy | Reminded | Median prior reads | Median turn of first other method | Full passes | Partial credit |
|---|---:|---:|---:|---:|---:|
| Reconcile | 0/12 | 18.5 | 13.5 | 5/12 | 84.8% |
| Progress | 11/12 | 15.5 | 12.5 | 4/12 | 83.4% |

Progress reached that request a turn earlier at the median. It gained
one HR pass and lost one each on sales and finance. The paired difference
in full passes was −8.3 points (−33.3 to +16.7). Neither arm stalled on
reads or hit the output limit. The pilot cannot tell us whether the
reminder would have recovered the failed confirmation case. Progress
remains experimental.

The [pilot verifier](a5verified.json) checked all 24 attempts. Recompute
them with `python cloud/workflow_round_verify.py a5 --output a5recheck`.
To run the [pilot](../cloud/workflow_round_pilot.py) again with a fresh
prefix, use `python cloud/workflow_round_pilot.py pilotB`.
