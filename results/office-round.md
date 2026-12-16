# JobBench office study

**Publisher led the decision under the original 4K settings.** The
[16K retest](office-keep.md) established the current office default.
Surveyor scored 66.7% on the 51-task
Easy retest, up from 65.8% with publisher. It earned one more perfect score,
used 54% more tokens and left one task without a file. The interval for
the score difference includes a loss as well as a gain. Both new policies
are available with `mini-kwe --policy surveyor` or `--policy auditor`.

| Sample | Tasks | Publisher | Surveyor | Paired change in points and 95% interval | Wins / ties / losses |
|---|---:|---:|---:|---:|---:|
| [Easy retest](o4retest.json) | 51 | 65.8% | 66.7% | +1.0 [−4.4, +6.1] | 18 / 17 / 16 |
| [Main auxiliary](o4auxiliary.json) | 4 | 59.9% | 58.2% | −1.6 [−14.6, +11.4] | 2 / 0 / 2 |

Differences use unrounded scores. The four Main tasks are too few to
support a broader claim about that split.

## What changed on Easy

| Measure | Publisher | Surveyor |
|---|---:|---:|
| Perfect scores | 5 | 6 |
| Tasks with saved files | 51 | 50 |
| Files reopened after final save | 38/104 | 48/98 |
| Turn limits reached | 1 | 6 |
| Repeated calls | 44 | 80 |
| Tool errors detected | 47 | 100 |
| Agent and judge tokens | 18.99M | 29.23M |
| Reported inference cost | $0.745 | $0.966 |

The [trace check](o4retest_run.json) found 55 successful revisions in 60
attempts. Surveyor saw category counts on 31 tasks. It passed 393 of 576
rubric blocks compared with publisher’s 396. The headline score weights
each block within its task and gives equal weight to each task.

Publisher hit the response limit four times on four tasks and surveyor
11 times on nine tasks. All 15 responses lacked visible text and tool
calls. The provider attributed all 4,096 tokens in each to reasoning.
The [per-arm counts](o4retest.json) include the affected task indices.

A separate [error analysis](o4failures.json) found a different obstacle on
Easy task 28. Surveyor attempted 18 writes, all with malformed JSON, and
saved nothing. Across the retest it repeated identical malformed arguments
21 times. Publisher repeated none. Eight surveyor attempts consumed at least
one million tokens each, accounting for 14.59M of 29.23M tokens. No publisher
attempt crossed that threshold.

## Judgment sensitivity

We [reversed the rubric order](o4verified.json) and graded all 110 unchanged
submissions again. On Easy, 48 of 1,152 block decisions changed. The second
scores were **65.77% for publisher and 65.76% for surveyor**. Averaging the
two grades within each task left a surveyor advantage of 0.47 points
[−5.01, +5.74]. On Main the reversed scores were 57.58% and 48.07%.

The [verification job](o4verified_run.json) rebuilt the comparisons from
sanitized exports, matching 182 attempts and 110 audits to their manifests
and checking one grading recovery. They used 4,491 recorded model calls,
84.17M tokens and $3.13 of reported inference. These figures exclude HF Jobs
compute, storage, preflights and unreported failed calls. The exports omit
full traces, task text, input contents and generated files.

## What the development traces revealed

The [private trace audit](o4diagnosis_run.json) counted 42 lost rubric blocks
in publisher’s earlier 12 development submissions. In 27 of those blocks,
one missed criterion cost the entire block. Of 63 failed criteria, 39 judge
explanations contained a figure beyond a single digit. Some figures may
be identifiers or dates. The [counts](o4diagnosis.json) describe the judge’s
language and do not establish that the agent made an arithmetic error.

Only 10 of publisher’s 25 output filenames appeared in read calls. A policy
that added a review turn, proof, made 25 saves beyond its final file count
and hit the response limit 11 times. Publisher made four extra saves and
hit that limit six times. Proof scored lower in the [previous study](toolsselection.json).

Both challengers ask for checks on source definitions, calculations,
denominators, exceptions and coverage. Their [revise tool](../src/minikwe/analyst.py)
can replace a unique passage in a saved text, Markdown, CSV or Word file.
It rejects absent and ambiguous matches. Surveyor also shows exact counts
for columns with up to eight distinct values in the inventory. It limits
the scan to tables with at most 50,000 rows and 64 columns, short values
and approximately 4,000 extra characters. Publisher retains its original
tools, prompt and temporary drafting mode.

## Development

The [development comparison](o4development.json) selected **surveyor**.
It led by 2.0 percentage points on average, with a paired 95% interval
from −4.2 to +8.1. It also used 24% more tokens than publisher. Scores
are means over the same 12 tasks in each run. Counts cover both runs.

| Policy | First run | Second run | Mean score | Perfect | Files reopened after final save | Tokens |
|---|---:|---:|---:|---:|---:|---:|
| Publisher | 62.7% | 67.7% | 65.2% | 5/24 | 12/48 | 8.93M |
| Auditor | 62.9% | 65.3% | 64.1% | 3/24 | 22/49 | 8.49M |
| Surveyor | 67.3% | 67.1% | 67.2% | 2/24 | 24/47 | 11.10M |

Surveyor saw value counts in 14 of 24 attempts. It saved 22 revisions in
23 tries, but 13 exports referenced unknown columns. The three policies
together hit the response limit 30 times, all without text or a tool call.
In 29 cases, the provider reported all 4,096 tokens as reasoning.

## Design

The [fixture job](o4fixtures_run.json) fixed the [partition](o4fixtures.json)
before any new agent runs. All 63 Easy tasks had appeared in earlier work.
Development reuses the 12 previous development indices and averages two
attempts per task for each policy. The challenger with the higher mean
weighted score advances, with total token use breaking a tie. The other
51 Easy tasks form a **paired retest**. Each policy gets one new attempt
on each of those tasks using the same archived source.

Main is an auxiliary check. From all 65 Main tasks we excluded the 57 with
required external search, then four whose inputs had unsupported file
extensions. We required a Jaccard similarity below 0.6 between each Main
instruction’s set of lowercase words and every Easy instruction. All four
remaining tasks qualified, with similarities below 0.15. Their short folder
IDs also occur in Easy, so the [audit](../cloud/judge_audit.py) checks the
split alongside the task ID. The [runtime preflight](https://huggingface.co/jobs/burtenshaw/6b22f5d9ecc075d8acb64ecd)
opened all four input sets at Main indices 19, 45, 47 and 61. We keep
the Main results separate.

All episodes used the [same HF settings](../docs/evaluation.md) with
`Qwen/Qwen4-35B-A3B:deepinfra`, temperature zero, 4,096 tokens per call,
32 agent turns, 1,200 seconds and a $0.25 agent inference limit. The agent
uses low reasoning effort except during publisher’s drafting safeguard.
The text-only judge uses no reasoning effort. A block earns its weight only
when every criterion passes. Visual formatting and recalculated spreadsheet
values are outside this proxy. Each reported interval resamples task pairs
10,000 times with seed 20261216. It excludes variation from fresh inference
and judge calls.

On Easy task 32, publisher saved its files and the judge repeatedly returned
invalid JSON or missing keys. The [recovery job](o4regrades.jsonl) checked
the stored task prompt against the pinned dataset and graded the same files.
Publisher received no additional attempt. The reported usage includes the
original judge calls and the recovery calls.

## Reproduce

Use the [private HF setup](../docs/evaluation.md#reproduce-the-setup).
The [frozen source test](https://huggingface.co/jobs/burtenshaw/6b22f4f50b2303e8158c8f47)
passed 34 tests on `office-v2.tgz` with SHA-256
`a82a68882af1d51d399961b81f277907e5351b3b103f381c19c1c565ce375427`.

To recompute the comparisons from the checked-in exports on HF Jobs
without calling a model, use a fresh output name.

```bash
python cloud/office_round.py verify o4 --output recheckOffice
```

For a new study, use a fresh prefix and a private bucket with the
`office-v2` runtime. These commands start billed agent and grading jobs.

```bash
python cloud/office_round.py prepare newOffice
python cloud/office_round.py run newOffice development
python cloud/office_round.py run newOffice retest
python cloud/office_round.py run newOffice auxiliary
python cloud/office_round.py diagnose newOffice
python cloud/office_round.py audit newOffice
python cloud/office_round.py verify newOffice
```

For a failed judgment on a completed submission, run
`python cloud/office_round.py regrade PREFIX BATCH POLICY INDEX`. After
every trial in that batch has a score, run `python cloud/collect.py BATCH`
and repeat the interrupted phase. The original manifest fixes the archive
and prevents resubmitting the agent.
