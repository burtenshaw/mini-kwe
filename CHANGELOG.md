# Changelog

This file records the changes in each mini-kwe release.

## Unreleased

### Added

- A matched WorkArena study. `cloud/workarena_study.py` fixes development, selection and test instances, runs at most three trials at once on the shared ServiceNow pool and compares arms with intervals over task types. The original mini-SWE-agent runs WorkArena tasks through the same browser command.
- A WorkArena driver that waits for ServiceNow frames to load, rereads a frame that a navigation interrupts and rejects an action that loses its page. Trials export only fixed summary fields, never instance addresses, credentials or page content.

### Evaluation

- WorkArena L1: on 62 test instances from 31 task types, `reviewkeep` passed 27 against 25 for the original mini-SWE-agent, +3.2 points [−3.2, +9.7]. Both agents failed 23 of the 24 list filter and sort instances ([WorkArena study](docs/workarena.md)).

## 0.1.0 (2026-12-17)

The first release forks [mini-SWE-agent 2.4.6](https://github.com/SWE-agent/mini-swe-agent/tree/04d809ceab9df28f9adaed044884180159172930) for knowledge work. It replaces the shell with scoped tools and runs the agent and its evaluations in Hugging Face Jobs.

### Added

The new code is in `src/minikwe` and `cloud/`, and the upstream code in `src/minisweagent` is unchanged.

- A knowledge-work agent built on the upstream mini-SWE-agent loop. It calls Qwen/Qwen4-35B-A3B through the HF router, and named policies in `src/minikwe/config.py` set its instructions and options. Policies with the `keep` suffix use the Qwen model card's sampling settings and a 16,384-token output cap, and they send earlier reasoning back to the model.
- Scoped office tools, limited to a flat input folder and an output folder: inventory, read, text search, evidence search with page numbers, read-only SQLite queries over CSV and XLSX tables, and writes to text, Markdown, CSV, JSON, DOCX and XLSX files. `export` saves SQL results as a CSV file, workbook sheets or tables inside a report.
- Workflow tools for the simulated SaaS APIs of AutomationBench: email and spreadsheet helpers, search over earlier API responses and a read-only lookup of chat channels and mail threads.
- A live browser controller that applies one action per rendered observation in Chromium, and an offline Mind2Web adapter with a learned ranker for page controls.
- The `mini-kwe` CLI. It sends a task and a flat folder of reference files to a private HF bucket, runs the agent in HF Jobs and downloads the outputs, answer and trace. The default policy is `publisherkeep`.
- Study scripts in `cloud/` that build pinned runtimes, launch paired trials on HF Jobs, collect de-identified summaries and recompute the paired statistics.

### Evaluation

Each line compares mini-kwe with the original mini-SWE-agent on the same tasks, with the same model and inference settings. Brackets give 95% paired bootstrap intervals in percentage points.

- JobBench Easy: mini-kwe scored 72.21% against 67.82% on all 63 tasks, two runs each, +4.39 points [+1.00, +8.12]. That score combines `publisherkeep` on 32 tasks with the [lean-core](results/harness.md#a-lean-core) `adaptive` arm from branch `harness-knobs` on the other 31. On those 32 tasks, `publisherkeep` alone led by +1.56 points [−1.34, +4.51] ([settings-matched audit](results/fairness.md)).
- AutomationBench: on 30 public tasks, `discusskeep` passed 56 of 60 attempts against 39, +28.33 points [+13.33, +43.33]. With `deliberatekeep` the lead was 10.00 points [−3.33, +23.33] ([settings-matched audit](results/fairness.md)).
- Mind2Web replay: `guide` reached 49.3% mean accuracy on 100 fresh tasks against 43.0%, +6.3 points [+2.8, +9.7]. These runs used temperature zero and a 4,096-token cap ([historical tool comparison](results/tools.md)).
- Live browser sandbox: `reviewkeep` completed 289 of 308 attempts against 276, +4.71 points [1.69, 8.20] with the six settings weighted equally ([browser results](results/browser.md)).
- WebArena-Verified: on 153 Hard tasks from three applications, `reviewkeep` passed 94 against 82, +7.8 points [2.0, 14.4]. A corrected replication gave 98 against 83, +9.8 points [2.6, 17.0] ([WebArena-Verified study](docs/webarena.md)).

### Known limitations

These limits apply to the comparisons above and to the WorkArena adapter.

- Every JobBench Easy and AutomationBench task in these comparisons was used during earlier development, so those results are retests ([model settings](results/harness.md)).
- JobBench Easy scores come from a text-only judge running the same Qwen model. It is a proxy for the reference grader, which uses a different model and can inspect visual evidence.
- The browser results depend on the budget all arms shared: 32 model calls and 24 browser actions per task. On WebArena-Verified the original agent ran out of calls on most of the admin tasks it lost, and a larger budget could narrow the gap.
- The WorkArena results are not part of 0.1.0. The [WorkArena study](docs/workarena.md) ran the same day on a separate branch, and its results are listed under Unreleased.
