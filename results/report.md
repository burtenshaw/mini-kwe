# What changed when mini-kwe checked its work

> This historical study used temperature zero, a 4,096-token output cap and
> no retained reasoning. See the [settings-matched audit](fairness.md)
> and [verified browser completion](browser.md) for the later comparisons.

The strongest result was on office tasks. **The selected policy saved files
more often.** In 27 held-out JobBench Easy tasks it left three submissions
empty. The basic policy left 17 empty. The result is specific to these tasks,
the file tools and a text-only proxy judge.

We forked [mini-SWE-agent at 04d809c](https://github.com/SWE-agent/mini-swe-agent/tree/04d809ceab9df28f9adaed044884180159172930).
Both arms used its loop with the same new tools. Basic is a general instruction
baseline. These comparisons measure policy changes within mini-kwe. They cannot
tell us how much the new tools improved over the upstream software engineering agent.

See the [separate mini-SWE-agent comparison](upstream.md) for a direct
test of the original shell agent against the selected mini-kwe policies.

## Held-out results

Each pair used the same task and code archive, with Qwen/Qwen4-35B-A3B through
HF Inference Providers on DeepInfra. The last column gives the change in
percentage points with a 95% paired bootstrap interval.

| Measure | Tasks | Basic | Selected | Change [interval] |
|---|---:|---:|---:|---:|
| AutomationBench all checks passed | 24 | 16.7% | 20.8% | +4.2 [−12.5, +20.8] |
| AutomationBench mean partial credit | 24 | 65.3% | 65.7% | +0.4 [−14.6, +15.3] |
| JobBench Easy weighted proxy | 27 | 27.4% | 58.7% | +31.3 [+18.9, +44.5] |
| Mind2Web first decision | 100 | 22.0% | 24.0% | +2.0 [−5.0, +10.0] |
| Mind2Web mean replay accuracy | 50 | 46.1% | 56.2% | +10.1 [+3.5, +16.7] |

[Chart](comparison.html) · [Paired statistics](summary.json) · [Protocol and limitations](../docs/evaluation.md)

### Why the office score moved

The checkpoint policy uses low reasoning effort, file-specific instructions,
reminders at turns 10, 20 and 27, and a final check for missing files.
The changes were evaluated together. No single component gets causal credit.

- The candidate beat basic on 18 tasks, tied on six and lost on three. It
  earned all rubric blocks on 4/27 tasks, up from 2/27. An average score of
  58.7% therefore does not mean 58.7% of tasks were fully correct.
- Basic requested 129 repeated tool calls. Checkpoint requested 23. Its 52
  files passed 188 of 303 weighted blocks and 831 of 1,094 binary criteria.
  Basic produced 22 files and passed 107 blocks and 416 criteria.
- The model used 8.56 million tokens with checkpoints and 25.61 million with
  basic, including judging. Yet summed model time rose from 2,794 to 3,422
  seconds. Concurrent jobs make this different from elapsed study time.
- Three checkpoint runs ended with truncated responses and no files. The
  administration and research tasks at indices 51 and 53 made 36 and 26 SQL
  requests respectively. The training task at 60 used only four reads.
  Shorter retrieval alone would not have fixed all three.

All three failed primary judgments were malformed model responses. The original
files stayed fixed. Two submissions for task 20 and the checkpoint submission for
21 were [regraded](regrades.jsonl) with stricter handling of malformed batches.
All 54 submissions received scores, including the empty ones. No extracted
evidence hit the 80,000-character judge cap. The judge shares the agent’s model
and cannot assess visual layout or recompute Excel formulas.

In an [order-sensitivity audit](audit.json), we reversed the rubric blocks and
regraded the same 54 submissions. The alternative ordering changed 6 of 303
basic block verdicts and 14 of 303 checkpoint verdicts. The scores became
27.9% and 61.5%. The ranking survived the change. The absolute scores still
depend on the judge. Reversing blocks also changes which ones share a prompt,
and this audit does not measure agreement with human graders.

### Why checking the API calls still matters

The verification policy produced three new strict passes and lost two. It
improved partial credit on 13 tasks, tied on two and fell on nine. The intervals
allow both material improvement and material regression. Use the public score as
a diagnostic only. The private leaderboard uses different tasks.

[Workflow traces](patterns.json) show why an answer and a completed task are
different signals.

- On the sales outreach task at index 12, verification requested the same
  simulated Slack GET 844 times. It made no updates and scored zero. The
  baseline made 11 write requests and earned 73.0% partial credit.
- At index 18, basic repeated one schema search 38 times and made no changes.
  Verification made three write requests and passed every scored check.
- On the overdue-finance task at index 22, basic hit the turn limit after
  making seven write requests. The simulator still awarded full credit.
  Verification also hit the limit and scored zero.

A write request here is a simulated non-GET/HEAD API call. The count alone
does not establish that it succeeded. The native assertions check the outcome.

### What the web agent missed

On 100 first decisions across 44 sites, checkpoint chose the right operation
74 times and the right element 42 times. Only 24 predictions matched the full
action including any required input. Both policies got 11 of 65 clicks correct.
Typing rose from 11 to 13 of 35. Four snapshots had no positive candidate.
Those four remain in the denominator. The agent improved on eight tasks and
regressed on six. Token use fell from 1,075,958 to 673,632. Repeated requests
fell from 55 to zero.

We also replayed 310 decisions from 50 different tasks on 31 websites.
The model saw each recorded page and the correct preceding actions, regardless
of its own earlier predictions. Checkpoint got 173/310 actions right (55.8%)
against 136/310 (43.9%). Giving each task equal weight produced the 56.2%
and 46.1% in the table. The gain came from clicks, up from 102 to 141 correct
out of 257. Correct typing fell from 29 to 27 out of 47. Both got five of six
selections right. The selected policy took more model calls on this longer
diagnostic and reached the eight-call cap on 12 decisions, against seven for
basic. Only four checkpoint tasks and three basic tasks had every step right.
The recorded states do not test recovery after a wrong click or successful
execution on live sites.

## Optimization record

[Development scores](selection.json) cover five policies and 22 tasks. The
controller selected verification for automation and checkpoints for office
and web work. A separate candidate called focus added query feedback without
changing the reasoning budget. It scored 19.0% on office development tasks.
The trace showed the model repeating searches even after the duplicate
warning. One basic run repeatedly compared CSV strings with numbers. Casting
the column to REAL changed the query from no matches to the 200-row display
limit. The next candidate combined that hint with an explicit opportunity to
save files before the turn budget ran out.

### Diagnostics after looking at the results

On all 30 public AutomationBench tasks, including six used in selection,
basic passed 7/30 and verification passed 8/30. The
[budgeted variant](bounded.json) capped tool requests at 120 and blocked
duplicates. It also passed 8/30, with four new passes and four lost passes
relative to verification. Mean partial credit fell from 69.4% to 65.8%.
The model requested 34 exact repeats across the 30 runs, down from 914.
The guard blocked 14 calls. It permits a fresh read after a write attempt.
On task 12 it finished in 19 turns and earned 48.6%. On task 18 it fell
from full credit to 14.3%. Retain the guard as an experimental policy.

The [recovery experiment](recovery.json) reran only the three truncated
office tasks. An increased token cap after truncation coincided with one
partial file and 11.1% on task 51. Task 53 still scored zero. Task 60 scored
88.2% but never triggered recovery, so its improvement illustrates run-to-run
variation. These targeted reruns do not replace any primary score.

## Reproducibility

The [HF verification job](https://huggingface.co/jobs/burtenshaw/6b22b49b3772af0d27bd8f49)
reproduced the selections and paired scores from the sanitized records.
The [ledger](verified.json) covers 545 separate agent trials, comprising
110 development runs, 402 paired evaluation runs and 33 later diagnostics.
The 54 order audits used saved files. Together they account for 6,142
recorded model calls, 125,015,942 provider tokens and $3.10 in HF-reported
inference charges. This excludes compute, storage, route checks and CLI smoke
tests. The 125 million tokens are traffic on the external Qwen deployment,
including repeated input context. They are separate from the coding session.

The [office and evaluation tests](https://huggingface.co/jobs/burtenshaw/6b22b4513772af0d27bd8eb4)
passed 21 cases and the [simulator tests](https://huggingface.co/jobs/burtenshaw/6b22b45192075b011530f34c)
passed two more. Use `python cloud/verify_results.py` from the repository root
to check the exported statistics without another model call.

Each batch has a JSONL job manifest and a JSON array of sanitized trial
summaries. The manifests map task indices and policies to HF job IDs and SHA-256
source archive hashes. The original office import failures are preserved in
[officedev.jsonl](officedev.jsonl). They failed before inference. The replacement
development batch is [deskdev.json](deskdev.json). The raw traces, starter data
and submissions remain in the private bucket. The [literature review](../docs/knowledge-review.md)
explains the design and the [evaluation guide](../docs/evaluation.md) gives rerun commands.
