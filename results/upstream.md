# How mini-kwe compares with mini-SWE-agent

> These results apply to the historical configuration with temperature
> zero, 4,096 output tokens and no retained reasoning. The original shell
> improved substantially under the [newer matched settings](fairness.md).
> See [verified browser completion](browser.md) for end-to-end web results.

**Mini-kwe used 28% fewer tokens and cost 26% less in inference.**
Its largest observed advantage was on office work, where it submitted
files more often. The original shell agent passed more automation workflows.
Web accuracy was close. All five primary intervals include zero, so the
sample leaves the accuracy ranking unresolved.

[Interactive comparison](upstream.html) · [Paired statistics](upstream_summary.json) · [Run record](upstream_run.json)

## Same tasks, two runs per agent

The last column shows mini-kwe minus mini-SWE-agent in percentage points
with a 95% paired bootstrap interval. Each task carries equal weight within
its benchmark. The scores measure different outcomes and should stay separate.

| Measure | Distinct tasks | mini-SWE-agent | mini-kwe | Change [interval] |
|---|---:|---:|---:|---:|
| AutomationBench all checks passed | 24 | 20.8% | 14.6% | −6.25 [−25.0, +14.6] |
| AutomationBench mean partial credit | 24 | 62.4% | 58.2% | −4.1 [−16.9, +8.7] |
| JobBench Easy weighted rubric score | 27 | 49.3% | 62.2% | +12.9 [−1.4, +27.7] |
| Mind2Web first action | 100 | 22.5% | 24.5% | +2.0 [−3.5, +7.5] |
| Mind2Web mean replay accuracy | 50 | 56.8% | 57.3% | +0.5 [−2.9, +3.8] |

### Office deliverables

Mini-kwe scored higher on 17 of 27 tasks, tied on two and fell behind on
eight after averaging the repeats. It submitted files on 49/54 attempts,
compared with 40/54 for upstream. It earned every rubric block on 10/54
attempts, compared with 6/54. The 62.2% score measures average weighted rubric credit.

When only one agent saved files, those attempts accounted for 9.6 of
the 12.9 percentage points separating the average scores. On the
[35 paired attempts with files from both agents](https://huggingface.co/jobs/burtenshaw/6b22e2350b2303e8158c5c2c),
mini-kwe scored 72.4% versus 67.3%. This subset depends on the agents’
behavior, so the smaller gap is descriptive.

On purchasing task 43, mini-kwe twice saved two files and earned 90.4%. Upstream hit its turn cap twice
without a file. On administrative task 51 it went the other way. Upstream
earned 75.3% on both runs and mini-kwe twice ran out of turns with no file.

The [shell traces](https://huggingface.co/jobs/burtenshaw/6b22e20c0b2303e8158c5bd3)
showed four empty submissions on tasks 13 and 43 that attempted to
import unavailable OCR software. Neither agent had an OCR tool. The
results apply to this offline environment and package set.

The sample emphasizes text and table work. The same Qwen model judged
extracted text from both agents' files. This is a proxy for the official
JobBench grader and misses visual quality and recalculated spreadsheet
values. Reversing the rubric order on the [first](pairedofficeaudit.json)
and [second](repeatofficeaudit.json) sets of saved submissions changed
22 of 606 block verdicts for each agent. Mini-kwe still led by 12.95 points,
61.9% versus 48.9%. This checks sensitivity to rubric ordering and grouping.
It cannot measure agreement with human judges.

### Workflow completion

The shell agent passed 4 and 6 workflows across the two runs (10/48).
Mini-kwe passed 4 and 3 (7/48). Pass status changed between runs on eight of 24 tasks for
upstream and one for mini-kwe. Both agents received their score from the
simulator state, even when they reached the turn cap. Mini-kwe hit that cap
on 4/48 attempts and upstream on 11/48. Ending the interaction successfully
does not guarantee the simulated records were correct.

The agents also succeeded on different tasks. Mini-kwe passed the sales
deal review twice. Upstream scored zero and 40% partial credit. Upstream
passed the HR learning-compliance report twice. Mini-kwe missed required
spreadsheet rows on both attempts. See [run one](pairedautomation.json)
and [run two](repeatautomation.json) for the recorded failures.

Including the six development tasks, upstream passed 15/60 attempts and
mini-kwe 13/60. These public tasks overlap policy selection and have no
bearing on a private leaderboard score.

### Recorded web actions

Mini-kwe lost the first-action comparison 22–25 on the first run and won
27–20 on the second. Its net gain of four correct actions came from typing
(27 versus 20), offset by fewer correct clicks (22 versus 25).

For replay, giving every recorded decision equal weight puts upstream
slightly ahead at 349/620 (56.3%) against 343/620 (55.3%). Giving every task
equal weight puts mini-kwe slightly ahead as shown in the table. Mini-kwe
matched every decision in 10/100 task replays versus 7/100. Both agents saw
the correct preceding actions at each step. This measures offline action
prediction and cannot establish how either agent recovers on a live site.
Resampling websites gave intervals of −3.6 to +7.5 points for first actions
and −3.1 to +4.3 points for replay.

### Resource use

| Held-out total across two runs | mini-SWE-agent | mini-kwe |
|---|---:|---:|
| Agent model calls | 5,379 | 3,555 |
| Primary judge calls | 209 | 221 |
| Provider tokens | 77.57 million | 55.72 million |
| Provider inference charges | $2.19 | $1.62 |

These totals include primary JobBench judging and exclude CPU time, storage,
development, discarded runs and the separate order audit. On first web
actions mini-kwe averaged 1.83 model calls, versus 3.75 for upstream. The
shell protocol requires a submission command. Mini-kwe can respond directly.

## What ran

Each agent attempted the same 201 tasks twice. Each run covered 24 held-out
workflows, 27 JobBench Easy assignments, 100 first actions and 50 other web
tasks with 310 recorded actions. This gives 804 held-out agent trials.
The six development workflows also ran twice per agent for a separate
public-split diagnostic. The [manifest index](upstream_run.json) links the
two passes and the frozen selection. Each batch has a JSONL job ledger and
a JSON file with de-identified outcomes.

Both agents used `Qwen/Qwen4-35B-A3B:deepinfra` via Hugging Face Inference
Providers on HF Jobs. We interleaved submissions within a suite. They shared
one SHA-256 source archive, scoring code, temperature zero, 4,096 output
tokens per call and the same limits per episode. Both used reasoning effort
`none` for workflows and `low` otherwise. Automation allowed 50 turns, office
and single-action web 32, and replay eight per decision.

The original agent used the unmodified
[mini-SWE-agent 2.4.6 source](https://github.com/SWE-agent/mini-swe-agent/tree/04d809ceab9df28f9adaed044884180159172930),
including its coding prompt, agent loop, Bash schema, observation formatting
and submit command. A [benchmark adapter](../src/minikwe/upstream.py)
provided the HF transport and an isolated shell. Upstream could write
scripts, use Python packages, access reference files and call the same
simulated services and page search through a command. Mini-kwe used its
frozen `verify` workflow policy, `checkpoint` office and web policies, and
specialized tools. This compares the two complete systems. It cannot
attribute any difference to one tool or prompt change.

The [analysis](../cloud/head_to_head.py) checks the task text in both
trajectories, model, effort, agent class, budgets, source hashes and
benchmark fixtures. It averages each agent’s two scores on a task before
taking paired differences. We resampled distinct tasks 10,000 times for
95% percentile intervals. These intervals describe variation across the
sampled tasks. They do not capture all model and judge variability. We
also resampled whole websites to check sensitivity to repeated sites.

### Excluded runs and recovery

An initial sandbox probe exposed a Python loader problem. We stopped that
launch and excluded it. A subsequent [diagnostic run](preflight_summary.json)
showed missing shell utilities and a simulator connection that could fail
when a script opened a subprocess. We restored the system command links,
switched the bridge to a named pipe and supplied pandas and NumPy. We
retested the sandbox and ran both agents again from scratch on all tasks.
The diagnostic run contributes no observations to the main results.

We [regraded](regrades.jsonl) the frozen files for upstream office task 45
in the second pass after the judge returned malformed JSON. The same issue
affected diagnostic office task 51. A [reverse-order audit](pairedofficeaudit.jsonl)
for task 32 also required a second judge job. No primary submission was
regenerated to recover a judgment.

The earlier [mini-kwe policy comparison](report.md) measured gains over a
general prompt using mini-kwe’s own tools. Neither arm of that comparison
is reused for these scores. The [evaluation guide](../docs/evaluation.md#comparing-against-mini-swe-agent)
includes the commands and scope of each benchmark.

### Verification

The [HF trace audit](https://huggingface.co/jobs/burtenshaw/6b22e1d2ecc075d8acb613c5)
matched 922 task prompts per agent, including individual replay decisions.
An [independent HF verification](https://huggingface.co/jobs/burtenshaw/6b22e2030b2303e8158c5bb4)
reproduced the reported scores and intervals from the exported rows. It
also verified 936 distinct job IDs across the 804 held-out runs, 24
supplementary development trials and 108 reversed-order audits. Additional
recovery and collection jobs are outside that count. The
[office and analysis tests](https://huggingface.co/jobs/burtenshaw/6b22e12a0b2303e8158c59ec)
and [simulator tests](https://huggingface.co/jobs/burtenshaw/6b22e12b0b2303e8158c59f1)
passed all 24 cases. A [separate shell check](https://huggingface.co/jobs/burtenshaw/6b22e12becc075d8acb61221)
exercised the file tools, simulator bridge, Python subprocesses and isolation.
