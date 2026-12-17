# Which mini-kwe changes helped?

> These historical runs used temperature zero, 4,096 output tokens and no
> retained reasoning. The [matched audit](fairness.md) covers the newer
> settings. The [browser study](browser.md) measures actual completion.

On 100 fresh Mind2Web replays, **mini-kwe scored 49.3%** versus 42.6% for its
predecessor and 43.0% for the original mini-SWE-agent. It used half as many
tokens as its predecessor. The office agent saved files on **31 of 32 tasks**,
up from 28. In simulated workflows, the best results came from keeping the
native API tools and increasing Qwen's reasoning effort from `none` to `low`.

[Interactive results](toolscomparison.html) · [Paired scores](toolscomparison.json) · [Run record](toolscomparison_run.json) · [Reproduction guide](../docs/tool-study.md)

## Frozen comparison

Each row compares three agents on identical tasks. The last two columns give
the new agent's advantage in percentage points with a 95% paired bootstrap
interval. The first three rows used tasks unseen in the earlier evaluation and
in this round's development. AutomationBench reuses the 24 public tasks outside
the six used for development.

| Measure | Tasks | Original mini-SWE-agent | Previous mini-kwe | New mini-kwe | Change vs previous | Change vs original |
|---|---:|---:|---:|---:|---:|---:|
| JobBench Easy weighted rubric | 32 | 44.7% | 58.7% | 62.9% | +4.2 [−6.2, +14.7] | +18.2 [+5.3, +31.4] |
| Mind2Web first action | 100 | 27.0% | 23.0% | 29.0% | +6.0 [0.0, +13.0] | +2.0 [−5.0, +9.0] |
| Mind2Web mean replay accuracy | 50 | 39.6% | 43.7% | 47.0% | +3.3 [−1.9, +8.7] | +7.4 [+1.8, +13.3] |
| AutomationBench all checks passed | 24 | 25.0% | 25.0% | 16.7% | −8.3 [−20.8, 0.0] | −8.3 [−29.2, +12.5] |
| AutomationBench partial credit | 24 | 64.1% | 67.1% | 61.2% | −5.9 [−17.4, +3.4] | −2.9 [−21.0, +14.9] |

Every interval against the previous mini-kwe includes or touches zero.
Individual scores vary even at temperature zero. This single run per agent
supports a stronger claim about delivery and efficiency than about the size
of the scoring gains. The [earlier comparison](upstream.md) used different
office and web samples. Comparing these rows with that table would confound
agent changes with task difficulty.

## What the traces showed

### Office work

The new default, [publisher](../src/minikwe/analyst.py), previews two rows
per table, finds passages across reference documents and can export SQL
results to CSV, multiple workbook sheets or tables embedded in reports.
After a truncated response or 14 turns without a saved file, the agent
temporarily narrows the available tools to saving work. It returns to the
full tool set after recovery.

The [trace audit](toolstraces.json) found 22 tasks using evidence search, seven
successful exports on five tasks and 32 calls using the temporary drafting
setting. The agent produced files on four tasks where its predecessor saved
none and missed one where the previous agent delivered. The number of
perfect rubric scores fell from three to two. Task-level scores rose on 14,
tied on three and fell on 15.

Tasks on which only one agent saved files account for **3.95 of the 4.18
points gained** over the previous mini-kwe. Where both saved files,
publisher scored 66.4% versus 66.1% over 27 tasks. Against the original
agent, publisher scored 62.9% versus 65.0% on the 22 tasks where both
submitted files. These subsets depend on the agents' behavior. They help
explain the overall scores but cannot establish a causal effect on quality.
See the [submission breakdown](toolsverified.json) and
[HF audit](https://huggingface.co/jobs/burtenshaw/6b22ed19ecc075d8acb6363d).

JobBench uses the published weighting rule with a text-only judge running
the same Qwen model. Each block requires all its criteria. Empty submissions
earn zero. Grading cannot check visual layout or recalculate a workbook.
Reversing the rubric order and regrading the exact same submissions reduced
the advantage over the previous policy to **1.2 points**. The second scores
were [60.5% for publisher](f1bofficepublisheraudit.json),
[59.3% for checkpoint](f1bofficecheckpointaudit.json) and
[46.1% for the original](f1bofficeupstreamaudit.json). These are proxy scores.
None of the 32 tasks required external search.

### Web actions

[Guide](../src/minikwe/navigation.py) shows labeled controls in page order,
a ranked shortlist and tools to locate controls or inspect their neighbors.
A [100-tree classifier](../src/minikwe/ranking.py) was trained on 557,437
sampled candidates, including 10,289 positive examples, from 909 training
tasks. At inference it sees the current page, the goal and earlier actions.
The input pools eligible IDs without indicating which is correct.

On the [development replays](tools_preparation.json), 71 of 83 correct
targets appeared in the learned top 75, versus 59 for a keyword ranking and
51 for the original first 100 controls. In the 100-task first-action test,
correct clicks rose from 13 to 17 of 73 and correct typed actions from 10
to 12 of 27. Input and output tokens fell from 524k to 377k.

On the 50 replays the agent made 135 correct decisions out of 290, up from
128. The table averages within each task first so longer tasks have no extra
weight. Perfect replays fell from two to one. Inference used 1.18M tokens
versus 1.99M previously. Replay supplies the demonstrated earlier actions at
each step. It measures decisions on recorded pages and cannot establish
live browsing success or recovery from a previous wrong action.

### Independent web comparison

We tested the same web policies on 100 further randomly sampled cross-domain
tasks from 49 sites. The [staging job](tools_preparation.json) excluded all
909 training tasks and all 346 prior web tasks. Each agent saw the same
684 recorded decisions. The [audit](webfollowup_run.json) checked all 500
trajectories and 7,661 model calls. The table shows mean accuracy per task,
the number of flawless replays, and total use across this sample.

| Policy | Mean accuracy | Flawless | Repeated calls | Tokens | Inference cost |
|---|---:|---:|---:|---:|---:|
| Original mini-SWE-agent | 43.0% | 1 | 667 | 10.95M | $0.592 |
| Previous mini-kwe, checkpoint | 42.6% | 2 | 394 | 6.51M | $0.364 |
| Keyword index, navigator | 48.4% | 3 | 42 | 4.42M | $0.241 |
| Learned index, guide | **49.3%** | **3** | 46 | 3.19M | $0.197 |
| Shorter learned list, scout | 43.7% | 2 | 35 | 1.85M | $0.118 |

Guide beat the previous mini-kwe by **6.7 points** [+3.5, +10.0] on this
fresh sample, with 41 wins, 46 ties and 13 losses. It beat mini-SWE-agent by
**6.3 points** [+2.8, +9.7]. It answered 329 of 684 individual decisions
correctly. Inference cost fell 46% versus the previous version and 67%
versus the original.

The page index, control labels and navigation instructions account for most
of the observed difference. The learned ranking and associated hint added
only 0.9 points over the keyword version [−2.1, +3.9], with 28% fewer tokens.
Scout reduced the displayed set to 35 controls and changed its instructions.
That combination saved another 42% of tokens versus guide and lost 5.6 points
[−8.8, −2.5]. We kept guide. [Full paired contrasts](webfollowup.json)
include first decisions and flawless replays.

### Simulated workflows

[Ledger](../src/minikwe/workflow.py) wraps MIME email composition and
rectangular spreadsheet updates, and searches previous API responses.
Twenty tasks used the mail helper and nine used sheet writes. The agent made
146 repeated calls versus 59 under the previous policy. In the
[failed runs](f1automationledger.json) at indices 18, 22 and 24, repeated
discovery or fetches exhausted the turn budget. All three scored zero.
This policy won on the six development tasks and then lost two full passes
on the other 24. It remains optional.

## Follow-up on reasoning effort

We varied the workflow tools and Qwen's reasoning setting in two more runs
of all 30 public tasks. The table keeps the same 24-task subset as the
original comparison. Each row represents two attempts on each task.
The public set had already informed development, so these results are exploratory.

| Workflow policy | Qwen effort | Passes by run | All checks passed | Partial credit |
|---|---|---:|---:|---:|
| Native API, verify | none | 3 + 4 | 7/48 | 62.4% |
| Custom helpers, ledger | none | 2 + 2 | 4/48 | 55.1% |
| Native API, deliberate | low | 11 + 7 | 18/48 | 78.7% |
| Custom helpers, coordinator | low | 5 + 11 | 16/48 | 75.1% |

With the same native tools and instructions, low reasoning gained **22.9
points** on complete workflows [+4.2, +41.7] and 16.2 points on partial
credit [+5.7, +27.3]. Repeated calls dropped from 172 to 17. Both the token
total (36.2M to 19.3M) and reported inference charge ($0.87 to $0.72)
fell. The two attempts were averaged per task before resampling the 24 tasks.

In a separate comparison with all agents on low reasoning, deliberate passed
**9/24** versus **4/24** for mini-SWE-agent and **5/24** with just the
new mail and cell helpers added to deliberate. The difference from the
original agent was +20.8 points [0.0, +41.7]. Mean partial credit was
80.9% versus 61.2% [+3.6, +35.7 points]. Across all 30 public tasks,
including development, the pass counts were 11, 6 and 8 respectively.
[All runs, per-domain scores and contrasts](workflowfollowup.json) include
the additional test of pausing repetitive searches.

## Protocol and exclusions

All trials ran on Hugging Face Jobs with `Qwen/Qwen4-35B-A3B:deepinfra`
through HF Inference Providers. The [upstream adapter](../src/minikwe/upstream.py)
uses mini-SWE-agent 2.4.6's original DefaultAgent, shell and stock prompt with
a confined workspace and benchmark bridge. Both agents get the same task
and limits, with different action interfaces. See the [benchmark
protocols](../docs/evaluation.md) for the adapter and grading details.

The [selector](toolsselection.json) chose the strongest challenger from
development results before the primary runs. The 12 office development
tasks include eight difficult cases from the previous study. Web development
used 30 training examples outside the ranker's training shards and 16 other
cross-domain replays. The 618 primary trials use one archived source
revision. The [trace check](toolstraces_run.json) audited 6,900 model calls
and 446 task prompts per arm. Intervals use 10,000 paired task resamples
with seed 20261216. They exclude provider and judge variability across
new runs and have no correction for multiple comparisons.

The initial office runtime lacked AES support for a PDF on task 38.
We excluded the full 96-job office cohort, installed the missing dependency
and reran all three policies on all 32 tasks. Only the `f1boffice` rows enter
the results. In the replacement cohort, the original agent saved a malformed
workbook for task 48. We [graded the existing file](regrades.jsonl) as empty
after checking its missing package manifest. The agent got no extra attempt.
A failed HTTP 520 request in the first workflow follow-up was retried without
changing the task or configuration. Its previous job ID remains in the manifest.

The CLI default now points to the tested publisher policy. The default later
became `publisherkeep` ([tool study](../docs/tool-study.md)). After the office
run we also changed long-line search excerpts to keep the matched text in
view. A regression test covers this fix. The reported office scores predate
that adjustment.

The [verification job](toolsverified_run.json) reconciled **1,956 distinct
trial and audit records** and recomputed the paired statistics from the
sanitized exports. The [accounting](toolsverified.json) covers 25,675 model
calls, 394.5 million tokens and $12.24 of reported inference. These figures
exclude HF Jobs compute, storage, failed calls, excluded cohorts and setup.
Full trajectories, task materials and generated documents remain in the
private HF bucket.
