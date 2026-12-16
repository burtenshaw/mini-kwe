# AutomationBench retest with discussion lookup

**Recommend `discusskeep`.** On the 24 public tasks outside the pilot,
Discuss passed 46 of 48 attempts versus 40 for `deliberatekeep`. Across all
30 previously seen tasks it passed 28 of 30 in both repeats. Deliberate
passed 22 and 21. Discuss cost 11.1% more overall, but inference cost per
full pass fell from $0.0195 to $0.0166.

| Cohort | Deliberate passes | Discuss passes | Difference in points (95% interval) | Deliberate credit | Discuss credit | Difference in points (95% interval) |
|---|---:|---:|---:|---:|---:|---:|
| [Selected pilot](wepilot.json) | 3/12 | 10/12 | +58.33 (+25.00 to +91.67) | 80.65% | 94.93% | +14.28 (+4.34 to +24.63) |
| [Other 24 tasks](weremaining.json) | 40/48 | 46/48 | +12.50 (+4.17 to +20.83) | 97.15% | 98.97% | +1.83 (+0.07 to +4.03) |
| All 30 including pilot | 43/60 | 56/60 | +21.67 (+10.00 to +35.00) | 93.85% | 98.17% | +4.32 (+1.41 to +7.88) |

A full pass requires every scored check to pass. Credit averages the
fraction of checks passed in each attempt. Discuss improved full-pass
rates on ten tasks and tied on 20 after averaging both attempts. It
passed both times on 27 tasks versus 17 for Deliberate. Failed checks
fell from 84 to 23, a count that gives more weight to tasks with many
checks.

## Gains and remaining misses

* In the pilot, Discuss gained both passes on offer approvals, product
  announcements and shift differentials. It gained one on vendor
  compliance. Both policies passed calendar buffer enforcement twice.
* On the other 24 tasks, Discuss gained one pass each on competitive
  research, goal setting, vendor onboarding, document reissue, overdue
  accounts and loyalty tiers.
* Interview coordination still failed twice per policy at 69.6% credit.
  Discuss also missed one attempt each on policy acknowledgments and the
  bill cap. Deliberate passed those two attempts and missed the opposite
  repeats. Only the policy acknowledgment task lost average credit,
  falling from 87.50% to 80.95%.

## What the agent saw

We counted observations returned strictly before the first turn requesting
an API method other than GET or HEAD. This is a timing proxy because a
POST can also be a query. The [trace counts](weverified.json) cover both
native reads and the helper. The rows below count attempts out of 60.

| Evidence before that turn | Deliberate | Discuss |
|---|---:|---:|
| Nonempty channel history | 27 | 32 |
| At least one listed channel left unopened | 6 | 2 |
| Mail thread with multiple messages | 5 | 16 |
| Chat thread replies | 2 | 2 |

In all seven pilot pairs where Discuss alone passed, it had seen at least
one additional chat or email message. On offer approvals, both agents
listed a channel. Only Discuss opened it. It did so using native calls
in both attempts. On the other 24 tasks, additional messages appeared in
only two of eight pairs where Discuss alone passed and in one of two
pairs where Deliberate alone passed. HF Job `6b231508ecc075d8acb6e5bf`
compared distinct chat text and email subject/body pairs privately.
These counts cannot tell us which message was decisive. We tested the
prompt and tool together, so their separate effects remain unknown.

## Tool use and cost

Discuss selected a channel or thread through the helper in 49 attempts.
Its 240 helper calls included 230 selections, seven requests for the
list of uninspected IDs and three rejected requests. The selections made
232 simulated GETs, including two extra reply lookups. The agent also
made 930 direct GET or HEAD requests versus 1,105 for Deliberate. Native
API discovery still returned about 4.2 million characters per policy.

| Policy | Model calls | Tokens | Inference cost | Detected tool errors |
|---|---:|---:|---:|---:|
| `deliberatekeep` | 1,023 | 24.73M | $0.838 | 50 |
| `discusskeep` | 1,123 | 28.32M | $0.931 | 62 |

Token use increased 14.5%. All attempts submitted within limits and
reused prior reasoning. Each policy produced 60 replies without tool
calls, all final submissions. Neither policy had a length stop,
reasoning-only cutoff or read-only stall. No saved message had a
reasoning field.

## Why check discussions

The [earlier retest](workflow-keep.md) left some workflows with wrong
recipients, extra calendar events or missing updates. A private audit of
its 60 `deliberatekeep` attempts counted 35 channel-list requests, 44
history requests and only two reply requests before the first API method
other than GET or HEAD. This includes failed requests. The audit counted
activity and did not decide which message controlled each task. HF Job
`6b230db5ecc075d8acb6c10e` computed these counts.

[Discuss](../src/minikwe/workflow_round.py) asks the agent to look for
later corrections from relevant sources before acting. The optional
[`read_discussion` tool](../src/minikwe/workflow.py) derives its targets
from successful native listings. The agent can choose one channel ID or
mail thread ID. An empty ID shows listed IDs it has yet to inspect as
a channel or full thread. Opening a channel requests up to 40 recent
messages and up to 20 replies for each of the first four messages with
a positive reply count. It returns IDs of additional thread roots. A mail
thread takes one GET. The native tools, schemas and replies remain
unchanged. No check blocks a write. The tool cannot find a source the
agent has never listed, and it can miss replies without a count.

## Protocol

This is a retest on previously seen public AutomationBench 1.5.0.1
tasks. The [pilot](wepilot.json) deliberately selected six cases flagged
by prior trace analysis, indices 5, 6, 7, 23, 28 and 29. We fixed a stop
rule before launching. A loss of at least three full passes out of 12
with a drop in partial credit would stop the study. A drop in partial
credit of at least ten percentage points without a pass gain would
also stop it. No previous scores enter these comparisons.

Each policy made two new attempts per task. The [trial archive](wepilot01.jsonl)
was the same for both arms and both attempts. The policy order in the job
queue reversed on the second attempt. We paired the means of both attempts
within each task and resampled tasks 10,000 times with seed 20261216.
The 95% intervals omit further provider variability.

Both arms used private Hugging Face Jobs, simulated APIs and
`Qwen/Qwen4-35B-A3B:deepinfra` via HF Inference Providers. Each ran
with low reasoning effort, temperature 1, top-p 0.95, top-k 20, at most
16,384 tokens per response, 50 turns, and pre-call limits of $0.25 and
1,200 seconds. Prior reasoning was kept in memory between calls.
Reported inference cost excludes compute and storage.

## Verification and reproduction

All ten workflow tests passed on HF Job `6b230e66ecc075d8acb6c3cf`.
The [verification job](weverified_run.json) matched all 120 distinct
trials, totaling 2,146 model calls, 53,052,328 tokens and $1.769 in
reported inference. HF Job `6b23152b0b2303e8158d27d5` independently
checked the frozen source, task means and paired intervals.

With the [HF setup guide](../docs/evaluation.md#reproduce-the-setup),
run the [verifier](../cloud/workflow_evidence_verify.py) on the sanitized
exports or start a [new study](../cloud/workflow_evidence.py) using a
fresh prefix. The final command runs the remaining tasks if the pilot
allows it. All three commands submit billed HF Jobs.

```bash
python cloud/workflow_evidence_verify.py we --output werecheck
python cloud/workflow_evidence.py weStudy
python cloud/workflow_evidence.py weStudy --complete
```
