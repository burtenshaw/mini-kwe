# WorkArena on Hugging Face Jobs

[Protocol](../results/workarena/protocol.json) · [Selection](../results/workarena/selection.json) · [Test comparison](../results/workarena/wTest1cmp.json) · [WebArena-Verified study](webarena.md)

The [WebArena-Verified study](webarena.md) measured the mini-kwe browser controller on three open web applications. [WorkArena](https://github.com/ServiceNow/WorkArena) tests the kind of enterprise knowledge work those applications only approximate: filtering and sorting record lists, filling ServiceNow forms, ordering from a service catalog, reading dashboards and searching a knowledge base. Each task runs on a live ServiceNow instance.

This page compares `reviewkeep`, the policy both earlier studies selected, with the original mini-SWE-agent on the WorkArena L1 tasks. The protocol matches the WebArena study: the same model and budgets, a selection split, a frozen test split, paired bootstrap intervals and an exposure split. The two agents finished within the noise of each other. Both fail almost every list filtering and sorting task.

## Benchmark and access

WorkArena 0.5.3 defines 33 atomic L1 tasks. The adapter supports 31 of them. The two menu tasks use the top-level navigation bar, which the frame controller cannot reach. Each task type generates a concrete request from a seed. The supported types fall into six groups: form creation (5), service catalog orders (9), list filters (6), list sorts (6), dashboard retrieval (4) and knowledge base search (1).

The ServiceNow instances come from a gated pool, [ServiceNow/WorkArena-Instances](https://huggingface.co/datasets/ServiceNow/WorkArena-Instances). Its terms limit use to benchmarking, evaluation and research, exclude training and sensitive data, and ask users to avoid loads that affect other users. The pool is shared and monitored. This study ran at most three trials at once.

Inside each trial Job, the WorkArena package picks a random pool instance using the HF token, which the Job receives as a secret. Instance addresses and credentials never leave the Job. The Job exports a fixed set of fields: the pass flag, the end status, counts of fixed outcome labels and action names, cost, calls, tokens, and for a failed run the error class and code location. Page text, typed values, answers and model output stay inside the Job and are discarded with it.

## Harness and agents

Each trial is one CPU Basic Job running Chromium from the pinned Playwright 1.44 image, with the [runtime](../results/workarena_runtime.json) checked by its hash. Chromium may reach only the allocated instance. The [trial](../cloud/workarena_trial.py) lets the official package set up the task and its temporary user, then hands the agent the official goal. A guard stops the run if the pool password or the HF token appears in the goal or a rendered observation.

The controller reads only the visible `gsft_main` frame, where ServiceNow draws its classic interface, and maps pointer input into it. Both agents use the same rendered controls as in the browser study. The original mini-SWE-agent drives them through a shell command, as in the WebArena study. Every arm receives the official goal plus one instruction: finish with a `DONE` object whose value is the answer for a question and a short note otherwise. The shell may instead save that object in `/outputs/answer.json`. The official `validate` method then checks the final page and the answer. A pass requires terminal reward 1.

All arms used the settings from the WebArena study: Qwen4-35B-A3B through HF Inference Providers on DeepInfra, low reasoning effort, temperature 1, top-p 0.95, top-k 20, retained reasoning and a 16,384-token response cap. Each trial had at most 24 browser actions, 32 model calls, 1,200 seconds and $0.25 of inference.

## Development runs

Three development runs used four instances, one task type from each of four groups, with `reviewkeep` and the shell. They were harness checks only and are not part of selection or test.

The first two runs ended 7 of their 16 trials in errors, five during the episode and two during setup. Diagnostics added for the second run traced its episode errors to ServiceNow form frames that reload after the agent reads them. The next action then used an element from the discarded document. The first run's episode errors, on a form and a catalog order, had the same error class. The [driver](../cloud/workarena_trial.py) now waits for each frame to finish loading, rereads a frame that navigation interrupts and rejects an action that lost its page, so the episode continues. One setup failure came from the instance's user API. In the third run all eight trials completed, and each arm passed three of the four instances.

## Protocol

The [protocol](../results/workarena/protocol.json) fixed the code revision, arms, splits, selection rule and analysis before any selection or test trial ran. The [splits](../results/workarena/splits.json) order the task types in each group by a fixed hash. Table 1 lists them.

| Split | Task types | Seeds | Instances | Arms |
|---|---:|---|---:|---|
| develop | 4 | 0 | 4 | `reviewkeep`, shell |
| select | 17 | 1 | 17 | `reviewkeep`, `sitekeep` |
| test | 31 | 2 and 3 | 62 | selected policy, shell |

*Table 1. WorkArena splits. The selection types are the first half of each group in hash order, and they include the development types.*

Selection chose between `reviewkeep` and `sitekeep` by passed instances, with ties going to the lower inference cost. A script applied the rule and then launched the test, without a person reading the selection results first. The primary endpoint is the pass rate of the selected policy minus the shell on every test instance scored for both arms. The analysis averages the two seeds within each task type and resamples the 31 types 10,000 times for a 95% percentile interval. A trial that failed before its episode began could be replaced once. Errors after an episode began count as failures.

## Results

The selection run chose a policy, and the test compared it with the original shell. The first subsection reports the choice. The second reports the test, including the exposure split.

### Selection

`reviewkeep` passed 9 of 17 selection instances and `sitekeep` passed 7. Its inference cost was also lower, at $0.23 against $0.27. One trial failed during the package's setup and was replaced once. The [recorded selection](../results/workarena/selection.json) kept `reviewkeep`, as in the WebArena study.

### Test

`reviewkeep` passed 27 of 62 test instances and the original shell passed 25. The difference is 3.2 percentage points with a 95% interval of [−3.2, +9.7]. `reviewkeep` won three instances and lost one. Two trials failed during setup and were replaced once, so every instance was scored for both arms. Table 2 shows the passes by task group.

| Group | Instances | `reviewkeep` | Original shell |
|---|---:|---:|---:|
| Form creation | 10 | 10 | 8 |
| Service catalog | 18 | 7 | 7 |
| List filter | 12 | 0 | 0 |
| List sort | 12 | 1 | 1 |
| Dashboard retrieval | 8 | 7 | 7 |
| Knowledge base | 2 | 2 | 2 |
| All | 62 | 27 | 25 |

*Table 2. WorkArena L1 test instances passed by task group. Each task type ran with two seeds.*

The exposure split is part of the protocol. Of the 31 test types, 17 also appeared in selection with a different seed, and 14 never ran before the test. On the 34 seen instances `reviewkeep` passed 16 against 15, a difference of 2.9 points [−5.9, +11.8]. On the 28 unseen instances it passed 11 against 10, or 3.6 points [0.0, +10.7]. The difference has a similar size in both halves.

`reviewkeep` cost more per instance, at $0.017 against $0.006 for the shell. It made fewer calls, 12.2 per instance against 19.1, with more tokens per call, about 23,500 against 17,200.

## What the failure labels show

Both arms failed 23 of the 24 list filter and sort instances, and the shared controller is the likely reason. These are the groups where rejected actions concentrate. On filter tasks 81 of 207 `reviewkeep` actions and 149 of 244 shell actions were rejected. The exported labels record that an action was rejected, not which control refused it. Without page content they cannot show whether the agents misread the filter builder or the controller cannot operate it.

The shell ran out of budget on 14 instances: 6 filter, 4 catalog and 4 sort. `reviewkeep` ended every instance with an accepted answer. In the WebArena admin panel the same difference in efficiency decided many tasks. Here the shell ran out of budget on tasks that `reviewkeep` also failed, so its exhausted budget cost it almost nothing. The two clearest differences are on forms, where `reviewkeep` passed all ten and the shell eight.

## Provenance

The protocol was a local file when written, so it carries no external timestamp. The private bucket recorded the frozen code archive, `8224fe6e…`, at 10:21:22 UTC on 17 December 2026. HF job IDs encode their launch time: the first selection job started at 10:21:52 and the first test job at 10:41:51. Commit [`2f8f38b`](https://github.com/burtenshaw/mini-kwe/commit/2f8f38b6773d54dc28c59b288b5e1ebe74ab63d8), on branch `workarena-frozen`, regenerates `8224fe6e…`. Commit [`2ffad53`](https://github.com/burtenshaw/mini-kwe/commit/2ffad53452557f978a781a00a8b8d0baaa2b8efa) on `main` is the same change rebased onto the 0.1.0 release. Its tree differs from the frozen one only in files the release changed, such as the select-all key in `src/minikwe/browser.py`. The adapter tests pass in the pinned runtime with those changes.

## Reproduce

These commands assume the account has access to the gated pool and the private bucket from [the HF setup](evaluation.md#reproduce-the-setup). Every trial uses a shared ServiceNow instance and billed inference. Choose new batch names and keep `--parallel` at three or less.

```bash
python cloud/workarena.py check                     # build and test the pinned runtime
python cloud/workarena.py access                    # confirm pool access without fetching instances
python cloud/workarena_study.py splits              # fixed development, selection and test instances
python cloud/workarena_study.py run devA develop --policies reviewkeep,upstreamkeep
rev=$(PYTHONPATH=cloud python -c 'from launch import upload; print(upload())')
python cloud/workarena_study.py run selA select --policies reviewkeep,sitekeep --revision "$rev"
python cloud/workarena_study.py choose selA
python cloud/workarena_study.py run testA test --policies reviewkeep,upstreamkeep --revision "$rev"
python cloud/workarena_study.py compare testCompare testA
```

`python cloud/workarena_study.py resume BATCH` replaces trials that failed before their episode began, once each. `python cloud/workarena.py test` reruns the adapter tests in the checked runtime without rebuilding it.

## Summary

The WorkArena study applied the WebArena protocol to 31 ServiceNow task types on a shared, gated instance pool, with credentials and page content kept inside each Job. Development runs fixed a frame-reload race in ServiceNow forms. Selection kept `reviewkeep`. On 62 test instances it passed 27 against 25 for the original mini-SWE-agent, +3.2 points [−3.2, +9.7], with a similar difference on seen and unseen task types. Both agents fail almost every list filtering and sorting task. Improving those controls is the next step for this benchmark, and WorkArena++ would test longer workflows built from the same tasks.
