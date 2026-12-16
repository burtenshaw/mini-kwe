# Comparing mini-kwe and mini-SWE-agent with the same model settings

The original shell agent benefits substantially from the newer Qwen settings.
With both agents on that profile, mini-kwe's measured lead on **all 63 JobBench
Easy tasks was 4.39 percentage points**. On the 30 public AutomationBench
tasks the earlier workflow tools gained 10 points in full passes, with a wide
interval spanning zero. Adding discussion lookup increased the observed lead
to 28.33 points. All these tasks have prior development exposure. For a fresh
test of interactive web completion see the [browser study](browser.md).

## What changed in the comparison

Both use Qwen/Qwen4-35B-A3B through Hugging Face Inference Providers from
isolated HF Jobs. The shell uses the original mini-SWE-agent control loop and
its shell interface, with benchmark access and a model adapter. The
`upstreamkeep` adapter is from `49212cb` on `harness-knobs`. Its counterpart
in this checkout also keeps reasoning in memory for the active solve.

* **Frozen** uses temperature zero, 4,096 output tokens per call and drops
  prior reasoning. The automation comparison here uses low effort on both
  sides, including `upstreamlow`.
* **Keep** uses temperature 1, top-p 0.95 and top-k 20 in thinking mode,
  low effort, 16,384 output tokens per call and retained reasoning across
  completed turns. The [Qwen model card](https://huggingface.co/Qwen/Qwen4-35B-A3B)
  supplies the sampling choices. The numeric cap is an experiment setting.
  Office delivery can switch into a non-thinking draft mode. Recovery
  behavior, tool interfaces and instructions are part of each agent.

The inference changes are a bundle. These comparisons cannot attribute gains
to any single setting. A larger call can consume more time and money even
with unchanged per-episode caps.

The [separate harness experiment](https://github.com/burtenshaw/mini-kwe/pull/1)
compares mini-kwe with its own frozen configuration. Across all 63 JobBench
Easy tasks it reports 66.4% to 71.7%, a gain of 5.3 points [2.7, 8.0].
Deliberate went from 21 to 45 full passes in 60 AutomationBench attempts,
+40.0 points [25.0, 55.0]. The single-decision web replay showed no
detectable change. Its office comparison uses a different repeat mix from
the agent comparison below.

## AutomationBench

Each cell covers two runs of the same 30 tasks. Full completion requires
every scored assertion. The last column gives the mean fraction of assertions
passed, averaged per attempt.

| Profile and mini-kwe tools | Original full | Mini-kwe full | Difference in points (95% interval) | Original / mini-kwe credit |
|---|---:|---:|---:|---:|
| Frozen, Deliberate | 13/60 | 21/60 | +13.33 [−1.67, +28.33] | 60.82% / 73.38% |
| Keep, Deliberate | 39/60 | 45/60 | +10.00 [−3.33, +23.33] | 92.73% / 95.20% |
| Keep, Discuss | 39/60 | 56/60 | +28.33 [+13.33, +43.33] | 92.73% / 98.17% |

Discuss won on 12 tasks, tied on 17 and lost on one against the same shell
runs. That comparison crosses batches. In the [concurrent tool experiment](workflow-evidence.md),
Deliberate passed 43/60 and Discuss passed 56/60. Six failure-selected
tasks were used as a pilot. On the other 24 tasks Discuss gained 6 passes
in 48 attempts. The lookup helper and instructions changed together.

## JobBench Easy

Scores average each task's fraction of available rubric points. A perfect
submission earns every point. The first 32 tasks below are the `f1b` cohort.

| Profile and tasks | Original score | Mini-kwe score | Difference in points (95% interval) | Perfect, original / mini-kwe |
|---|---:|---:|---:|---:|
| Frozen, 32 | 45.60% | 65.56% | +19.96 [+6.35, +34.27] | 1/32 vs 6/64 |
| Keep, 32 | 71.06% | 72.61% | +1.56 [−1.34, +4.51] | 5/64 vs 8/64 |
| Keep, all 63, two runs each | 67.82% | 72.21% | +4.39 [+1.00, +8.12] | 13/126 vs 21/126 |
| Keep, all 63, all repeats | 67.82% | 71.89% | +4.07 [+0.90, +7.58] | 13/126 vs 35/220 |

The two-run result combines `publisherkeep` on the first 32 with its
lean-core equivalent `adaptive` on the other 31. Mini-kwe won on 37 tasks,
tied on six and lost on 20. The perfect-score rate increased by 6.35 points
[+0.79, +12.70]. Including the third mini-kwe run on the 32 tasks and the
third and fourth on the other 31 gives 37 wins, two ties and 24 losses.
With repeats averaged within task, the perfect-score difference becomes
+5.16 points [−0.26, +10.98]. The original frozen comparison on 32 tasks
has only one shell repeat.

In the additional four-run prompt test on the latter 31 tasks, asking for
concise writing with complete facts scored 73.64% versus 72.10% for
`adaptive`, a difference of +1.54 points [−1.70, +4.96]. The evidence
doesn't establish an improvement. See the [office retest](office-keep.md)
and [table tools](otreport.md) for separate follow-ups. A second
[table experiment](oxreport.md) saved 11.5% in inference cost on the
28 tasks outside its pilot, with a 2.30-point score decline [−6.40, +1.63].

## Evidence and limits

[The audit](../cloud/fairness.py) checked [988 private trial exports](fairness.json)
in HF Job `6b231afcecc075d8acb704f5`. It reconciled result identifiers,
scores, pass status, model and token caps, checked the office score against
rubric totals and compared task and fixture identifiers across arms. The
older records don't attest every sampling field on every request. Settings
also rely on the archived implementations. The audit uses the recorded
grades, including repaired judge failures. It does not independently judge
the submissions or prove that a provider honored every sampling parameter.

Intervals use 10,000 paired task resamples after averaging repeats within
task. They describe task variation and omit deployment drift, judge bias,
selection from prior analyses and multiple testing. The original and
mini-kwe cohorts were run at different times. No shell comparator from one
profile should be used to estimate a tool effect from a different profile.

To re-audit these existing batches with access to the private bucket, use a
fresh output name with the [HF setup](../docs/evaluation.md).

```bash
PYTHONPATH=cloud python -c 'from tool_report import analyze; analyze("fairnesscheck", {}, worker="fairness")'
```
