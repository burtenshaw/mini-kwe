# Model settings and a lean core

The [tool study](tools.md) left mini-kwe with three recommended policies:
`publisher` for office work (JobBench), `guide` for web actions (web replay)
and `deliberate` for simulated workflows (AutomationBench). All three called
Qwen4-35B-A3B at temperature 0 with a 4,096-token output cap, and the harness dropped the model's reasoning from the
history after every turn. This report shows that changing those three settings
gained more than any prompt or tool change measured so far.

Switching to the settings in the Qwen4 model card raised AutomationBench
all-check passes from 21/60 to 45/60 and the JobBench Easy rubric score from
65.6% to 72.6% on matched tasks. Web replay accuracy showed no detectable change. The same
settings lift the original mini-SWE-agent even more, which shrinks
mini-kwe's measured JobBench lead over it to a few points. The report
then describes a lean core, built on branch `harness-knobs`, that makes these
settings the default, replaces 22 named policies with option sets and cuts
`agent.py` from 480 to 207 lines.
It ends with the failures that remain, and the JobBench section reports a
set of ablations that test which office safeguards still matter.

[Trial rows, first AutomationBench run](hk1auto.json) · [Analysis script](../cloud/knob_report.py) · [Lean core](https://github.com/burtenshaw/mini-kwe/blob/7360274/src/minikwe/agent.py) · [Arms](https://github.com/burtenshaw/mini-kwe/blob/7360274/src/minikwe/config.py)

## Where the turns went

The first evidence came from the usage records of the frozen office
comparison ("frozen" means unchanged from the tool study). Every model call that stopped at the output cap (`finish=length`) had spent
all 4,096 completion tokens on reasoning and returned no tool call and no
text. This happened on 6 of 32 `publisher` tasks and 8 of 32 tasks for
`checkpoint`, the previous default policy. In `deliberate`, the same event
ended the episode, because the agent treated a reply without tool calls as a final answer. Seven of the eight
non-submitted `deliberate` episodes in the matched runs below ended this way.

To find the cause, the exact context of one cut-off call (JobBench task 3)
was resent to the HF Inference Providers router three times under five
settings. Table 1 shows the results. The reasoning tails show the model adding long columns of bid
amounts by hand instead of calling `query`.

*Table 1. Replays of one cut-off office call. "Card" sampling is the model
card's thinking-mode setting: temperature 1.0, top_p 0.95, top_k 20.*

| Sampling | Reasoning effort | Output cap | Replies with a tool call |
|---|---|---:|---:|
| Greedy (temperature 0) | low | 4,096 | 0 of 3 |
| Greedy | low | 16,384 | 2 of 3 |
| Card | low | 4,096 | 1 of 3 |
| Card | low | 16,384 | 3 of 3 |
| Card | high | 16,384 | 1 of 3 |

The [Qwen4-35B-A3B model card](https://huggingface.co/Qwen/Qwen4-35B-A3B)
recommends card sampling in thinking mode and temperature 0.7, top_p 0.8,
top_k 20 and presence_penalty 1.5 without thinking. It asks for "adequate
output length" in agentic tasks. It also states that `preserve_thinking` is on
by default, which means the chat template expects earlier reasoning to stay in
the conversation. The HF router returns reasoning in a `reasoning` field and
accepts the same field on assistant messages. mini-kwe kept only `content`
and `tool_calls`, so every earlier turn reached the model with an empty
reasoning block.

## Matched runs

Each comparison below runs every arm (one policy or settings variant under
test) on the same tasks with the same tools,
prompts, step limits and grading. The bracketed ranges are 95% paired
bootstrap confidence intervals (CI), which resample the per-task differences
between two arms 10,000 times after averaging repeats within each task. Three arms
add settings cumulatively on top of the frozen policy:

- **card**: card sampling, a 16,384-token cap, and a short retry message
  after a reply that is cut off before any tool call, instead of exiting
  (frozen `publisher` already retried)
- **keep**: card, plus the earlier reasoning returned to the model
- **high**: keep, plus reasoning effort `high` instead of `low`

The sections cover the two benchmarks where the settings helped, the web
replay where they did not, and a control run with the original
mini-SWE-agent.

### AutomationBench

AutomationBench runs 30 public tasks against simulated SaaS APIs and counts a
task as passed only if every scripted check passes. Table 2 pools two runs
per arm. A third run of the keep settings through the lean core passed 19/30.

*Table 2. AutomationBench, 30 tasks × 2 runs. Exits counts episodes that
ended as Truncated or Empty instead of Submitted.*

| Arm | All checks passed | Partial credit | Change in pass rate [95% CI] | Exits | Cost per 60 |
|---|---:|---:|---:|---:|---:|
| deliberate (frozen) | 21/60 | 73.4% | | 8 | $0.74 |
| + card | 27/60 | 84.3% | +10.0 [−5.0, +23.3] | 0 | $0.90 |
| + keep | **45/60** | **95.2%** | **+40.0 [+25.0, +55.0]** | 0 | $0.84 |
| + high | 47/60 | 95.6% | +43.3 [+28.3, +58.3] | 0 | $0.92 |

Keep had higher partial credit on 23 tasks and lower on 1. Card alone removed every
cut-off exit but gained little else. Returning the reasoning accounts for
most of the gain. Effort `high` added two passes, which is within run-to-run
variation, at 9% higher cost. All 30 tasks informed earlier development,
so these results are retests. The settings come from the model card, not from
tuning on these tasks.

### JobBench Easy

JobBench tasks ask for office deliverables from a folder of reference files.
A text-only Qwen judge scores them against weighted rubrics. Table 3 uses the
32 tasks of the frozen office comparison, two runs per arm. Two judge replies
with malformed JSON were regraded from the saved files with
[regrade.py](../cloud/regrade.py). The agent got no second attempt.

*Table 3. JobBench Easy, 32 tasks × 2 runs. LimitsExceeded counts trials
stopped by the step or cost limit.*

| Arm | Weighted score | Change [95% CI] | Tasks better/worse | LimitsExceeded |
|---|---:|---:|---:|---:|
| publisher (frozen) | 65.6% | | | 3 |
| + card | 69.9% | +4.3 [+0.7, +8.4] | 18/8 | 5 |
| + keep | **72.6%** | **+7.1 [+3.2, +10.9]** | 22/6 | 1 |

A third run of the keep settings through the lean core scored 69.8%.

The failure analysis in [What remains](#what-remains) used these 32 tasks.
The remaining 31 Easy tasks were kept out of it and serve as a check on
both the keep settings and two ablations that the analysis suggested. Table 4
gives the results. **facts** adds one generic instruction to the default:
concise means no filler, not fewer facts. **bare** removes the office
safeguards: the forced save step, the turn reminders, the inventory check,
duplicate suppression and the hint after an empty query result. It keeps the
retry after a cut-off reply.

*Table 4. JobBench Easy, the 31 tasks outside the analysis, × 2 runs.
Perfect counts trials that passed every rubric block.*

| Arm | Weighted score | Change vs publisher [95% CI] | Change vs default [95% CI] | Perfect |
|---|---:|---:|---:|---:|
| publisher (frozen) | 67.3% | | | 10/62 |
| default (keep) | 71.8% | +4.5 [+0.4, +8.3] | | 13/62 |
| + facts | 74.4% | +7.1 [+1.7, +12.9] | +2.6 [−1.7, +7.3] | 13/62 |
| bare | 70.1% | +2.9 [−2.6, +8.2] | −1.7 [−6.0, +2.6] | 7/62 |

The keep settings hold on the 31 tasks outside the analysis. Across all 63 Easy tasks, counting
the lean-core run with the two keep runs on the first 32, they score 71.7%
versus 66.4% for frozen `publisher`, +5.3 points [+2.7, +8.0], better on 39
tasks and worse on 17. Removing the safeguards cost perfect
scores, −9.7 points [−19.4, −1.6], so they stay. Two more runs of facts and
the default, four in all, narrowed the facts lead to +1.5 points [−1.7, +5.0]
at 16% more tokens per trial. It stays an optional arm and is not part of the
default.

Two further runs on the same 31 tasks tested a larger reasoning budget
against two new runs of the default (71.8%). Effort `high` scored 72.1%, +0.3
points [−3.7, +3.9], at 14% more cost per trial. A 32,768-token cap scored
71.2%, −0.6 [−4.6, +3.4]. The remaining office failures do not come from a
short reasoning budget, so the default keeps effort `low` and a 16k cap.

### Web replay

Web replay asks for the next action on recorded Mind2Web pages, given the
demonstrated earlier actions. Each decision is a short episode of its own,
so there is little reasoning to carry between turns. Table 5 compares `guide`
with the lean core's default on the 100 fresh tasks of the tool study's
independent web comparison.

*Table 5. Web replay, 100 tasks, 684 recorded decisions.*

| Arm | Mean accuracy | Change [95% CI] | Tasks better/worse | LimitsExceeded |
|---|---:|---:|---:|---:|
| guide (frozen) | 48.2% | | | 5 |
| default (card + keep) | 47.7% | −0.5 [−2.6, +1.5] | 17/18 | 1 |

The new settings made no detectable difference here. HF marked 12 trials complete
without saving their outputs. They were rerun with the same source revision
before any comparison.

### The original agent with the same settings

Every earlier comparison with the original mini-SWE-agent used the same
three settings for the baseline: greedy decoding, a 4,096-token cap and
dropped reasoning. The original agent is a bash-only loop, and it suffered
more from those settings than mini-kwe did. An `upstreamkeep` arm runs the
unchanged original agent with card sampling, a 16k cap and kept reasoning.
Table 6 compares both agents under each setting.

*Table 6. The original mini-SWE-agent and mini-kwe on identical tasks.
AutomationBench uses two runs per arm. The frozen JobBench row has one run of
the original agent on the 32 tasks of Table 3. The keep rows have at least two
runs per arm. The all-63 mini-kwe figure also counts the lean-core run on
the 32 tasks and all four default runs on the other 31.*

| Measure | Settings | Original | mini-kwe | Change [95% CI] |
|---|---|---:|---:|---:|
| AutomationBench passes | frozen | 13/60 | 21/60 | +13.3 [−1.7, +28.3] |
| AutomationBench passes | keep | 39/60 | 45/60 | +10.0 [−3.3, +23.3] |
| JobBench score, 32 tasks | frozen | 45.6% | 65.6% | +20.0 [+6.4, +34.3] |
| JobBench score, 32 tasks | keep | 71.1% | 72.6% | +1.6 [−1.3, +4.5] |
| JobBench score, all 63 tasks | keep | 67.8% | 71.9% | +4.1 [+0.9, +7.6] |

The model settings alone lift the original agent by 43.3 points of pass rate
[+30.0, +58.3] on AutomationBench, with higher partial credit on 25 tasks and lower on none, and
by 25.5 points [+13.3, +38.6] on the 32 JobBench tasks. Its office exits from
repeated format errors and step limits fall from 12 of 32 trials to 1 of 64.
Under matched settings, mini-kwe leads by 4.1 points across all 63 JobBench
tasks, and its AutomationBench lead is not significant. On JobBench, the
earlier leads of about 20 points mostly measured the baseline's settings
rather than what mini-kwe's tools and prompts add. On AutomationBench the lead
changed little, from 13.3 to 10.0 points, and is not significant under either
setting. These figures use `deliberate` and `deliberatekeep`. With discussion
lookup, `discusskeep` led the original agent by 28.33 points [+13.33, +43.33]
on the same 30 tasks ([settings-matched audit](fairness.md)).

## Why kept reasoning matters

Qwen4 keeps its earlier reasoning in the conversation by default
(`preserve_thinking`). When
the harness removes it, the model sees a sequence of tool calls without the
plan that produced them, and it has to reconstruct that plan from tool
outputs at every step. Other model developers report the same effect.
MiniMax measured τ²-bench at 87 versus 64 and BrowseComp at 44.0 versus 31.4
when M2 kept its earlier reasoning
([MiniMax](https://www.minimax.io/news/why-is-interleaved-thinking-important-for-m2)).
The [DeepSeek-V3.2 report](https://arxiv.org/abs/2512.02556) found that
discarding reasoning when tool results arrive forces the model to re-reason
through the whole problem at each tool call.

The office traces show what the model does with the extra context. Kept
reasoning made up 14.5% of keep's prompt tokens, about 10,000 tokens by step
20. Keep episodes finished in fewer steps (16.4 versus 17.8) and carried less
tool output, so the prompt cost per trial was the same as the frozen arm.
The extra cost comes from longer replies: completion tokens rose from 0.86M to
1.28M over 64 trials.

## A lean core

The old `agent.py` branched on the policy name in ten places. Losing
policies from earlier rounds stayed in the code because every comparison
needed them by name. The lean core keeps one agent and moves every mini-kwe
variation into data. This section describes the core as built on branch
`harness-knobs` (commit 7360274) and how it was checked against the old code.
`main` did not adopt the lean core. It moved prompts and options into
`config.py` (9259286) and keeps reasoning out of saved traces (7a684ec), but
it keeps every policy name. Run this section's arms from 7360274 on branch
`harness-knobs`.

### One agent, option arms

The agent's instructions and safeguards now follow the tools it receives.
Write tools add the office instructions and the delivery safeguards, a page
index adds the navigation instructions, and API tools add the verification
instructions. Every mini-kwe experiment is a dictionary of options in
[config.py](https://github.com/burtenshaw/mini-kwe/blob/7360274/src/minikwe/config.py), the same way upstream mini-SWE-agent
expresses variants as YAML configs. The original-agent arms (`upstream`,
`upstreamlow`, `upstreamkeep`) are still selected by name in
[upstream.py](https://github.com/burtenshaw/mini-kwe/blob/7360274/src/minikwe/upstream.py) and `evaluate.py`. The default arm, `adaptive`, is the empty
dictionary. The frozen arms that new comparisons still need are one line
each, for example `"publisher": FROZEN | dict(retry=True)`. Table 7 compares
line counts before and after.

*Table 7. Lines of code in src/minikwe before and after.*

| File | Before (9724ae2) | After |
|---|---:|---:|
| agent.py | 480 | 207 |
| config.py | 0 | 80 |
| workflow.py | 167 | 0 |
| Other modules | 1,453 | 1,423 |
| **Total** | **2,100** | **1,710** |

Seventeen policy names are gone: arms that lost earlier comparisons and
aliases of the kept ones. The workflow helpers, the request budget and the
review turns went with them. They remain
runnable from their archived source revisions, because every HF trial
records the hash of the source archive it ran. The launcher now rejects a
retired arm name unless the caller passes such a revision.

### Checking equivalence

A scripted replay feeds fixed model replies through the last revision before
the lean core (050b204, which adds the card, keep and high variants to
9724ae2) and through the new code, and records every router payload. All 17 cases match byte for byte,
including `publisher`, `checkpoint`, `basic`, `deliberate`, `guide` and the
card, keep and high variants. Tests pass in the office and automation
runtimes on HF Jobs. Because the keep arms and the default send identical
payloads, the third keep run above doubles as a live run of the new core. It scored
below both earlier keep runs (19 versus 25 and 20 passes, 69.8% versus 72.4%
and 72.8%), so it shows that the core runs but cannot detect small differences.

## What remains

Two failure analyses read every keep trace from the matched runs. The
office analysis labeled each failed rubric criterion. The workflow analysis
replayed the 100 failed AutomationBench trials from all four arms into a
fresh simulator, which reproduced the recorded score in 96 of them. Each subsection
summarizes what one analysis found.

### Office deliverables

Under keep, 311 of 2,618 rubric criteria failed. The largest category is a
source fact left out of the deliverable, which accounts for 39% of the lost
weight. In 33 of 48 such misses with a concrete value, every such value appeared
in a tool output, and in 25 of those at least one also appeared in the kept
reasoning. Thirty
of the 32 prompts ask for concise output, and the agent tends to meet that by
writing averages or summaries instead of the values. Missing analytic
statements cost another 17%. The `facts` arm in Table 4 targets both.

The rest splits across wrong computed numbers (12%), placeholder files from
one task whose data the tools could not load (9%), facts taken wrongly from
a source (9%) and scope errors (8%). The analysis found three tool gaps:

- Delimited `.txt` data files never become SQL tables, so task 48's two 7 MB
  ledgers produced placeholder sheets.
- Inventory samples show only the first 16 columns. In task 24 the needed
  column was number 49, and the agent then reported it as empty.
- Task 28's inventory exceeds the 24,000-character tool output cap on every call.

Six keep trials still produced a reply of 16,384 reasoning tokens with no
output. Those trials scored 0.46 on average, against 0.75 for the rest.

### Simulated workflows

Under keep, 15 of 60 AutomationBench trials failed. None stopped early, and
none sent duplicate writes. Call volume does not separate passes from
failures. The common pattern is an unread source that holds the deciding
instruction, usually a chat channel or a later message in a thread. On the
tasks that hide such an instruction, trials that read it before their first
write passed 16 of 16, and trials that did not passed 0 of 14. Two tasks fail
in every arm because no run ever opened the channel that matters.

A gate that forces this reading before the first write could recover several
of these failures. It is not part of this branch. AutomationBench has no
unused tasks to test it on, and a fix chosen from failures on the same 30
tasks would not show whether it generalizes.

## Cost and time

Table 8 gives the inference cost and the time spent in model calls per
trial, which excludes tool execution. The office figures include the judge.

*Table 8. Cost and time per trial, keep versus frozen.*

| Suite | Frozen cost | Keep cost | Frozen time | Keep time |
|---|---:|---:|---:|---:|
| AutomationBench | $0.012 | $0.014 | 73 s | 87 s |
| JobBench Easy | $0.018 | $0.021 | 103 s | 153 s |
| Web replay | $0.0018 | $0.0019 | 15 s | 17 s |

Kept reasoning costs about 15% more per trial on both benchmarks. The
longest keep trial spent 345 seconds in model calls, against the
1,200-second wall limit.

## Limitations

Five limitations apply to these results: task reuse, run-to-run variation,
the judge, a single model and provider, and rerun or regraded trials.

- AutomationBench has only 30 public tasks and all of them informed earlier
  development. JobBench Easy has 63 tasks and all of them were used before.
  The settings were chosen before these runs, from the model card and, for the
  16,384-token cap, the Table 1 replays of one call from JobBench task 3. This
  limits but does not remove this concern.
- Card sampling makes runs vary more. The keep arms scored 25, 20 and 19
  passes in three AutomationBench runs. Claims rest on paired comparisons
  with at least two runs per arm.
- JobBench scores come from a text-only judge running the same Qwen model. It
  cannot check layout or recalculate workbooks.
- Every result uses one model through one provider. Other providers may
  ignore the `reasoning` field on input.
- HF Jobs occasionally marked a trial complete without saving its outputs.
  Such trials were rerun with the same source revision. Four judge failures,
  two in Table 3 and two in Table 4, were regraded from the saved files.

## Reproduce

Run from a checkout of commit 7360274 on branch `harness-knobs`, which defines
these arm names, installed with `uv pip install -e .`, with
`BUCKET` set to a private HF bucket. The launcher refuses a batch ID that
already has a manifest in `results/`, so use new IDs. The launch and collect
commands submit billed HF Jobs. `knob_report.py` runs locally and prints the
paired comparison for any set of collected batches. The last line repeats the
analysis of the committed runs.

```bash
python cloud/launch.py myauto1 automation deliberate,deliberatecard,deliberatekeep,deliberatehigh $(seq -s, 0 29)
python cloud/launch.py myoffice1 office publisher,publishercard,publisherkeep 0,1,3,4,5,6,15,18,19,24,25,26,27,28,29,31,33,34,35,36,37,38,39,47,48,49,50,54,55,56,61,62
python cloud/launch.py myreplay1 replay guide,adaptive $(seq -s, 11000 11099)
python cloud/collect.py myauto1 myoffice1 myreplay1
python cloud/knob_report.py deliberate myauto1
python cloud/knob_report.py deliberate hk1auto hk2auto
```

To rerun an arm that the lean core retired, check out commit 9724ae2 or pass
its archived revision to `launch(..., revision=...)`. The second route works
only in the bucket that holds that revision's source archive.

## Summary

Three model settings held mini-kwe back: greedy decoding, a 4,096-token
output cap and a history that dropped the model's reasoning. Changing them
gained more than any tool or prompt change measured so far. The model card's sampling, a 16k cap and kept reasoning took
AutomationBench from 21/60 to 45/60 passes and JobBench Easy from 65.6% to
72.6%, at about 15% more cost. With the same settings, the original
mini-SWE-agent comes within a few points of mini-kwe on JobBench, and
mini-kwe's 6-pass AutomationBench lead is not significant. The
lean core, built on branch `harness-knobs`, makes these settings the default
and expresses every mini-kwe experiment as data. The next step is the remaining
office failure: facts the agent reads but leaves out of its deliverables.
