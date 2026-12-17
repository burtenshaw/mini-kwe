# WebArena-Verified on Hugging Face Jobs

[Chart](../results/arena/webarena.html) · [Protocol](../results/arena/protocol.json) · [Amendment](../results/arena/amendment.json) · [Browser study](browser-study.md) · [WorkArena study](workarena.md)

The [browser study](browser-study.md) left mini-kwe with a browser controller that worked on generated pages: MiniWoB++ widgets, an operations desk and two TodoMVC lists. Those pages hold a few dozen records, and every task fits on one screen. Real web applications hold thousands of records behind search boxes, data grids and paginated lists. A policy tuned on small pages may not transfer.

This page measures that transfer on three applications from [WebArena-Verified](https://github.com/ServiceNow/webarena-verified), a revision of WebArena with corrected reference answers and a deterministic evaluator. It compares three agents on the same tasks. `reviewkeep` is the policy the browser study selected. `sitekeep` is a challenger written for live sites. `upstreamkeep` is the original mini-SWE-agent driving the same browser command. Every application, browser, agent and grader runs inside Hugging Face Jobs. Qwen4-35B-A3B makes every decision through HF Inference Providers.

## Benchmark and task splits

WebArena-Verified 1.2.3 contains 812 tasks. Each task names its sites, start URLs, request and checks. An `AgentResponseEvaluator` compares the agent's final JSON response with the expected one: the task type, a status code and any retrieved values. A `NetworkEventEvaluator` searches the browser's recorded HTTP traffic for a required request, such as a saved product form or a filtered order grid. A task passes only with a score of 1. The benchmark's Hard subset holds 258 of the 812 tasks.

This study uses the single-site tasks of three applications: the Magento storefront (`shopping`), the Magento admin panel (`shopping_admin`) and the Postmill forum (`reddit`). The [catalog builder](../cloud/arena_eval.py) assigns tasks outside the Hard subset with one start URL to baseline, development and selection pools. A fixed hash orders the tasks, and the builder balances response types and request templates within each pool. All 153 Hard tasks on these sites form the test set. Table 1 lists the splits.

| Split | Admin | Storefront | Forum | Use |
|---|---:|---:|---:|---|
| baseline | 6 | 6 | 6 | First diagnostic runs of the incumbent |
| develop | 12 | 12 | 12 | Candidate design and trace review |
| select | 16 | 16 | 16 | One prespecified choice between frozen candidates |
| hard | 55 | 56 | 42 | Final paired test |

*Table 1. Tasks per split and site. Development and selection tasks never come from the Hard subset.*

GitLab, the map and Wikipedia are outside this harness, as are cross-site tasks. The GitLab image is about 22 GB, four times the storefront image, and each trial needs a fresh copy.

## Isolation, startup and observation

Each trial is a pair of CPU Basic Jobs on a private network group, a virtual network that HF Jobs creates for one pair. The application Job runs the pinned image by digest. It has no token, bucket or evaluator. The worker Job runs Chromium 141 from the pinned Playwright image, the agent and the evaluator. A fresh application per trial means one trial's writes cannot reach another.

Chromium maps the site's public address to the application Job and refuses every other host. Service workers and WebSockets are blocked. The benchmark's public synthetic accounts sign in through the images' auto-login headers. The worker records a HAR file (a log of every request and response) for the network checks. It then saves a copy without cookies, authorization headers or non-JSON bodies to the private bucket.

The [launcher](../cloud/arena_jobs.py) waits until the image's control server reports healthy services. On the two Magento sites it then calls the control server's `init` endpoint and waits for it to finish, as the official harness does. The [trial](../cloud/arena_trial.py) stops before any model call if a start page returns an error status. Before each observation the [browser](../cloud/arena_site.py) waits up to 10 seconds for pending document and XHR requests and up to 20 seconds for Magento's loading masks.

The agents use the same rendered controls as in the browser study. Three WebArena actions are added for every arm: `GOTO` a URL on the same site, `BACK` and `SWITCH` between open tabs. A task ends with `DONE` and the benchmark's response object. The arena rules given to every agent follow the [official example prompt](https://github.com/ServiceNow/webarena-verified/blob/main/examples/prompts/base_template.md.jinja2) for task types, status codes and retrieved values.

## Corrections from the first runs

The 18 baseline trials, two smoke batches and the first development round exposed three faults in the harness. None of them depended on the policy. Each fix applies to every arm, and the frozen protocol includes all three.

### Startup race in the Magento images

Four of the six admin baseline trials (129, 209, 676 and 777) opened the admin URL and received the storefront's 404 page. Their network logs show Chromium requesting assets from `localhost:51061`, the image's build-time address. The images reset their public base URL in a background job after the services report healthy. A browser that arrives first reaches Magento with the old address, and the admin router rejects the host. The explicit `init` call removed the fault in every later trial.

Postmill's `init` cannot run through the HTTP endpoint because it requires an address argument the endpoint does not pass. The image's own startup call fails the same way. On the forum `init` only renames the site, so the launcher skips it there. Excluding the four invalid trials, the incumbent passed 10 of 14 baseline tasks.

### Response protocol

The first arena rules left three conventions open. Agents answered `MUTATE` with `NOT_FOUND_ERROR` when nothing matched, `RETRIEVE` for "go to the product page" and `NOT_FOUND_ERROR` for a total over no orders. The benchmark expects `RETRIEVE`, `NAVIGATE` and a total of 0. Agents also ended with free text, because the controller's own prompt still asked for evidence in `DONE`. The revised rules state each convention. A `DONE` without a valid response object is now rejected with a message, and the episode continues.

### An answer channel for the shell

The original mini-SWE-agent finishes by printing `COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`. It wrote its answer into a message and never used the browser's `DONE`, so the evaluator received nothing. It earned 1 of 36 development tasks. The upstream adapter now asks the shell to save its response in `/outputs/answer.json` before submitting, the convention it already uses for the offline web suites. The trial accepts either a bare response or a saved `DONE` object. A `DONE` response takes precedence.

## Development findings

The first development round ran before the response corrections. The incumbent passed 24 of 36 tasks and the challenger 23, a difference of −2.8 points with a 95% paired interval of [−13.9, +5.6]. The [trace summary](../results/arena/avDev1traces.json) assigns one failure label per unsuccessful trial. Table 2 shows the labels.

| Label | Incumbent | Challenger |
|---|---:|---:|
| Passed | 24 | 23 |
| Reported a failure status | 7 | 5 |
| Wrong final response | 1 | 3 |
| Claimed success without the required request | 3 | 5 |
| No final response within the budget | 1 | 0 |

*Table 2. Development round 1 outcomes by first failing stage, 36 tasks per arm.*

Most reported failures and wrong responses were the protocol gaps described above. The rest were mostly genuine. In task 548 the agent generated the blue S and M variants of a sweatshirt from an existing color value, while the reference also expects a new color option to be saved first. In task 793 the agent filtered the catalog, added a shirt to the cart and was still removing four older cart items, each with a confirmation dialog, when it reached the 24-action limit.

One failure belongs to the reference. In task 599 both agents subscribed to the forum from its newest post. The request carried the expected referer and the site confirmed the subscription. The reference URL spells the forum `machine learning`, but the site's path is `MachineLearning`, and the evaluator found no match. At this sample size the challenger's live-site guidance produced no measurable gain.

## Selection on unseen tasks

Selection decided which mini-kwe policy would be the primary arm on the Hard split. The first subsection reports the choice. The second describes a fault in the frozen answer check that the selection traces revealed, and the corrected replication it prompted.

### Choosing the primary policy

Before any selection task ran, the [protocol](../results/arena/protocol.json) froze the code revision, the three arms, the selection rule and the analysis. The rule chose between `reviewkeep` and `sitekeep` by passed tasks on the 48 selection tasks, with ties going to the lower inference cost. Every arm then runs on the Hard split. The choice only fixes which mini-kwe policy is the primary arm. Table 3 shows the preregistered run and a corrected replication, described below.

| Run | `reviewkeep` | `sitekeep` | Original shell | `reviewkeep` minus shell |
|---|---:|---:|---:|---:|
| Preregistered | 33/48 | 32/48 | 27/48 | +12.5 [2.1, 25.0] |
| Corrected | 34/48 | 32/48 | 27/48 | +14.6 [4.2, 27.1] |

*Table 3. Selection results, 48 tasks per arm. Differences are percentage points with 95% paired bootstrap intervals.*

The [recorded selection](../results/arena/selection.json) kept the incumbent `reviewkeep`. The challenger trailed by 2.1 points [−10.4, +4.2] in the preregistered run and 4.2 points [−12.5, +4.2] in the corrected one. Its live-site guidance did not help.

### The answer check rejected valid answers

The selection traces showed a fault in the frozen harness. The `DONE` check accepted only a JSON object, and the model often sent the same object encoded as a string. In the preregistered selection run the check rejected 44 `reviewkeep`, 52 `sitekeep` and 24 shell answers. Most agents resubmitted, which cost an action. Three `sitekeep` trials and two shell trials hit the action limit right after the rejection and ended without an answer. In 20 of the 39 affected `reviewkeep` trials, the accepted answer differed from the rejected one.

The fault applies to every arm but hurts mini-kwe more, because the shell can also answer through its file. An [amendment](../results/arena/amendment.json) changed only the check: a string that decodes to a response object is now accepted as that object. The corrected runs repeat selection and the Hard test with a new frozen revision. They are post hoc, and the preregistered runs stand as recorded. The corrected selection made the same choice, and rejected `reviewkeep` actions fell from 57 to 14.

## Results on the Hard split

Every arm ran once on each of the 153 Hard tasks, first at the preregistered revision and then at the corrected one. Table 4 lists passed tasks by site. The [chart](../results/arena/webarena.html) shows the same counts with a table view. The three tasks that expect a `dummy_bin` form snapshot fail for every arm in both runs.

| Agent | Run | Admin (55) | Storefront (56) | Forum (42) | All (153) | Inference |
|---|---|---:|---:|---:|---:|---:|
| `reviewkeep` | Preregistered | 33 | 28 | 33 | 94 | $3.78 |
| `reviewkeep` | Corrected | 37 | 27 | 34 | 98 | $3.35 |
| `sitekeep` | Preregistered | 33 | 29 | 34 | 96 | $3.64 |
| `sitekeep` | Corrected | 32 | 24 | 33 | 89 | $3.73 |
| Original shell | Preregistered | 20 | 27 | 35 | 82 | $1.32 |
| Original shell | Corrected | 22 | 26 | 35 | 83 | $1.26 |

*Table 4. Hard tasks passed by site, one run per agent and task. Inference is the summed model charge for the run.*

### Primary comparison

The primary endpoint is `reviewkeep` minus the original shell. In the [preregistered run](../results/arena/avHard1cmp.json) `reviewkeep` passed 94 tasks to the shell's 82, a gain of 7.8 percentage points with a 95% paired interval of [2.0, 14.4]. The [corrected run](../results/arena/avHard2cmp.json) gave 98 against 83, or 9.8 points [2.6, 17.0]. Without the three `dummy_bin` tasks the gains are 8.0 [1.3, 14.7] and 10.0 [2.7, 17.3].

The whole gain sits in the admin panel, where `reviewkeep` passed 33 and 37 of 55 tasks against the shell's 20 and 22. On the storefront the arms are level, and on the forum the shell leads by one or two tasks. This result depends on the budget all arms shared: 32 model calls and 24 browser actions per task. The [trace analysis](#where-the-gain-comes-from) shows that the shell ran out of calls on most of the admin tasks it lost. A larger budget could narrow the gap, and this study does not measure that.

### Secondary comparisons

The challenger did not hold a consistent position. `sitekeep` gained 1.3 points [−4.6, +7.2] over `reviewkeep` in the preregistered run and lost 5.9 points [−11.8, 0.0] in the corrected one. Against the shell it gained 9.2 [2.6, 16.3] and 3.9 [−3.3, +11.1]. Neither Hard run puts the challenger clearly ahead, so keeping the incumbent cost nothing measurable.

Mini-kwe costs more per task. `reviewkeep` averaged 11.4 model calls and $0.022 per task in the corrected run. The shell averaged 18.0 calls and $0.008. Each mini-kwe call is a fresh prompt holding the current page and retained context, about 34,000 tokens. The shell's calls averaged about 17,000 tokens. Mini-kwe finished faster, at 62 seconds per task against 89.

## What the traces show

The [trace summaries](../results/arena/avHard2traces.json) count actions, rejections and repeats per trial without exporting page text. They also label each failed trial by its first failing stage. The first subsection explains the admin gap, the second describes how mini-kwe fails and the third checks whether familiar request templates explain the result.

### Where the gain comes from

The shell spends its budget on browser commands that fail. In the preregistered run it reached the 32-call limit in 44 trials, 28 of them on the admin panel. In 38 of the 44 it had also used all 24 browser actions. Those 44 trials contained 219 rejected browser commands and 115 repeated actions. On admin tasks the shell averaged 23.9 calls against 13.7 for `reviewkeep`. The corrected run repeats the pattern: 38 exhausted trials, 23 on the admin panel, with 174 rejected commands.

In the preregistered run `reviewkeep` passed 19 tasks the shell failed and failed 7 the shell passed. The shell ended without any answer on 14 of those 19 tasks. In the corrected run the counts were 24 and 9, and the shell gave no answer on 12 of the 24. On Magento forms one edit takes several dependent steps, so action efficiency decides whether a task finishes inside the budget.

### How mini-kwe fails

`reviewkeep` failed 55 Hard tasks in the corrected run. On 19 it reported an error status. In 17 of those the reference completes the task successfully: the agent gave up with `UNKNOWN_ERROR` six times, `ACTION_NOT_ALLOWED_ERROR` five times, `NOT_FOUND_ERROR` four times and `DATA_VALIDATION_ERROR` twice. On 17 tasks it claimed success, but the evaluator found no required request. Another 15 had a wrong final response, 12 of them with wrong retrieved values. Four ended without an answer inside the budget. The [reference audit](../results/arena/avHard2audit.json) found no failed network check that a spelling difference in the reference would explain. It flagged only task 599 in development.

### Template exposure

This analysis is post hoc. Task IDs never overlap between splits, but WebArena generates many tasks from one intent template. Of the 153 Hard tasks, 70 share a template with the 54 baseline and development tasks, as do 16 of the 48 selection tasks. Policy design could have absorbed lessons from those templates. Table 5 splits the primary comparison by template exposure.

| Run | Templates | Tasks | `reviewkeep` | Shell | Difference [95% interval] |
|---|---|---:|---:|---:|---:|
| Preregistered | Seen | 70 | 47 | 41 | +8.6 [0.0, +17.1] |
| Preregistered | Unseen | 83 | 47 | 41 | +7.2 [−2.4, +16.9] |
| Corrected | Seen | 70 | 47 | 41 | +8.6 [−1.4, +20.0] |
| Corrected | Unseen | 83 | 51 | 42 | +10.8 [+1.2, +20.5] |

*Table 5. Primary comparison on Hard tasks split by whether a development task shared the intent template. Intervals resample tasks 10,000 times.*

The gain has a similar size on seen and unseen templates. These data give no sign that template familiarity explains it, but each half is small and every interval is wide.

## Provenance

The [protocol](../results/arena/protocol.json) and [amendment](../results/arena/amendment.json) were local files when written, so they carry no external timestamp. HF job IDs do: their first eight hexadecimal digits encode the launch time, which matches the `created_at` field HF reports. The protocol was saved at 08:56:36 UTC on 17 December 2026, 26 seconds before the first selection job launched at 08:57:02. The first Hard job followed at 08:57:24. The amendment was saved at 09:11:35, five seconds before the first corrected job. The preregistered Hard run was still launching then, and its last job started at 09:15:16.

Each run records the SHA-256 of its code archive, which the private bucket stores under that hash. The repository history contains one commit per frozen revision. Packaging the tree of commit `d497929` with [`upload`](../cloud/launch.py) regenerates `deda3848…`, the protocol revision. Commit `945e8eb` regenerates `bac25c6e…`, the amendment revision. Later commits add the post hoc analysis and this report. Checking out either earlier commit still regenerates its hash.

## Reproduce the study

Use a fresh private bucket and the authenticated environment from [the HF setup](evaluation.md#reproduce-the-setup). Run the commands from the repository root. Every command after the first three submits billable Jobs or inference. Choose unused alphanumeric batch names, because the launcher refuses to overwrite a batch.

```bash
python cloud/browser_jobs.py build          # Playwright runtime shared with the browser study
python cloud/arena_jobs.py build            # pinned evaluator and dataset
python cloud/arena_jobs.py services         # site image digests and entrypoints
python cloud/arena_jobs.py catalog          # fixed task splits
python cloud/arena_jobs.py run baseA baseline
python cloud/arena_jobs.py run devA develop --policies reviewkeep,sitekeep,upstreamkeep --parallel 36
python cloud/arena_traces.py summarize devTraces devA
rev=$(PYTHONPATH=cloud python -c 'from launch import upload; print(upload())')
python cloud/arena_jobs.py run selA select --policies reviewkeep,sitekeep,upstreamkeep --revision "$rev"
python cloud/arena_jobs.py run hardA hard --policies reviewkeep,sitekeep,upstreamkeep --parallel 56 --revision "$rev"
python cloud/arena_jobs.py compare hardCompare hardA --baseline upstreamkeep
python cloud/arena_traces.py audit hardAudit hardA webarena-verified.json
```

Each run waits for its pairs and downloads only the score summaries. If the local process stops or a pair fails before recording an episode, `python cloud/arena_jobs.py resume BATCH` replaces those pairs once. A pair with a saved trace is never rerun. The audit needs the dataset file from the pinned `webarena-verified` 1.2.3 package. Its digest must match `results/arena/runtime.json`.

## Summary

This study moved the mini-kwe browser controller from generated pages to three live web applications, scored by the official WebArena-Verified evaluator inside HF Jobs. The first runs exposed a startup race in the Magento images, gaps in the response protocol and a missing answer channel for the shell. All three were fixed for every arm. A preregistered selection kept `reviewkeep`. On the 153 Hard tasks it beat the original mini-SWE-agent by 7.8 points in the preregistered run and 9.8 points in a corrected replication. The gain comes from the admin panel, where the shell ran out of the shared budget of 32 calls and 24 actions, so the result is conditional on that budget. The gain has a similar size on request templates the development tasks never used. A larger shared budget and the GitLab tasks are the natural next tests. The [WorkArena study](workarena.md) later ran the same comparison on WorkArena L1, where the two agents finished within the noise of each other.
