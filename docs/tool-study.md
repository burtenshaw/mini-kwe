# Using and evaluating the knowledge-work tools

[Matched comparisons](../results/fairness.md) · [Browser tasks](browser-study.md) · [Historical study](../results/tools.md)

## Run an office task

Use the [HF setup](evaluation.md#reproduce-the-setup) to install the checkout,
authenticate and create a private bucket. For an office task, the only required
runtime build is `bash cloud/build.sh office`. The client uploads the task
and **every supported file in the specified input folder** to the bucket.
Use a dedicated flat folder, choose a new output directory and review the
returned files. The archive and task remain private to the bucket.

```bash
mini-kwe "Reconcile the orders against the policy. Save a workbook and a short memo with citations." ./inputs ./output
```

The office default is `publisherkeep`. Use `--policy publisher` to reproduce
the earlier inference profile. Try `export` for reports that depend on many rows. The model can send
one read-only SQLite SELECT per worksheet or report section. CSV accepts one
query. A narrative report inserts tab-separated results at matching
`[[section]]` markers. An export can contain up to 10,000 data rows and
roughly four million characters. The tool escapes formula-like text in
spreadsheet exports and refuses to overwrite inputs. The general-purpose
write tool can still produce formulas. Inspect model-created files before use.

The evaluation launcher resolves `recommended` before recording a manifest.
It uses `publisherkeep` for office work, `guide` for web predictions and replay,
and [`discusskeep`](../results/workflow-evidence.md) for simulated workflow actions. These names are recorded
explicitly so a later recommendation cannot change the run retrospectively.
Workflow tools operate only on the benchmark simulator. Web tools inspect
recorded pages in this study. For live actions and end-state scoring use the
[separate browser runner](browser-study.md).

## Retaining context for office and workflow tools

The follow-up studies use `publisherkeep` and `deliberatekeep` as incumbents.
They compare [office variants](../results/office-keep.md) and
[workflow variants](../results/workflow-keep.md) with the same inference
settings on previously used tasks. To compare either current office or
workflow recommendation with the shell, pass `upstreamkeep,recommended` as
the policy list. Base names such as `publisher`, `deliberate` and `discuss`
keep the original 4,096-token setting.

The `keep` suffix follows the supplied harness experiment in commit
`050b204` on branch `harness-knobs`. It reuses the base policy's tools and instructions, sends prior
completed reasoning fields back to the provider, increases the maximum
response to 16,384 tokens, and asks for a smaller step after a blank cut-off
when another turn remains. Publisher retains its specific recovery for
writing files. In thinking mode the sampling values are temperature 1,
top-p 0.95 and top-k 20. Publisher can temporarily disable thinking to finish
a draft. That mode uses temperature 0.7, top-p 0.8, top-k 20 and presence
penalty 1.5. The judge still uses temperature zero and 4,096 tokens.

Retained reasoning is scoped to one solve and attached only to outgoing
assistant messages. The private trajectory contains usage counts, including
the number of prior reasoning characters sent. It omits the provider's
reasoning field. Regular model output and tool arguments may contain
sensitive data. Keep the bucket private. The per-task turn, time and cost
checks still apply, and a single larger completion can cost more. The
browser's independent `retain` experiment keeps the 4,096-token output cap
and temperature zero, with a six-turn memory window.

## What goes into a policy

The [configuration](../src/minikwe/config.py) keeps published prompts,
effort, tool preparation, delivery reminders and retry options together.
The [agent](../src/minikwe/agent.py) runs these options through the
mini-SWE-agent loop. The task runner selects a workspace and registers
its tools. The [browser controller](../src/minikwe/interaction.py)
selects the observation format and permitted actions separately.

The [discussion tool](../src/minikwe/workflow.py) reads a channel or
thread through the simulator before a decision. Its instructions ask the
agent to look for updates that affect the requested action. The benchmark
API and its access scope are unchanged. The two optional office policies
`tableskeep` and `tablespluskeep` index delimited text and large schemas.
[Tables Plus](../results/oxreport.md) resolves unambiguous source names
and suggests corrections for missing columns. Neither table variant
showed a reliable gain over the default.

The two-file port in `9259286` preserves the old names for reproducing
studies. HF CPU Job `6b231e290b2303e8158d54e6` compared it with `4888297`
using 78 names and aliases. All 974 prepared request pairs and 624
action or exit pairs matched. The comparison inspected actual request
payloads before authentication. It used no model calls. This checks the
tested inputs, including later turns and truncated responses. It provides
no score estimate. The next commit, `7a684ec`, also strips provider
reasoning from recorded messages if a caller manually enables retention
without changing sampling.

## Check the archived results

Run from the repository root with `BUCKET` set to a private HF bucket.
The verifier needs only the sanitized exports, a CPU job and Python.
It checks cohort membership, the development choices, all paired statistics,
the office audit and the follow-up comparisons without making inference calls.

```bash
python cloud/verify_study.py
python cloud/tool_report.py chart toolscomparison \
  --followup results/workflowfollowup.json --replay results/webfollowup.json
```

## Run a new generation

These commands submit billed work. Use fresh prefixes and a fresh private
bucket for a clean reproduction. The full sequence starts hundreds of jobs.
The launcher caps each batch at 40 outstanding trials, and batches for
different policies can run concurrently. Use a smaller set for a plumbing test.

```bash
bash cloud/build.sh
bash cloud/prepare.sh
bash cloud/prepare_next.sh
python cloud/test.py
python cloud/launch.py scratchweb web recommended 0,1
PYTHONPATH=cloud python -c 'from loop import wait; wait(["scratchweb"])'
```

The portable web ranker ships with the package. To rebuild it, use a unique
training prefix, for example `trainA`. Ten feature jobs process training
shards 1 to 10. A separate job fits the tree model, checks the portable
scorer against scikit-learn and downloads the small tree file. This command
replaces `src/minikwe/ranker.json`. Both versions of the web tools use the
same underlying snapshot candidates. Only the training job reads labels for
learning. Development uses a separate training shard and a disjoint sample
of recorded replays.

```bash
python cloud/build_ranker.py trainA
bash cloud/prepare_next.sh trainA
```

The second staging command excludes the 909 training IDs, 46 development
IDs, 150 earlier web evaluation IDs and 150 primary comparison IDs before
sampling 100 additional replay tasks. Preparation checks for conflicts with
any data already on the volume. New web evaluation claims require fresh
task IDs beyond these published cohorts.

### Development and frozen comparison

The first iteration compared broad alternatives. The second iteration
used the following candidates. Keep the tree model, software and runtimes
fixed from selection through confirmation. In particular, do not edit the
working tree between the selection and confirmation commands.

```bash
python cloud/tools_study.py devA office checkpoint,publisher,proof
python cloud/tools_study.py devA automation verify,ledger,steward
python cloud/tools_study.py devA web checkpoint,navigator,guide,scout
python cloud/tools_study.py devA replay checkpoint,navigator,guide,scout
python cloud/tool_report.py choose pickedA --prefix devA
python cloud/tool_report.py confirm testA results/pickedA.json
python cloud/tool_report.py report comparisonA testA results/pickedA.json
python cloud/tool_report.py audit tracesA results/comparisonA_run.json
```

The [partition definitions](../cloud/tools_study.py) separate selection from
confirmation. [Selection](../cloud/tool_metrics.py) ranks workflow challengers
by all-check passes and then partial credit. Other suites use mean task score.
Ties favor fewer tokens. The incumbent runs alongside the strongest alternative
even if it wins development. Confirmation adds the original mini-SWE-agent.
The report rejects duplicate or missing tasks and inconsistent fixtures or
source hashes. In this study the office runtime needed a repair, so the report
used `--office f1b` to include only the complete replacement cohort.

The office sensitivity check reuses the saved outputs. Substitute the
office winner from your own selection for `publisher` if it differs.

```bash
for policy in checkpoint publisher upstream; do
  python cloud/judge_audit.py launch "testAoffice$policy"
  python cloud/judge_audit.py collect "testAoffice$policy"
done
```

### Diagnostic comparisons

The workflow study varies Qwen reasoning and workflow tools with the original
task limits. It averages repetitions by task before bootstrapping. The last
run gives both agents low reasoning and also checks the effect of adding
just the two write helpers. The independent replay study runs the original
agent, checkpoint, keyword navigation, learned ranking and a shorter learned
shortlist. It compares all five on the same recorded histories.

```bash
python cloud/workflow_study.py run wfA
python cloud/workflow_study.py run wfB --dispatch
python cloud/workflow_study.py run wfC --matched
python cloud/workflow_study.py report workflowsA wfA,wfB wfB wfC
python cloud/web_study.py run replayA
python cloud/web_study.py report indexedA replayA
python cloud/tool_report.py chart comparisonA \
  --followup results/workflowsA.json --replay results/indexedA.json
```

See the [runtime and model limits](evaluation.md#confirm-a-frozen-choice)
and [scoring protocols](evaluation.md). Hosted inference can vary between
runs. Prompts, traces, file contents and model replies stay on the private
volume. The tracked exports contain IDs, counts, scores and run metadata.
