# JobBench Easy with retained reasoning

**Retain publisherkeep as the incumbent.** Surveyorkeep had the highest
mean score, 73.63%, but its 2.61-point lead over publisherkeep was
uncertain. It used 12.0% more tokens, cost 8.1% more and matched the
incumbent's nine perfect submissions. Auditorkeep scored within
0.05 points of the incumbent.

| Policy | Repeat 1 | Repeat 2 | Mean | Paired change in points and 95% interval | Wins / ties / losses |
|---|---:|---:|---:|---:|---:|
| Publisherkeep | 68.08% | 73.96% | 71.02% | Baseline | — |
| Auditorkeep | 72.90% | 69.05% | 70.98% | −0.04 [−2.66, +2.53] | 16 / 5 / 11 |
| Surveyorkeep | 73.93% | 73.33% | 73.63% | +2.61 [−1.66, +6.87] | 15 / 5 / 12 |

Surveyorkeep led publisherkeep in the first repeat and trailed it in
the second. Its [paired advantage over auditorkeep](okcomparison.json)
was 2.65 points [−1.14, +6.48]. Each arm had 64 submissions across
the two repeats. Every submission included at least one saved file.

## What the traces showed

| Measure across both repeats | Publisherkeep | Auditorkeep | Surveyorkeep |
|---|---:|---:|---:|
| Perfect scores | 9 | 6 | 9 |
| Rubric blocks passed out of 744 | 551 | 550 | 568 |
| Blocks lost by a single criterion | 104 | 106 | 95 |
| Mean agent turns | 16.95 | 17.73 | 18.14 |
| Reached turn 32 / exited on a limit | 1 / 0 | 1 / 1 | 6 / 4 |
| Reopened files after final save | 67/133 | 62/129 | 62/129 |
| Successful revisions / attempts | — | 130/133 | 99/100 |
| Queries referring to unknown columns | 48 | 32 | 30 |
| Invalid JSON writes | 1 | 0 | 2 |
| Agent calls ending at the token limit | 3 | 5 | 6 |
| Trials consuming at least one million tokens | 6 | 7 | 10 |
| Agent and judge tokens | 34.41M | 37.13M | 38.55M |
| Reported inference cost | $1.293 | $1.302 | $1.398 |

Auditor revised files successfully in 46 episodes and Surveyor in 45.
Surveyor saw category counts in 38. It used an additional 64,696 tokens
per episode versus Publisher on average [4,329, 126,216].

The [trace audit](okcomparison.json) found reasoning history on 3,179
of 3,189 follow-up requests. No assistant message stored a raw reasoning
field. All 14 response cutoffs used the full 16,384 tokens for reasoning
with no visible text or tool calls. The judge never hit its token cap.
No agent reached the cost threshold or timed out.

The [failure traces](okfailures.json) show that task 3 stalled on all six
attempts across both repeats, accounting for seven of the 14 cutoffs.
All six agents saved a file immediately after their first cutoff.

Both zero scores were Surveyor on task 48. The files passed 1 of 30
criteria in the first repeat and 5 of 30 in the second, leaving all ten
blocks incomplete each time. The first repeat had two malformed exports.
In the second, the agent reached the output cap on turns 24, 26 and 28.
The writes on turns 25 and 29 had malformed JSON. Both attempts reached
the turn limit. Surveyor’s other two limit exits scored 100%.

Across all six attempts on task 48, inventory exposed no SQL tables.
Of 72 queries, [46 referred to nonexistent tables](okqueries.json).
This one task accounted for 46 of the 47 missing-table errors observed
after an empty inventory across the entire retest. A focused pilot could
test guidance to read source values from documents and reserve SQL for
calculations that need no input table.

## Protocol

This is a retest on the same [32 previously seen Easy tasks](f1bofficepublisher.jsonl).
Each policy ran twice on every task. The [first three trials](okpreflight.json)
were part of repeat one. Their settings and reasoning retention were checked
before the remaining trials launched. Earlier scores play no part in this
comparison.

All arms used one [checked archive and office-v2 runtime](oktests.json) on
HF Jobs with `Qwen/Qwen4-35B-A3B:deepinfra`. The agent had 32 turns, a
$0.25 pre-call cost check, 1,200 seconds and up to 16,384 output tokens
per request. Low-effort calls sampled at temperature 1, top-p 0.95 and
top-k 20. After a response cutoff or 14 unsaved turns, the agent used
a restricted set of saving tools with reasoning off, temperature 0.7,
top-p 0.8, top-k 20 and a 1.5 presence penalty. Each request restored
prior reasoning in memory from completed turns. Cut-off turns added
no reasoning history. The text judge kept temperature zero, reasoning
off and a 4,096-token output cap.

Auditor adds a checklist for evidence, calculations and requested details,
plus an exact-passage revision tool. Surveyor adds category counts in
inventory for eligible columns and asks the agent to check filter values.
Publisher retains its original prompt and tools. All three use the same
reasoning and sampling settings, so this comparison cannot isolate the
effect of retaining reasoning.

Scores weight each rubric block within a task. A block earns credit only
when every criterion passes. Differences average the two scores for each
task and policy before pairing. The 95% intervals resample 32 matched tasks
10,000 times with seed 20261216. Both primary comparisons use publisherkeep
as the baseline. A secondary comparison examines surveyorkeep against
auditorkeep to assess the additional category counts and related guidance.
Intervals have no adjustment for multiple comparisons.

On repeat two the judge returned invalid JSON for Auditor on task 49.
A [same-file regrade](okregrades.jsonl) used the original archive and
the two already submitted files. No agent ran again. Counts and costs
include the failed judge attempts. Costs cover reported model usage
and exclude HF Jobs compute and storage.

## Reproduction

The [first export](ok1.json) and [second export](ok2.json) have separate
job manifests for [repeat one](ok1.jsonl) and [repeat two](ok2.jsonl).
The [analysis receipt](okcomparison_run.json) records the trial archive,
analysis code and checksums for both exports. Raw messages, task text
and deliverables stay in the private HF bucket.

With the original trial archive and office-v2 runtime in a private bucket,
set `BUCKET`, authenticate to HF and use a fresh alphanumeric prefix.

```sh
python cloud/office_keep.py preflight oknew --revision ea16f7405eb472a8d49c6268a6e5461462c7de23881ea8284bdea3039f16cb78
python cloud/office_keep.py run oknew
python cloud/collect.py oknew1 oknew2
python cloud/office_keep.py report oknew
```
