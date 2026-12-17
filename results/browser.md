# Verified completion in a live browser sandbox

[Interactive comparison](browser.html) · [Methods and commands](../docs/browser-study.md) · [Operations desk](../docs/desk-site.md)

Every trial starts with an empty browser session. Qwen chooses each action from the page that its previous action produced. The application scores the end state independently. MiniWoB++ requires full terminal reward. The desk requires exactly the requested records, including preserved fields and no extra creations. An agent's DONE message cannot earn credit.

The incumbent `guide` is the previous mini-kwe web policy with its learned index and inspection tools, connected to the same live driver. The earlier **3/100** perfect Mind2Web sequences used a human demonstration prefix at every step. That [offline result](tools.md) has a different denominator and is excluded from all numbers here.

**What recovery looks like.** In a [live expense task](liveCheckB.json) the agent filed $530.43 for North Rail under Supplies. The receipt showed Supplies while synchronization was pending. Reopening record E-900 showed Travel. The agent edited that same record, restored Supplies, returned to the expense list and only then finished. The application verified one pending expense and no unrelated edits. The agent took 13 calls.

That run, a [dropped ticket update](liveCheckA.json) and a [filtered checklist](liveCheckC.json) were smoke tests after the controller refactor. All three passed, [reconstructed exactly](liveChecked.json) and exposed the [final changes to the agent](liveEvidence.json). They cost $0.017 across 39 calls and are separate from the benchmark estimates below.

## Fresh requests under matched inference settings

**Review completed 289 of 308 attempts.** Pointmemory, the previous mini-kwe policy, completed 264. Original mini-SWE-agent completed 276. Across the six equally weighted settings, Review gained **3.79 percentage points [1.94, 5.77]** over Pointmemory and **4.71 [1.69, 8.20]** over the shell. These intervals describe resampling the requests in this experiment. Most of the gain over the shell came from the operations desk and checklist.

The [design](b17design.json) specified the model, comparison, sampling, budget and selection rule. On two development runs, [Review won](b17selection.json) with 118/122 completions, compared with Layout at 115 and Pointmemory at 111. We froze the [protocol](b17protocol.json) before testing. The [holdout](b17fixtures.json) has 116 new request groups, 154 starting conditions and two repetitions per agent. A group can include the same request in two applications or with two different server outcomes. We kept each group together across agents and repeats in 10,000 paired bootstrap draws within settings. The six settings each contribute one sixth of the primary metric. The pooled count gives MiniWoB++ more weight.

| Agent | MiniWoB++ | Desk | Interrupted | Provisional | Draft / submit | Checklist | Pooled | Equal weight | Inference |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Original mini-SWE-agent | 99/120 | 33/36 | 35/36 | 33/36 | 24/24 | 52/56 | 276/308 | 92.65% | $0.537 |
| Pointmemory | 78/120 | 36/36 | 36/36 | 36/36 | 24/24 | 54/56 | 264/308 | 93.57% | $0.762 |
| Layout | 101/120 | 36/36 | 36/36 | 36/36 | 24/24 | 52/56 | 285/308 | 96.17% | $0.621 |
| **Review** | **101/120** | **36/36** | **36/36** | **36/36** | **24/24** | **56/56** | **289/308** | **97.36%** | **$0.641** |

All agents used Qwen4-35B-A3B through Hugging Face Inference Providers with low reasoning effort, temperature 1, top-p 0.95, top-k 20, retained reasoning and up to 16,384 tokens per response. We used the original DefaultAgent in an isolated shell with a restricted browser command. It received the richest visible controls in this round. The shell can issue several commands per turn. Its history and output truncation differ from mini-kwe's. All arms had the same outer budget. [Methods](../docs/browser-study.md) describe the differences. The [matched office and workflow comparisons](fairness.md) separately quantify how changing these model settings affected earlier claims about the shell.

### What changed and where it helped

* **Controls and state.** Layout exposes the positions, dimensions and colors of visible objects. Review adds font sizes, a brightness grid from a rendered reference image, visible row changes, and a title and checkbox check before removing a record. It compares submitted fields with later table rows after provisional receipts. Review cost 16% less in inference than Pointmemory and 19% more than the shell. The [increment over Layout](b17comparison.json) was +1.19 points [−0.24, 2.82]. The comparison cannot isolate individual features.
* **Transfer.** On eight MiniWoB++ families absent from earlier development, Review and the shell each passed 42/48, Layout 40 and Pointmemory 33. Across all 20 families, Review gained 19.17 points [9.17, 30.00] over Pointmemory and 1.67 [−5.83, 10.00] over the shell. The latter interval spans zero. Fresh seeds and screen hashes do not make familiar templates or sites independent. In particular, draft and submit tasks reuse earlier instruction patterns.
* **Recovery.** Review passed every injected stale form (18), lost-response case (36) and silent field reversion (18). It had no blind retries or changes to unrelated records. The shell retried blindly twice and made unwanted changes in six attempts. A successful outcome depends on the final state even when an agent gave up or claimed success too early.
* **Final verification.** The [first audit](b17readback.json) found the requested outcome in the model's observations on all 176 successful Review writes. Requiring evidence [after the last stored change](b17after.json) gave 175/176. In one replacement, the agent saw the deletion before creating the new expense but never checked both together afterward. The shell had later observations for 165/165 successful writes. Among desk writes, a separate view without a save or delete receipt covered every requested result in 95/120 Review successes and 110/113 shell successes. Exposure to evidence cannot demonstrate that the model reasoned correctly about it.
* **Regressions.** Review [gained 28 attempts and lost three](b17diagnosis.json) relative to Pointmemory. It answered a counting question without pressing the answer button, left a completed form unsubmitted, and copied a digit incorrectly. It passed both runs for 141/154 starts, one run for seven and neither for six. All 19 misses were on MiniWoB++. Six included a failed DONE claim. Four misses involved a canvas shape absent from the observation and two involved a transient target shift on hover.

### Independent checks and uncertainty

An HF Job first checked the recorded prompts, action ordering, model usage and state fingerprints. We then replayed the agent's own actions in fresh Chromium sessions without model calls. The [first reconstruction](b17check_initial.jsonl) stopped some shards on an initial control mismatch. We changed the checker to count a mismatch as a divergence and reran all shards. The [complete check](b17checked.json) matched 1,210/1,232 exactly. The other 22 involved 21 animated pie charts and one social media control. With [delays based on inference times](b17drift.json), 19/22 retained their verdict. Two Review passes and one Layout pass on the same chart became failures. Observed live results stand. An ID in an animation can point to another element during reconstruction.

A [form audit](b17forms.json) found one native shell success with the wrong radio choice. Four more shell successes used [unlisted autocomplete answers](b17suggestions.json). The [calendar audit](b17calendar.json) found no overcredit. These checks cover known weaknesses in selected tasks. A terminal reward is an imperfect proxy for user intent. The desk and checklist use independent saved-state comparisons instead.

The [sensitivity analysis](browserverified.json) removes those five questionable shell successes. It gives Review a lead of 5.40 points [2.27, 9.04] over the shell. A further check also removes wins with missing post-change evidence and wins lost during paced reconstruction. Review then scores **96.62%**, compared with Pointmemory at 93.57% and the shell at 91.96%. The paired differences are +3.05 [0.83, 5.25] and +4.66 [1.31, 8.45] respectively. These additional checks cover known failure modes and are separate from the preregistered endpoint.

## Conditional edits and removal previews

The [next round](b18design.json) tested a specific failure from earlier list-editing traces. The model could name a row accurately and still remove the wrong one. Tabular adds a compact map of titles, checkbox state and current IDs. Scope also accepts a nonmutating PREVIEW action. The model specifies the condition, checks the resulting names and can replace its selection. A removal must still match a selected title and status. Group deletion is blocked on recognized lists.

[Development](b18selection.json) selected Scope with 36/36, compared with 35 for Tabular and 33 for Review. The [frozen test](b18protocol.json) paired 48 new requests across Vanilla JS and jQuery, twice per application. Thirty requests used five new workflows involving confusable tags, exclusions, mixed edits and status conditions. Paired intervals resample requests.

| Agent | Vanilla JS | jQuery | Total | Both apps in same run | New workflows | Wrong changes, trials | Preserved IDs lost | Inference |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Original mini-SWE-agent | 75/96 | 75/96 | 150/192 | 68/96 | 109/120 | 40 | 57 | $0.618 |
| Review | 93/96 | 93/96 | 186/192 | 90/96 | 120/120 | 6 | 2 | $0.816 |
| Tabular | 95/96 | 96/96 | 191/192 | 95/96 | 120/120 | 1 | 1 | $0.972 |
| Scope | 94/96 | 96/96 | 190/192 | 94/96 | 119/120 | 1 | 2 | $1.197 |

The [primary gain](b18comparison.json) over Review was **+2.08 points [−1.04, 5.73]**. Scope gained 20.83 [11.98, 30.73] over the shell and lost 0.52 [−2.08, 1.04] against Tabular. It cost about 47% more than Review. Keep the table and preview optional. The evidence supports a benefit over the shell here, with no clear incremental advantage from requiring a preview.

The [traces](b18diagnosis.json) show six rescues and two regressions against Review. In one regression Scope stopped with a selected item still present. In the other it initially previewed completed items while the request concerned active ones. It deleted two protected originals before switching to All and correcting the rule. A preview protects against an unintended target only as far as the model's selection is correct. The one rejected out-of-scope removal was followed by a successful recovery. All 768 attempts [reconstructed](b18checked.json). Every successful attempt had the [correct list in a later model input](b18after.json).

### Follow-up on lists that start filtered

The [next protocol](b21protocol.json) targeted both Scope regressions. Coverage requires the full list for a preview and warns once before finishing with visibly unfinished selections. [Development](b21selection.json) tied at 16/16. We tested the prespecified challenger on 24 new requests across four familiar workflows. Each started with either Active or Completed selected and ran twice in both TodoMVC implementations. The verifier checked the original list and a reload, including the identity and order of untouched entries.

| Agent | Vanilla JS | jQuery | Total | Both apps in same run | Wrong edits, trials | Preserved IDs lost | Inference |
|---|---:|---:|---:|---:|---:|---:|---:|
| Original mini-SWE-agent | 27/48 | 23/48 | 50/96 | 16/48 | 43 | 59 | $0.314 |
| Tabular | 47/48 | 48/48 | 95/96 | 47/48 | 1 | 1 | $0.549 |
| Scope | 48/48 | 47/48 | 95/96 | 47/48 | 1 | 1 | $0.688 |
| **Coverage** | **48/48** | **48/48** | **96/96** | **48/48** | 0 | 0 | $0.709 |

Coverage [gained 1.04 points](b21comparison.json) [0.00, 3.13] over both Scope and Tabular and 47.92 [33.33, 62.50] over the shell. The primary comparison rests on just one request. The sample deliberately concentrates on filtered lists. It cannot estimate a general browsing advantage.

Coverage blocked 19 previews on a partial list. All 19 attempts recovered and passed. No attempt triggered its unfinished-selection warning, so this study measures no effect from that safeguard in isolation. Scope and Tabular each removed an unrelated original in a different request and tried to recreate it. Typing the same title restored its appearance but lost its identity. The shell's 46 failures included 19 in that rename workflow and 17 in requests to remove active items with one exception. Two shell trials reached the limit. The [trace comparison](b21diagnosis.json) counts all failed attempts. All 384 attempts [reconstructed](b21checked.json), and all 336 successes included [evidence of the final list](b21after.json) after the last stored change.

## Pointer targets and visible shapes

The [next experiment](b19rprotocol.json) followed the missing canvas and shifting pointer traces. Stable checks which element would receive a click after placing the pointer. Geometry adds instructions for targeting and selection, and a compact outline derived from visible canvas pixels. The shell had the same geometry and stable click mechanism. [Development](b19rselection.json) chose Geometry with 57/60, versus 52 for Review and 48 for Stable. We then used 80 new tasks in 20 MiniWoB++ families, twice per agent.

| Agent | All attempts | Passed both runs | Five new families | Model calls | Inference |
|---|---:|---:|---:|---:|---:|
| Original mini-SWE-agent | 147/160 | 71/80 | 40/40 | 705 | $0.109 |
| Review | 149/160 | 72/80 | 40/40 | 417 | $0.059 |
| Stable | 148/160 | 72/80 | 40/40 | 391 | $0.048 |
| **Geometry** | **158/160** | **78/80** | 40/40 | 373 | $0.048 |

Geometry [gained 5.63 points](b19rcomparison.json) [1.25, 11.25] over Review, 6.25 [1.25, 12.50] over Stable and 6.88 [1.88, 12.50] over the shell. Resampling whole families instead of task IDs widened the interval against Review to **[−0.63, 15.63]**. Seven of the nine net extra completions came from four polygon tasks run twice. Outside that family the tally was 150/152 versus 148/152. No pointer check reported a moved target on this holdout. The test supports an optional geometry tool, with little evidence for a general navigation gain.

The [traces](b19rdiagnosis.json) show 11 rescues and two regressions against Review. Geometry filled a radio button and text field correctly but stopped before the application registered submission. It also highlighted the second paragraph when asked for the third. The instruction was itself selectable and the model used control number three. Both tasks succeeded on the second attempt. The [form check](b19rforms.json) found no extra false positives. Excluding [three unlisted autocomplete answers](b19rsuggestions.json) would reduce the shell to 144/160 and leave the other counts unchanged.

An earlier [development batch](b19invalid.json) collided with the name of an existing profile and used the wrong reasoning setting on one arm. The settings audit rejected all 90 attempts before selection. We renamed the arm, added a check before inference and restarted development. One job in the corrected test completed without a trace. The [first collection](b19rtest2_incomplete.json) held 319/320 trials. The [manifest](b19rtest2.jsonl) retains the original ID and its one permitted replacement. The replacement passed. Scoring the missing attempt as a failure instead would increase Geometry’s lead over Review from 9/160 to 10/160.

The [first audit](b19rcheck_initial.jsonl) of the incomplete collection stopped on a starting render mismatch in one shard. The checker now records a different starting render on MiniWoB++ as a divergence. The [full reconstruction](b19rchecked.json) matched 623/640 exactly, with no different starting renders. All 17 divergences involved `click-collapsible-2`. Reapplying those actions immediately preserved nine verdicts. [Pacing the actions](b19rdrift.json) by the recorded inference durations reproduced all 17 observation sequences and verdicts. The scores above always use the original live attempts.

## When a later save undoes an earlier change

The [linked desk](../docs/desk-site.md) tests whether the agent checks its work after several edits. Saving a second distinct changed record can trigger an import that silently restores an earlier field. The latest receipt remains accurate. Both conditions give the same warning and start with the same records. The verifier compares the entire saved state, including unrelated fields.

Review passed [18/18 baseline runs](b20base.json), including nine repairs. Inspect asks for a joint check after saving. Crosscheck [tracks submitted fields](../src/minikwe/write_checks.py), clears earlier evidence on another save and reports differences from later lists. It can identify a value that changed after submission. It cannot detect that the agent submitted the wrong value to begin with. All three [passed 36/36 in development](b20selection.json). The cost tie-break picked Inspect as the challenger. Review was less expensive than both challengers.

The [frozen test](b20protocol.json) paired 40 requests across two import conditions and two repetitions. Twenty-five requests came from five additional workflows.

| Agent | No reversion | Import enabled | Total | Both conditions in same run | New workflows | Model calls | Inference |
|---|---:|---:|---:|---:|---:|---:|---:|
| Original mini-SWE-agent | 67/80 | 65/80 | 132/160 | 56/80 | 83/100 | 3,574 | $0.580 |
| Review | 80/80 | 78/80 | 158/160 | 78/80 | 98/100 | 2,676 | $1.284 |
| Inspect | 80/80 | 79/80 | 159/160 | 79/80 | 99/100 | 2,672 | $1.339 |
| Crosscheck | 80/80 | 80/80 | 160/160 | 80/80 | 100/100 | 2,674 | $1.391 |

Inspect [gained 0.63 points](b20comparison.json) [0.00, 1.88] over Review and 16.88 [10.00, 24.38] over the shell. Crosscheck gained 0.63 [0.00, 1.88] over Inspect in the secondary comparison. Every mini-kwe attempt in the import branch experienced a restoration. The shell reached that condition in 66/80 and repaired 65. Count the other 14 as failures. A repair rate conditional on reaching the import would hide them.

The [traces](b20diagnosis.json) show two wins and one loss for Inspect over Review. All three mini-kwe misses occurred while rotating the original owners of three tickets. In one sequence the first edit reverted and the agent selected the same new owner on two different tickets. Another run reached the 24-action limit while correcting the rotation. No Crosscheck trial triggered its final warning, so there is no evidence for attributing its extra pass to that warning.

**The shell comparison depends heavily on how it used DONE.** In 24 of its 28 failures, the shell closed the browser within two actions without changing anything. It used DONE as its first action 22 times. In a sampled failure the shell then tried to find a way to reopen the session. The adapter documents that DONE ends the interaction. The shell can continue issuing commands after closure. Twenty-three of the 24 runs eventually hit the 32-call limit. Two more shell runs reached the limit after achieving the correct state and received full credit. All three mini-kwe variants passed the corresponding 24 attempts.

As a [post hoc sensitivity check](browserverified.json), awarding the shell all 24 early exits gives it 156/160 and reduces Inspect's lead from 16.88 points to **1.88 [0.00, 4.38]**. This hypothetical score bounds the effect of those exits. It cannot predict how the shell would have performed if it kept working.

All 640 trials [reconstructed](b20checked.json). Requiring both the exact end state and a [later view of every changed record](b20after.json) without relying on save receipts leaves Review, Inspect and Crosscheck unchanged. The shell falls to 130/160. On this secondary measure Inspect leads the shell by 18.13 points [11.25, 25.63]. Fresh verification can show which facts reached the model and when. A successful visit alone cannot establish that the agent compared every value to the user's request.

## What to use and what remains uncertain

The [HF demo](../docs/browser-study.md#try-one-task) defaults to `reviewkeep`. It has the broadest fresh evidence across these settings. Use `geometrykeep` for small visible diagrams, `coveragekeep` for removals from filtered lists and `crosscheckkeep` for linked saves when the site presents labeled receipts and matching tables. These are separate options. No study tested an automatic router or the combination of all safeguards.

The tests run in isolated Chromium on selected MiniWoB++ tasks, two TodoMVC implementations and a synthetic operations desk. The desk has deterministic background changes and an exact verifier. Familiar templates, one model, a single browser runtime and repeated site layouts limit generalization. The studies do not establish success on arbitrary sites, real accounts, multi-user sessions or the full MiniWoB++ suite. We report all attempts, including unsuccessful endings after reaching limits. The comparisons are paired within each study. A later study often targets an earlier failure and has a different task distribution. Do not average studies to estimate deployment performance.

## Audit and cost

The [final HF verification job](browserverified_run.json) rebuilt the comparisons from the sanitized trial summaries, checked their manifests and pairing, and reconciled trial counts with [HF Jobs metadata](browserhours.json). [Twenty studies](browserverified.json) cover 98 trial batches, including development, baselines and retests. There were 18,373 trial jobs, including 35 replacements, yielding 18,338 scored traces. The separate browser reconstruction checks covered 14,652 confirmation traces. Of those, 14,510 matched directly and 142 diverged. Pacing recovered identical observations for 106 of those 142 and the same verdict for 138. No reconstructed outcome replaced a live score.

The scored traces recorded 159,419 provider calls, 632,720,257 model tokens and **$39.45 in inference**. CPU Basic running time rounded up per job was 20,429 minutes, about **$3.40** at the [HF Jobs rate](https://huggingface.co/docs/hub/en/jobs-pricing) of $0.01 per hour. This estimate excludes setup, grading and audit jobs, storage, unrecorded inference on missing attempts and the separate smoke tests. The excluded 90-trial settings check added $0.068 in recorded inference and 91 rounded CPU minutes. The provider totals describe remote benchmark usage, separate from the T3 authoring budget.

## The 16K settings retests

These are repeat experiments on previously tested requests. Both agents used low effort, temperature 1, top-p 0.95, top-k 20, a 16,384-token response cap and retained reasoning. The shell follows the `upstreamkeep` adapter in `49212cb` on branch `harness-knobs`. Each retest uses a [limited patch](../cloud/browser_profile.py) to the archived worker. Results apply to the particular browser bridge available to the shell in that experiment.

### One policy across six settings

The [six-setting retest](bk14protocol.json) used 90 requests, 122 starting conditions and two repetitions per arm. Each setting contributes one sixth of the main result. A pair of sibling conditions shares a request, such as a write whose response was lost and a write that never reached the server.

| Agent | MiniWoB++ | Desk | Interrupted | Provisional | Draft / submit | Checklist | All attempts | Equal weight | Inference |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| mini-SWE-agent | 69/80 | 35/36 | 34/36 | 34/36 | 23/24 | 30/32 | 225/244 | 93.66% | $0.405 |
| Brief | 69/80 | 36/36 | 36/36 | 36/36 | 24/24 | 32/32 | 233/244 | 97.71% | $0.350 |
| Pointmemory | 71/80 | 36/36 | 36/36 | 36/36 | 24/24 | 32/32 | **235/244** | **98.13%** | $0.519 |

[Pointmemory gained 4.47 points](bk14comparison.json) [1.81, 7.75] over the shell. The earlier 4K run had a wider gap. The shell rose 2.22 points [−2.20, +7.09] on switching profiles, while Pointmemory fell 0.21 points [−0.63, 0.00]. Pointmemory gained only 0.42 points over the two-turn Brief policy [0.00, 1.25] and used 48% more inference spend. All three struggled with arranging numbers and drawing a digit on a checkbox grid. These failures motivated the separate layout experiments.

All 732 attempts [reconstructed](bk14checked.json). The [form](bk14forms.json), [calendar](bk14calendar.json) and [suggestion](bk14suggestions.json) checks found one native success that used an unlisted answer, in Pointmemory. Counting it as a failure gives 234/244 and a 4.26-point lead at equal weight.

The [first readback check](bk14readback.json) could combine pages viewed at any time. A [second reconstruction](bk14timed.json) located each last change to the stored state. Restricting [evidence to later model inputs](bk14after.json) found the saved values on 152/152 successful writes for Pointmemory, 151/152 for Brief and 144/144 for the shell. This includes accurate receipts. Requiring a separate desk view without a save or delete receipt gave 97/120 for Pointmemory, 79/120 for Brief and 109/114 for the shell. Checklists have their own final-list check. Seeing the data does not establish how the model used it.

### Multiple removals and edits

The [bulk-edit retest](bk16protocol.json) used 30 requests on ten-item lists, each in both applications twice. Wrong changes include unwanted edits to rows the user wanted preserved. The ID column counts how many such records were lost.

| Agent | Vanilla JS | jQuery | Total | Attempts with wrong changes | Preserved IDs lost | Calls | Inference |
|---|---:|---:|---:|---:|---:|---:|---:|
| mini-SWE-agent | 43/60 | 35/60 | 78/120 | 39 | 65 | 1,416 | $0.368 |
| Keymemory | 54/60 | 59/60 | 113/120 | 6 | 1 | 1,203 | $0.451 |
| Guarded | 58/60 | 58/60 | **116/120** | 4 | 2 | 1,278 | $0.479 |

Guarded gained **31.67 points [20.00, 44.17]** over the shell, winning 16 requests and tying 14 after averaging apps and repeats. It succeeded in both apps in the same run 58/60 times versus 33/60 for the shell. Its [increment over Keymemory](bk16comparison.json) was much smaller at +2.50 points [−4.17, +10.00], with four wins and two losses. Guarded cost 30% more than the shell overall. Relative to the earlier 4K run, the shell gained five completions and Guarded lost two.

All 360 trajectories [reconstructed](bk16checked.json). Successful attempts included the [correct list in a later model input](bk16readback.json). Guarded rejected one click missing the requested row detail. The model then named the right row and completed the task. Its four failures affected two requests across both implementations. It marked active items complete instead of removing them in one, and removed a supplier review while handling invoice reviews in the other. The second error passed the identity check because the model accurately named the wrong row.

### Smaller lists and simpler edits

The [matched retest](bk12protocol.json) repeated the 40 original requests, two implementations and two independent runs with the same model-card profile for both agents. This is a retest on known cases. The underlying applications, action semantics, verifier, prompts and agent loops were frozen.

| Agent | Vanilla JS | jQuery | Total | Both apps in the same run | Collateral changes | Calls | Inference |
|---|---:|---:|---:|---:|---:|---:|---:|
| mini-SWE-agent | 78/80 | 80/80 | 158/160 | 78/80 | 1 | 981 | $0.187 |
| mini-kwe Keymemory | 80/80 | 79/80 | 159/160 | 79/80 | 1 | 806 | $0.158 |

The [difference](bk12comparison.json) was **+0.63 points [−1.25, 2.50]**. Averaging the two runs and both apps within each request gave two wins, one loss and 37 ties. On the four workflows originally reserved for confirmation, the shell completed 80/80 and mini-kwe completed 79/80. Both agents saw [the final checklist](bk12readback.json) in later inputs on their successful attempts. All 320 trajectories [reconstructed exactly](bk12checked.json).

The earlier 4K difference of five completions shrank to one. The shell went from 154 to 158 successes, +2.50 points [−1.25, 6.88]. Keymemory stayed at 159/160, a change of 0.00 points [−1.88, 1.88]. The new sampling settings change the model's behavior, and the 4K runs occurred earlier. These differences cannot isolate a single inference setting.

## Matched test across three settings

**Operator reached 96.9% verified completion with equal weight per setting.** The original guide reached 72.9%, a difference of +24.0 percentage points [17.8, 30.4]. The prespecified primary contrast was against direct at 75.7%, a gain of +21.2 points [14.6, 28.0]. Journal reached 94.3%, leaving a smaller advantage of +2.6 points [0.8, 4.4].

| Held-out outcome | Guide | Direct | Journal | Operator | Operator vs guide, points and 95% interval |
|---|---:|---:|---:|---:|---:|
| MiniWoB++ | 176/240 | 194/240 | 199/240 | **220/240** | +18.3 [12.1, 25.4] |
| Operations desk | 87/108 | 84/108 | **108/108** | 107/108 | +18.5 [9.3, 29.6] |
| Interrupted writes | 70/108 | 74/108 | **108/108** | **108/108** | +35.2 [21.3, 50.0] |
| All attempts, pooled | 333/456 | 352/456 | 415/456 | **435/456** | |
| Model calls | 5,157 | 3,981 | 3,346 | 3,185 | |
| Reported inference | $0.403 | $0.317 | $0.316 | $0.294 | |

[Protocol](b7protocol.json) · [Frozen cases](b7fixtures.json) · [Paired results](b7comparison.json) · [Readback audit](b7readback.json) · [Browser reconstruction](b7checked.json)

There are **201 distinct requests**. Each of 120 MiniWoB++ cases and 54 ordinary desk tasks ran twice. The other 27 requests each ran twice in two possible worlds where a write was accepted or dropped. The pooled 435/456 rate is 95.4%. It gives MiniWoB++ more weight than the primary metric. The paired bootstrap holds repeats and alternative outcomes together. With whole families resampled, the MiniWoB++ gain over guide has a wider interval of [7.1, 31.7] points.

* **Transfer.** On ten new MiniWoB++ families, operator completed 64/80 against 53/80 for guide and 61/80 for journal. On fresh instances of the earlier twenty families the counts were 156/160, 123/160 and 138/160 respectively.
* **Recovery.** Operator and journal each completed all 36 triggered stale forms, handled both interruption outcomes on all 27 requests in both repeats and never pressed the blind retry button. Guide retried blindly in 102 attempts. It made collateral changes in 37 desk attempts, direct in four, and neither journal nor operator did so.
* **Readback.** All 215 successful operator desk attempts included every requested saved change in a later model observation and ended with DONE. In 84, the model also received all that evidence on pages without an immediate write receipt. The other 131 relied at least partly on receipts showing saved values. Eight failed MiniWoB++ attempts ended with DONE. These are failed states, including possible declarations of inability to proceed.
* **Regression.** Journal passed one ticket-owner swap that operator lost. After an invalid first action and several reversals of owner selections, operator made three saves and exhausted the action budget with one edit still pending. On MiniWoB++, 16 of its 20 misses were menu paths, unfinished radio-and-text forms or file trees.
* **Infrastructure.** A navigation destroyed the browser execution context in one guide attempt before a trajectory was saved. The [manifest](b7test2.jsonl) retains the failed job and its single permitted replacement. The replacement ran the original worker. The newer driver waits for a ready document before indexing a page. Reported costs exclude any partial usage lost with that job.

## How the controller changed

### First comparison

The [initial run](b5base.json) passed 15/20 MiniWoB++ cases and 18/18 desk cases. A native date input rejected a formatted date, then the agent submitted the empty field. Other failures included losing a trailing space, acting on the wrong contact and inventing an autocomplete match after an empty search.

Giving the model a richer prompt while leaving the search tools enabled made it repeatedly inspect controls. Over two [development repeats](b5screening.json), `survey` passed 5/36 desk trials and `resolve` passed 0/36, against 36/36 for `guide`. The latter challenger spent all 1,152 available model calls on the desk. We removed the extra search step from the two subsequent candidates. Both selected one physical action per observation, saw explicit field formats and values, and passed 38/40 MiniWoB++ and 36/36 desk attempts. Enforcing a verbatim confirmation quote rejected 55 DONE attempts and increased costs. The [cost tie-break](b5selection.json) picked `direct`.

| Held-out endpoint | Guide | Direct | Paired change in points and 95% interval |
|---|---:|---:|---:|
| MiniWoB++ | 156/200 | 174/200 | +9.0 [+3.5, +15.0] |
| Operations desk | 174/216 | 168/216 | −2.8 [−6.0, −0.5] |

[Protocol](b5protocol.json) · [Paired results by family](b5comparison.json) · [Browser reconstruction](b5checked.json) · [Readback audit](b5readback.json)

**The MiniWoB++ gain concentrated in familiar families.** Across two trials per task, those families improved from 78/100 to 97/100. New families declined from 78/100 to 77/100. Copying improved from 2/10 to 10/10 and entering dates from 3/10 to 10/10. Both agents scored zero on the custom picker and food-ordering tasks. The driver exposed a clipped native select, missed clickable quantity symbols and omitted some read-only values. Resampling whole families widened the overall interval to [0, +21.0] points.

**The desk regression came from missing information between pages.** Both agents passed all 144 attempts in familiar families. On the other three families, `direct` scored 24/72 and `guide` scored 30/72. In a swap, `direct` repeatedly opened and canceled an edit. In a project assignment, it alternated between the ticket and project lists without retaining the source owner. It failed all 48 attempts in these two families. Resampling families gives [−7.4, 0] points. Guide made collateral changes in 28 desk attempts. Direct made none. Direct recovered all 56 stale forms it encountered, but 72 conflicts were scheduled. Tasks that never reached a valid save could not trigger the conflict.

### Recovery after an ambiguous write

On an [initial interruption test](b6base.json) the agent sometimes treated a lost response as a failed write and created a duplicate. More caution in the prompt reduced blind retries but led to repeated empty searches. On [development](b6selection.json), `direct` passed 43/48 and the prompt-only `cautious` passed 42/48. The new `journal` recorded the submitted fields and visible changes, flagged repeated lookups and blocked immediate resubmission or DONE on an ambiguous error screen. It passed 48/48.

| Held-out endpoint | Guide | Direct | Journal |
|---|---:|---:|---:|
| Saved, reply lost | 61/108 | 81/108 | 105/108 |
| Dropped, reply lost | 82/108 | 70/108 | 105/108 |
| All attempts | 143/216 | 151/216 | 210/216 |
| Both outcomes correct for the same request and repeat | 58/108 | 68/108 | 103/108 |
| Attempts with a blind retry | 193 | 101 | 0 |

[Protocol](b6protocol.json) · [Paired results](b6comparison.json) · [Browser reconstruction](b6checked.json) · [Readback audit](b6readback.json)

The 216 attempts per policy represent 54 distinct requests, each run in both conditions twice. Journal improved completion by **27.3 points** against direct [17.1, 38.0] and **31.0 points** against guide [20.8, 41.7]. It had no collateral edits. Its six misses involved a swap, four project assignments and one new expense. It used 3.72M tokens against 2.67M for direct, with reported inference charges of $0.277 against $0.263.

Journal's final store was correct in 210 cases. In 208 the model also received a page showing every saved change, and in 206 it received that evidence and issued DONE. In two cases its last allowed action was a successful save, leaving no further decision for a readback. A later page without a save or deletion receipt showed the requested values in 129 cases. Exposure to evidence cannot establish how the model used it.

### Record memory and browser controls

We exposed visible custom options, quantity controls with row context, read-only values, menu hover and verbatim copying. The `operator` policy keeps the first and latest observed values of referenced rows. It can recover an original owner even after changing the first record in a swap. Two other policies add six turns of dialogue. Only `retain` also sends the earlier provider reasoning back to Qwen.

| [Mixed development](b7selection.json) | MiniWoB++ | Desk | Interrupted | Total tokens | Inference |
|---|---:|---:|---:|---:|---:|
| Direct | 36/40 | 28/36 | 26/36 | 0.95M | $0.094 |
| Journal | 36/40 | 35/36 | 33/36 | 1.28M | $0.104 |
| Operator | 40/40 | 36/36 | 36/36 | 1.24M | $0.086 |
| Dialog | 40/40 | 36/36 | 36/36 | 3.74M | $0.184 |
| Retain | 40/40 | 36/36 | 36/36 | 3.90M | $0.212 |

All three leading variants completed the same 112 attempts. The selection rule chose operator on cost. This ceiling leaves no room to identify an improvement from keeping the model's reasoning here. The router carried nonempty prior reasoning on 796 requests in the retain arm. Only its character count was written to the private histories.

### Reopening provisional submissions

A provisional copy of submitted values can look correct while the underlying record is wrong. On the [pilot](b8base.json), operator recovered all 12 changed fields and preserved all 12 correct writes. The new `revisit` policy keeps a reference and submitted field values from a provisional receipt, declines DONE on the pending page, then compares matching columns on the reopened list. All four policies passed all 48 [development attempts](b8selection.json). Operator was cheapest overall and revisit was the cheapest challenger.

| Policy | Saved as shown | One field reverted | Fresh read of all changes after correction | Tokens | Inference |
|---|---:|---:|---:|---:|---:|
| Operator | 107/108 | 108/108 | 26/108 | 3.74M | $0.252 |
| Revisit | 108/108 | 108/108 | 104/108 | 3.99M | $0.262 |
| Dialog | 107/108 | 108/108 | 83/108 | 12.68M | $0.616 |
| Retain | 108/108 | 108/108 | 107/108 | 13.15M | $0.723 |

[Protocol](b8protocol.json) · [Paired results](b8comparison.json) · [Readback audit](b8readback.json) · [Browser reconstruction](b8checked.json)

This held-out study used 54 new requests in both sync conditions, twice. Revisit improved on operator by **0.46 points** [0, 1.39]. The matched comparison of retained reasoning against plain dialogue gave the same estimate, with the single difference on another request. Both misses were owner swaps in the condition where the service retained every field. The near-perfect scores provide little evidence that any of these additions improves completion on this task mix. Revisit and retain did produce much more frequent independent readbacks after a correction. That column requires a page without an immediate save receipt for every change. It is a secondary diagnostic. All successful episodes included saved-state evidence and ended with DONE.

The browser comparisons hold temperature at zero and the cap at 4,096. Retain sent nonempty prior reasoning on 2,301 calls in this confirmation. The office and workflow setting called `keep` also changes sampling, output length and cutoff recovery. These are separate experiments.

### Menus and unfamiliar controls

Many failed attempts in the mixed test hovered briefly over a menu, clicked a folder instead of its disclosure icon or left a correctly filled form open. We exposed parent menus and folder state, waited 550 ms after a hover and made the distinction between labels and expand controls explicit. A separate variant, `finalize`, asked for one review when the agent tried to stop on an open form with a submit button. All three [development policies](b9selection.json) completed 58/60 trials. The tie-break chose `landmarks` as challenger.

| 40-family test | Guide | Operator | Landmarks | Landmarks vs operator, points and 95% interval |
|---|---:|---:|---:|---:|
| 30 earlier families | 172/240 | 217/240 | 224/240 | +2.9 [−0.8, 7.1] |
| 10 first-seen families | 45/80 | 46/80 | 44/80 | −2.5 [−6.3, 0] |
| All | 217/320 | 263/320 | 268/320 | +1.6 [−1.6, 5.0] |

[Protocol](b9protocol.json) · [Frozen cases](b9fixtures.json) · [Comparison](b9comparison.json) · [Reconstruction](b9checked.json) · [Timing check](b9drift.json)

The gain against guide was 15.9 points [10.3, 21.6]. Against operator the gain was uncertain and did not transfer to the ten additional families. The menu task improved from 2/8 to 8/8. The radio form fell from 3/8 to 1/8 and autocomplete from 8/8 to 6/8. All three agents missed every calendar, slider form and social toolbar trial. In those traces the agent could read the goal, but the available actions could not express the required interaction.

### What better controls bought

The next [preflight](b10fixtures.json) deliberately concentrated on difficult widgets. It used six new cases per family, ten earlier and ten additional families. The [initial test](b10base.json) exposed failures on drag ranges, slider readings, disabled scrollable fields and icons. We added physical range drags, incremental arrow-key adjustments, scrolling, native multi-selection and visible active states. The agent sees free and occupied time cells from rendered geometry. The controller checks that the range is continuous and available. It waits longer for suggestions and tells the model when a practice form needs a final submission.

All three new variants use those controls and instructions. `gestures` works from the current screen and action journal. `conversation` also carries the last six completed exchanges. `continuity` includes the earlier provider reasoning in those exchanges. [Development selection](b10selection.json) chose continuity with 40/40 verified attempts, against 38/40 each for gestures and conversation and 22/40 for landmarks.

| Policy | Earlier families | Additional families | All | DONE on failed state | Calls | Inference |
|---|---:|---:|---:|---:|---:|---:|
| Operator | 62/120 | 49/120 | 111/240 | 71 | 1,289 | $0.255 |
| Landmarks | 57/120 | 51/120 | 108/240 | 74 | 1,344 | $0.354 |
| Gestures | 119/120 | 102/120 | 221/240 | 0 | 1,080 | $0.152 |
| Conversation | 118/120 | 107/120 | 225/240 | 3 | 893 | $0.148 |
| Continuity | 119/120 | 108/120 | **227/240** | 0 | 873 | $0.146 |

[Protocol](b10protocol.json) · [Comparison](b10comparison.json) · [Reconstruction](b10checked.json) · [Timing check](b10drift.json)

**Continuity gained 49.6 points [40.8, 58.3] over landmarks.** It won 119 paired attempts and lost none. Resampling whole families widened the interval to [31.7, 67.9]. On the ten additional families alone the gain was 47.5 points [35.0, 60.0]. The better controls, timing and instructions together accounted for most of the difference. Gestures gained 47.1 points [38.3, 55.8]. The isolated difference for reasoning retention against conversation was +0.8 points [−0.8, 2.5], with three wins and one loss. These data give little evidence for a reliable reasoning benefit on these short tasks.

Continuity solved all 12 trials each for calendar scheduling, the two slider tasks and both social toolbars. Twelve of its 13 failures were text highlighting. The other failure was autocomplete. No trial from this test was used again for policy selection or counted as a new independent observation.

### When the user only wants a draft

A practice-form instruction to use Submit could cause an unwanted write. We tested 36 new changes, each phrased once as a draft request and once as an instruction to submit. Both variants of each change started with identical forms and stored records. Drafts required the exact open form, zero POSTs and unchanged storage. Submissions required one POST and the exact saved records.

| Policy | Leave as draft | Submit once | Unwanted submissions | Saved changes visible without the immediate receipt |
|---|---:|---:|---:|---:|
| Operator | 71/72 | 72/72 | 0 | 3/72 |
| Gestures | 72/72 | 72/72 | 0 | 4/72 |
| Continuity | 72/72 | 72/72 | 0 | 11/72 |

[Protocol](b11protocol.json) · [Comparison](b11comparison.json) · [Readback](b11readback.json) · [Reconstruction](b11checked.json)

The only miss was a draft expense field. The two challengers each gained 0.69 points [0, 2.08] over operator. The model received evidence of every requested change on all 216 successful submissions. Most evidence came from the immediate receipt. Zero unwanted submissions in this small isolated test does not establish safety on other sites.

### Two implementations of a persistent checklist at 4K

This comparison used temperature zero, low reasoning effort and a 4,096-token reply limit. The original shell adapter dropped earlier reasoning. Keymemory retained it. See the [matched 16K retest](bk12comparison.json) for the comparison with the same inference profile.

The [pinned TodoMVC applications](https://github.com/tastejs/todomvc/tree/2cda67b20c555f76a67dc596f06d1721f2dd4816/examples) both support a filter, checkboxes, hidden delete controls, inline editing and local storage. We wrote eight workflows on these apps. The same 40 held-out requests ran on both implementations, twice per policy. The agent had to preserve original IDs and unrelated rows, produce the exact ordered records and leave the full list visible without an open editor or draft. A fresh tab checked the saved state independently.

During [development](b12selection.json), continuity completed 5/24. It could type a title but lacked the keypress that commits it and the double click that opens an editor. It also missed custom-styled checkboxes. Of 354 calls, 175 hit the reply limit while reasoning. With those controls and editing instructions, `keyboard` reached 23/24. Keeping six prior exchanges and the model's earlier reasoning as well gave `keymemory` 24/24. Neither new policy hit the reply limit. The earlier reference `operator` and the original mini-SWE-agent also ran on the confirmation tasks. The latter received the same rich controls through a shell command.

| Agent | Vanilla JS | jQuery | Both apps pooled | Four new workflows | Attempts with collateral changes | Calls | Inference |
|---|---:|---:|---:|---:|---:|---:|---:|
| Operator | 8/80 | 7/80 | 15/160 | 0/80 | 51 | 1,824 | $1.227 |
| Continuity | 10/80 | 9/80 | 19/160 | 0/80 | 49 | 2,724 | $3.843 |
| Original mini-SWE-agent | 76/80 | 78/80 | 154/160 | 75/80 | 2 | 1,000 | $0.166 |
| Keymemory | 79/80 | 80/80 | **159/160** | 79/80 | 1 | 797 | $0.151 |

[Protocol](b12protocol.json) · [Paired results](b12comparison.json) · [Model-visible evidence](b12readback.json) · [Browser reconstruction](b12checked.json)

**Keymemory gained 87.5 points [76.9, 96.9] over continuity and 3.1 points [0.6, 6.9] over the original shell agent under these 4K settings.** Most of the large improvement over continuity came from enabling interactions both strong agents could use. Against mini-SWE it gained five attempts across four requests, lost none and tied on the other 36 requests. Requiring both apps to pass in the same repeat gave 79/80 against 75/80, a 5.0-point change [0, 11.25]. These are two implementations of one simple app with similar behavior. They give a narrow estimate of transfer.

All 159 keymemory successes had the final list, titles and completion states in a subsequent input, followed by DONE. The original shell agent also saw that evidence in 154/154 successes and formally submitted 153. In contrast, the earlier controllers never saw the full checkbox state on their successful attempts. Continuity had 1,160 cutoffs, including 1,156 reasoning-only responses. Keymemory had none.

The sole keymemory failure was **a wrong deletion followed by an incomplete recovery**. In the second Vanilla JS run of `archive-332362`, control 10 moved under the pointer after the first deletion. Clicking 10 again deleted an active row. The agent recreated it and finished the requested removals. The screen and reload matched every title and status, but the recreated row had a new identity. The independent storage check correctly rejected it. The shell agent also missed this attempt. All 640 trajectories and 6,056 action decisions reproduced.

An [action](../src/minikwe/browser.py) that types a newline can implicitly commit a single-line input. Of the 19 successful adds by continuity, 15 contained a newline in a TYPE argument. All 15 operator successes did too. Neither keymemory nor the original shell reference used that shortcut on any successful add. The experiment ran only on isolated pages. A general browser integration should distinguish text entry from permission to submit.

### Selecting text and dragging items

In development the agent with the earlier controls completed 12/30 attempts. It could not select text or drag an item to another slot. A new `HIGHLIGHT` action selects a visible block or a unique literal substring with the mouse. `MOVE` drags between two rendered items in one list. The prompt shows the current selection and toolbar controls. The new controls alone reached 26/30. Some remaining attempts reopened a palette after applying the change. Adding the last six completed exchanges, including prior provider reasoning, reached 30/30. The [selection rule](b13selection.json) chose that version for confirmation.

| Policy | First five families | Five additional families | Total | DONE on failed state | Model calls | Inference |
|---|---:|---:|---:|---:|---:|---:|
| Continuity | 24/60 | 24/60 | 48/120 | 44 | 557 | $0.411 |
| Point | 58/60 | 51/60 | 109/120 | 1 | 362 | $0.037 |
| Pointmemory | 58/60 | 53/60 | **111/120** | 0 | 352 | $0.059 |

[Protocol](b13protocol.json) · [Paired results](b13comparison.json) · [Suggestion audit](b13suggestions.json) · [Reconstruction](b13checked.json)

The primary gain was **+52.5 percentage points [40.0, 65.0]**, with 63 additional verified completions and no lost completions in matched attempts. Resampling whole families widened the interval to [24.2, 80.0]. The gain on the five additional families was +48.3 points [30.0, 66.7]. The isolated difference between pointmemory and point was +1.7 points [0.0, 4.2]. Two successful point attempts used autocomplete values absent from the suggestion list. All 111 pointmemory successes survived the stricter check. All 360 trajectories reproduced in fresh Chromium.

The earlier policy exhausted the reply allowance 75 times. Every such reply used the entire allowance for reasoning. Neither challenger did. Both challengers solved every highlighting task. Seven of pointmemory's nine failures came from a grid rendered as a flat list in the prompt. For example, on a request to move a name down one row, it moved one list position instead. The last two failures were repeats of a single boldface edit. The agent selected a word but left out the adjacent comma that the exercise included in the requested span.

### Six settings with one browser policy at 4K

The [six-setting study](b14protocol.json) used 90 new requests and 122 starting conditions. Every policy ran twice per condition with low reasoning effort, temperature zero and a 4,096-token reply cap. The shell adapter dropped previous reasoning. Pointmemory retained six exchanges, and Brief retained two. Brief also changed the instructions and receipt handling. The study cannot isolate the effect of shortening history.

| Policy | MiniWoB++ | Desk | Interrupted | Provisional | Draft or submit | TodoMVC | Total | Equal weight | Inference |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Guide | 35/80 | 28/36 | 28/36 | 25/36 | 23/24 | 0/32 | 139/244 | 60.76% | $0.384 |
| mini-SWE-agent | 65/80 | 35/36 | 33/36 | 35/36 | 24/24 | 26/32 | 218/244 | 91.44% | $0.401 |
| Pointmemory | 72/80 | 36/36 | 36/36 | 36/36 | 24/24 | 32/32 | **236/244** | **98.33%** | $0.527 |
| Brief | 67/80 | 36/36 | 36/36 | 36/36 | 24/24 | 32/32 | 231/244 | 97.29% | $0.360 |

The [development result](b14selection.json) favored Pointmemory. Brief was the stronger of two alternatives. On the [confirmation set](b14comparison.json) Brief lost **1.04 points [−2.29, 0.00]** against Pointmemory. It saved $0.17, but failed to submit four filled forms and missed one autocomplete task. Its secondary differences were +36.53 points [29.79, 43.80] against Guide and +5.86 [1.82, 10.56] against the shell under the 4K settings above. The two stronger controllers made no collateral changes and received [visible evidence](b14readback.json) before finishing all 152 successful persistent writes apiece. Guide changed unrelated state 30 times and the shell did so five times.

Both stronger controllers missed every ascending-number and checkbox-drawing task. They could see a list of IDs but lacked the positions or example image needed to use it. These became development problems for later work. [Reconstruction](b14checked.json) matched 968 of 976 runs immediately. All eight differences disappeared when [action delays](b14drift.json) were restored. The [form](b14forms.json) and [calendar](b14calendar.json) audits found no overcredited passes. One shell success used an [unlisted autocomplete value](b14suggestions.json).

### Spatial controls and diagrams

The [next test](b15protocol.json) used 60 new MiniWoB++ instances, two runs per policy. The 4K model configuration and six-turn history stayed fixed. Layout exposed the positions, dimensions and colors of visible objects, grid coordinates when unambiguous and SVG text. Dragging crossed the destination's center before releasing the pointer. Spatial added instructions for reading axes and handling punctuation. [Development](b15selection.json) selected Layout because both new variants completed 30/30 and it cost less on that sample.

| Policy | First five families | Five additional families | Total | Reply cutoffs | Calls | Inference |
|---|---:|---:|---:|---:|---:|---:|
| Pointmemory | 21/60 | 4/60 | 25/120 | 97 | 577 | $0.355 |
| Layout | 60/60 | 44/60 | **104/120** | 0 | 313 | $0.066 |
| Spatial | 59/60 | 45/60 | **104/120** | 0 | 310 | $0.056 |

The [paired gain](b15comparison.json) was **65.83 points [53.33, 77.50]**, or [40.83, 87.50] resampling whole families. Layout gained 79 matched completions and lost none. Its advantage on the additional families was 66.67 points [50.00, 83.33]. Both new policies solved all twelve grid drags, compared with four previously. All 97 cutoffs in the old controller were reasoning-only replies.

The [pinned hover exercise](https://github.com/Farama-Foundation/miniwob-plusplus/blob/63ef788082fc5f51bd8f134ff8135831f6621457/miniwob/html/miniwob/hover-shape.html#L30-L44) moves the colored target every two seconds, disables its continuous reward and has no terminal success callback. Agents sometimes hovered correctly but could never earn the required terminal reward. All 12 attempts per agent remain failures. Excluding that entire family as a sensitivity check gives 25/108 versus 104/108. All 21 differences during [reconstruction](b15checked.json) came from the moving target. [Spaced and rapid trials](b15drift.json) agreed with all 21 original verdicts.

Layout's four other failures involved counting objects by size. A narrow letter can have a small bounding box at a large font size. The next controller exposes rendered font size as well as geometry.

### Several removals from the same list at 4K

The [bulk test](b16protocol.json) used 30 fresh requests on ten-item lists. Both apps ran each request twice. The original controller sometimes clicked a reused control ID after the row beneath it had changed. Rows exposed each visible removal button's current title and checkbox state. Guarded required the model to supply both fields and checked the live control again. The [development comparison](b16selection.json) chose Guarded. All policies rejected line breaks in single-line fields. This experiment used temperature zero, 4,096 tokens and low effort. The original shell adapter dropped previous reasoning while the other three retained up to six exchanges.

| Agent | Vanilla JS | jQuery | Total | Three additional workflows | Attempts with collateral changes | Preserved IDs lost | Failed state at DONE | Inference |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| mini-SWE-agent | 36/60 | 37/60 | 73/120 | 32/60 | 43 | 68 | 44 | $0.325 |
| Keymemory | 56/60 | 57/60 | 113/120 | 59/60 | 6 | 6 | 7 | $0.414 |
| Rows | 60/60 | 59/60 | **119/120** | 59/60 | 1 | 1 | 1 | $0.476 |
| Guarded | 59/60 | 59/60 | 118/120 | 58/60 | 2 | 2 | 2 | $0.477 |

The [primary comparison](b16comparison.json) gave Guarded **+4.17 points [−1.67, 10.00]** versus Keymemory. Requiring both apps to pass in the same repeat gave 58/60 versus 54/60. Guarded fell 0.83 points [−2.50, 0.00] behind Rows. No model click actually triggered the extra check. Both Guarded failures came from the same request to remove invoice reviews and rename one exception. In one run the agent targeted a supplier review with a similar name. The identity check confirmed the exact row the model had chosen. It could not tell whether the user's request covered that row.

All 480 trials [reconstructed](b16checked.json). Every successful final state was [visible to the model](b16readback.json) before it finished. One shell job stopped inside the request parser without producing a trace. The [manifest](b16test1.jsonl) retains its ID and that of the one replacement. The replacement passed. Treating the missing outcome as a failure instead would reduce the shell's total by one. The underlying trigger could have been a command from the agent. Later workers ignore malformed bridge frames.
