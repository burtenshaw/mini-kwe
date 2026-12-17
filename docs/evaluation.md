# Running and interpreting the evaluations

For closed-loop tasks, start with the [browser study](browser-study.md) and
[verified results](../results/browser.md). The browser acts on a fresh page
after each decision. Human demonstrations appear only in the earlier offline
web studies. For the original mini-SWE-agent comparison, start with the
[settings-matched audit](../results/fairness.md). The [JobBench](../results/office-keep.md)
and [AutomationBench](../results/workflow-evidence.md) studies cover the
separate office and workflow experiments.

The [WebArena-Verified study](webarena.md) runs the browser policies on three live
web applications with the benchmark's own evaluator.

The [tool study](tool-study.md) covers the current office default, learned
web index, workflow settings and instructions for running the new comparison.
The [historical tool comparison](../results/tools.md) and the original
experiments below used temperature zero, 4,096 output tokens per call
and no retained reasoning. The [model-settings study](../results/harness.md)
measures the effect of sampling, the output cap and retained reasoning.

## Reproduce the setup

Use the repository root and an active Python 3.13 environment. The local process
packages code, submits Jobs, waits for completion and downloads de-identified
summaries. The model, tools, graders, policy selection and paired analysis run in
Hugging Face Jobs. The study uses the private bucket
`burtenshaw/mini-kwe-20261216`. Make a fresh private bucket for an independent run.

```bash
uv venv --python 3.13
source .venv/bin/activate
uv pip install -e .
hf auth login
export BUCKET="YOUR_USERNAME/kwe-study"
hf buckets create "$BUCKET" --private
bash cloud/build.sh
bash cloud/prepare.sh
python cloud/test.py
```

[Dependency snapshots](../cloud/locks) fix the Python packages in each job.
The Python 3.13 slim image tag and the hosted model deployment can change.
The Python package on your workstation does not need the simulator. The workers
load isolated dependency trees to keep AutomationBench and the office tools
independent. Mount only trusted runtimes. Anyone who can replace them can change
worker code. Keep the bucket private and control write access.

The HF token is passed as a job secret. Mini-kwe gets a fixed tool list,
no shell, no general network client and no access to the grading directory.
The upstream comparison uses the isolated shell described below.
JobBench tasks can include untrusted content. Do not treat model output,
spreadsheet formulas or quoted links as verified. Review before downstream use.

## Start a development generation

```bash
python cloud/loop.py develop round1
```

This launches 110 billed trials. Each alternative solves the same six public
AutomationBench tasks, four JobBench Easy tasks, and twelve Mind2Web training
tasks as the baseline. The [fixed split](../cloud/plan.json) holds back different
task IDs. The [selector](../cloud/optimize.py) rejects missing, duplicate,
unpaired and out-of-split observations. It ranks the automation policies by
strict pass rate, breaking ties by mean partial credit. It uses mean score for
the other suites. A remaining tie goes to the lower mean inference charge.

The selection file names the best alternative and the best overall development
policy separately. Compare the selected alternative against basic even if basic
won development. Keep a weak result visible. Do not use the test set for another
round of selection. To develop new candidates, add a policy in
[config.py](../src/minikwe/config.py), pass a comma-separated list through
`--candidates`, and use a new prefix. Use another unseen split for future claims.

| Policy | Reasoning effort | Distinct behavior |
|---|---|---|
| basic | none | General task instructions and the same scoped tools |
| verify | none | Explicit source, identity, policy, verification and reconciliation checks |
| focus | none | Tool-specific instructions, empty-query hints and exact duplicate search suppression |
| checkpoint | low | Tool-specific checklist, duplicate suppression, turn reminders and one opportunity to recover from an empty office submission |
| deliver | low | A staged tool list narrows research after repeats or a fixed number of turns |

The actual development campaign added alternatives incrementally. Its first
two automation rows are in the pilot batch. The remaining generation manifests
and hashes are under [results](../results/). To rerun selection on those completed
jobs, use the original bucket and the following command.

```bash
python cloud/loop.py choose replayselection verify,focus,checkpoint,deliver \
  pilot,autodev,webdev,deskdev,focusdesk,focusweb,focusauto,checkdesk,checkweb,checkauto,gendesk,genweb,genauto
```

## Confirm a frozen choice

```bash
python cloud/loop.py confirm newauto results/round1.json automation
python cloud/loop.py confirm newdesk results/round1.json office
python cloud/loop.py confirm newweb results/round1.json web
python cloud/launch.py newreplay replay basic,checkpoint "$(python -c 'print(",".join(map(str,range(50))))')"
PYTHONPATH=cloud python -c 'from loop import wait; wait(["newreplay"])'
```

Use the selected web policy in place of checkpoint if your generation selected
a different one. Confirmation runs 302 trials plus 100 for the optional replay.
Each trial is a separate cpu-basic job with a 30-minute timeout. Within a batch
the launcher submits up to 40 jobs at a time. Multiple batches can run together.
Use a fresh alphanumeric identifier for each batch, both locally and on the bucket.
The launcher records HF job IDs and code archive hashes as it submits trials.
An archive lives under `src/<sha256>.zip` in the private bucket.

The study pinned `Qwen/Qwen4-35B-A3B:deepinfra` via HF Inference Providers.
Temperature was zero. The output cap was 4,096 tokens per call. Automation
used up to 50 agent turns, office and single-step web used 32, and replay allowed
eight per decision. The inherited loop checks a 1,200-second limit and a $0.25
agent inference limit before a new call. A final in-flight call can exceed a limit.
Judging, retries, preparation, storage and CPU time have separate costs.
The caps are per episode and do not impose a campaign-wide spending limit.

## Scoring and scope

- [AutomationBench 1.5.0.1](https://github.com/zapier/AutomationBench/tree/e1d85becb7390225abee492e154712c9a2566098)
  uses the native public API simulator and state assertions. The adapter joins
  the benchmark instructions and request in the first user message. The agent
  sees no grader state. Index order cycles across the six domains. Development
  uses the first example in each domain and confirmation uses the remaining four.
  A task passes only when all applicable scored assertions pass. The adapter
  also reports the per-task partial score. The number of applicable assertions
  may vary with the actions. The private leaderboard and simple exercises are
  outside this experiment.
- [JobBench](https://huggingface.co/datasets/JobBench/job-bench/tree/63da70a21cd45caaa3fb0769701fe0c1bbff58de)
  uses the Easy split. The office subset emphasizes text, administrative work
  and tables that the workspace can handle. It is a purposive sample.
  The agent receives instructions and reference files only. The evaluator
  reads the weighted rubrics after the episode and extracts text from saved
  outputs. It allocates 80,000 evidence characters across files, preserving
  the beginning and end if needed. The Qwen judge receives up to three rubric
  blocks per request. A block earns its weight only when every criterion passes.
  Divide by total weight, round each task to four decimals and average across
  tasks. Empty submissions get zero. This is a proxy for the
  [reference evaluation](https://github.com/Job-Bench/job-bench-eval/tree/b6ccd87d5356570c829e75bdd0903c491f895d09).
  The reference grader uses a different model and can inspect visual evidence.
  Our judge sees neither screenshots nor recalculated spreadsheet values.
- [Mind2Web](https://huggingface.co/datasets/osunlp/Mind2Web/tree/17ece8eb89862368edc0cc806acee6fca5163474)
  uses the first twelve tasks from training shard 0 for development. For each
  cross-domain test shard, shuffle with Python seed 42 plus shard number, then
  take its first ten tasks for the first-action test. Replay takes the next
  five per shard. The final shard has only two remaining, so three more come
  from positions 15 through 17 of shuffled shard 0. No task appears twice.
  The model sees a compact page-ordered list of candidates plus substring search.
  Positive and negative candidates are pooled before rendering, without labels.
  A correct prediction needs a positive element ID, the operation, and for
  TYPE or SELECT the exact value. Empty positive sets count as failures.
  The replay presents each recorded state independently with only the preceding
  demonstrated actions. An error does not change the next state. Report
  micro-averaged decision accuracy, mean per-task accuracy and the fraction
  of tasks with every step correct. These are offline diagnostics, not live
  browsing success rates or the published operation F1 metric.

## Inspect, recover and audit

Private paths have the form `<batch>/<suite>/<policy>/<index>/`. Each contains
`trace.json`, `usage.json` and, on success, `result.json`. Office submissions
also contain `files/` when files were created. Replay traces concatenate episodes
with a new system message per decision. The shared summaries retain counts,
task identifiers and failure categories. They omit prompts, generated files,
judge explanations and model responses.

The collector rejects incomplete sets. Inspect a failed job with
`hf jobs logs JOB_ID`. If only a JobBench judgment failed to parse, use
`python cloud/regrade.py BATCH POLICY INDEX`. This requires saved files and
prior judge usage, refuses to replace an existing score, and reuses the first
agent submission. The fallback splits a malformed batch into single rubric
blocks after a retry. The grader writes extra usage separately. Then run
`python cloud/collect.py BATCH` to validate all records against the manifest.
Keep provider and grader failures separate from valid zero scores.

For the original experiment, `python cloud/report.py` recomputes paired metrics
on HF from the original bucket. The [analysis](../cloud/analysis.py) checks
pair identities, contract hashes, source hashes and disjoint tasks. It resamples
paired task differences 10,000 times with seed 20261216. Percentile intervals
describe variation across those tasks. They do not account for model drift,
repeated websites or judge error.

## Follow-up experiments on the original bucket

These diagnostics were designed after seeing the primary results and must stay
separate from the held-out comparison.

- `python cloud/judge_audit.py launch` and `python cloud/judge_audit.py collect`
  run a second pass over the 54 fixed JobBench submissions in `testoffice` with
  reversed rubric blocks. The script refuses to overwrite a local audit
  manifest. A valid zero for missing work needs no judge call.
- `python cloud/launch.py newbounds automation bounded "$(python -c 'print(",".join(map(str,range(30))))')"`
  submits another 30 workflows. This policy allows 120 tool requests. It
  blocks repeated identical reads until the next write attempt and blocks
  repeated identical writes throughout the episode. Repeated direct requests
  still count toward the budget. The model can ask for more, but they will
  not execute. Blocking identical writes can prevent legitimate retries after
  a failed request, so evaluate this trade-off before using it elsewhere.
- `python cloud/launch.py newrecovery office recover 51,53,60` reruns just the
  three truncated submissions. It starts with the checkpoint policy and allows
  up to 8,192 output tokens per call after the first truncated response. If the
  response contains no tool call, it reminds the model to write a short file.
  A completed run can differ even before a recovery instruction is triggered.

To wait for and export these last two example batches, use
`PYTHONPATH=cloud python -c 'from loop import wait; wait(["newbounds","newrecovery"])'`.
The original [report script](../cloud/report.py) expects the original batch
names in its configuration. Change them and the selection path for a fresh study.

## Comparing against mini-SWE-agent

The [upstream study](../results/upstream.md) compares complete agents. It uses
the [stock agent at 04d809c](https://github.com/SWE-agent/mini-swe-agent/tree/04d809ceab9df28f9adaed044884180159172930).
The earlier [policy study](../results/report.md) compares two prompts and
execution policies within mini-kwe. Its `basic` arm already has the knowledge tools.

Both agents receive the same benchmark task text. Upstream wraps it in
[`mini.yaml`](../src/minisweagent/config/mini.yaml), including the workflow
for fixing a software issue. It uses `DefaultAgent`, the original Bash tool,
action parser, observation template, format-error handling and submission
marker. The [adapter](../src/minikwe/upstream.py) connects it to the same HF
model transport, limits and benchmark resources as mini-kwe.

- For AutomationBench and Mind2Web, `bench FUNCTION_NAME 'JSON_OBJECT'`
  forwards requests to the same simulated services or page search. The
  wrapper includes function schemas. The model can script multiple calls in
  a single Bash command. It can submit a web prediction in
  `/outputs/answer.json` or after the usual submission marker.
- For JobBench, the shell sees the original reference files under `/inputs`.
  It can use Python, pandas, NumPy, DuckDB, openpyxl, pypdf, python-docx and
  reportlab. It writes deliverables under `/outputs`. The same text extractor
  and rubric judge grade the saved files for both agents, even at the turn cap.
- Use only disposable Linux HF Jobs workers for this adapter. Each episode has
  a separate filesystem root. The [child process](../cloud/swe_child.py)
  drops privileges, clears inherited environment variables and restricts
  system calls before executing Bash. The shell gets no bucket mount,
  credentials, network access or grading code. The runner is experimental
  and has no independent security audit.

Use the same setup as above. If you have the three original runtime archives,
build the additional shell packages with `bash cloud/build.sh shell`. A full
new build includes them. Run `python cloud/test.py` before the campaign.
The following commands launch two complete passes using fresh batch names
and the same source archive. Each pass schedules 414 agent jobs including
12 supplementary AutomationBench development trials. Each audit schedules
54 additional jobs to regrade saved submissions in reverse rubric order.

```bash
python cloud/upstream_study.py run first
revision=$(python -c 'import json,pathlib; print(json.loads(pathlib.Path("results/firstweb.jsonl").read_text().splitlines()[0])["revision"])')
python cloud/upstream_study.py run second --revision "$revision"
for batch in firstoffice secondoffice; do
  python cloud/judge_audit.py launch "$batch"
  python cloud/judge_audit.py collect "$batch"
done
python cloud/upstream_study.py report first --repeat second --audits
```

If a reversed-order judgment fails, inspect the failed job. For a malformed
judge response, use `python cloud/judge_audit.py retry BATCH JOB_ID` and
rerun `collect`. This preserves the failed job ID and refuses to replace a
saved judgment.

The published runs use `paired` and `repeat` as prefixes. The
[trace audit](../cloud/head_to_head.py) checks the model, reasoning effort,
agent class, budgets, token records and actual task text on both sides.
Pairing additionally requires equal fixture metadata, task IDs and source
hashes. The primary analysis averages the two trials per task for each
agent, then resamples paired differences across distinct tasks. A second
interval for Mind2Web resamples whole websites. Counts of passes, artifacts,
tokens, costs and calls sum over both runs. The six development workflows
appear only in the separate full-public diagnostic.

Run `python cloud/head_to_head.py` against the published exports to verify
the manifests, scores and confidence intervals without model calls. The raw
trace checks require the original private bucket. The earlier sandbox
diagnostic is reproducible there with
`python cloud/upstream_study.py report paired --diagnostic`.
