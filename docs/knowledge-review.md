# What mini-kwe needs to do

*Design review, 16 December 2026.* This targeted review covers the upstream agent,
research on professional work, and the published evaluation protocols. The recommendations
below are hypotheses to test. The cited studies used different models and environments.

A knowledge worker might ask for an exceptions report from a spreadsheet, the latest
policy and a case queue. A useful agent can trace each exception to a row and a rule,
explain a discrepancy, and produce a file the reviewer can open. If the request also
authorizes updating the queue, the agent needs to check which records changed. These
are three different tests of success. A correct answer can coexist with a broken workbook
or an unintended write.

## What survives the fork

The starting point is [mini-SWE-agent 2.4.6 at 04d809c][upstream]. The interactive
command and the SWE-bench runner use different defaults.

| Upstream behavior | Consequence for knowledge work |
|---|---|
| The [protocols] separate model, environment and agent. [DefaultAgent] queries the model, executes actions, appends observations and can save the trajectory after each step. | Keep one inspectable loop. Let each task supply tools, state and its own completion test. Start a fresh episode per task so counters and history stay independent. |
| The [interactive configuration][mini] recommends reproducing a bug, editing code and testing the fix. Its long observations show the first and last 5,000 characters. The [LiteLLM adapter][litellm] advertises a shell tool. | A prompt change alone leaves the action space unchanged. Make document search, bounded reads, computation, artifact creation or application APIs available where needed. Let the model return to an omitted section. |
| The [local environment][local] passes process environment variables to commands and recognizes a special first output line as submission. | Keep provider credentials and graders outside the agent's reach. Give the agent a deliberate completion action. A line printed by an input document must never end the episode. |
| The [SWE-bench runner][swebench] saves a patch prediction and an exit status. [DefaultAgent] checks call, cost and time limits before a new query. | Preserve explicit stop reasons. Grade saved work or simulator state independently, including partial work at timeout. Budget for in-flight calls and grading across parallel jobs. |

In the fork, [KnowledgeAgent](../src/minikwe/agent.py) inherits the upstream run
loop, call accounting and trajectory writer. It lets each adapter supply an
allowlist of named tools. A final assistant response without tool calls closes the
episode. The `basic` and `verify` policies share this machinery. The latter adds
instructions for evidence gathering, policy checks, reconciliation and read-back.
Those instructions guide the model. The [suite runner](../src/minikwe/evaluate.py)
records the independent evaluation outcome alongside the agent's exit status.

## What the evidence suggests

**Start with the delegation.** [WORKBank] elicited preferences from 1,500 workers
across 104 occupations. People's desired level of involvement varies by task.
[GDPval] uses expert comparisons of professional work products. [JobBench] emphasizes
preparatory work that professionals want to delegate, including reconciliation of
inconsistent sources. Capture the audience, expected files, allowed changes and
questions requiring human judgment. A request to prepare a draft grants authority to
create the draft. Sending it requires separate authority.

**Use observations to direct the next step.** [ReAct] demonstrated the value of
interleaving information gathering and action on question answering and interactive
tasks. [SWE-agent] studied how the interface itself changes agent performance.
[WorkArena++] combines retrieval, calculation and planning in enterprise workflows.
For mini-kwe, expose the task's relevant operations with argument schemas and useful
errors. Resolve a record's identity before editing it. After an ambiguous write
result, read the target again before deciding whether to retry. Check for collateral
changes, as [AppWorld] does in its state tests.

**Make evidence recoverable.** [Lost in the Middle] found that the position of a
relevant fact changed accuracy in long inputs. [WebGPT] collected references during
browsing. [ALCE] measured citation quality separately from answer correctness.
Retain a source locator with each important result, such as a URL and passage,
sheet and cell range, or application record ID. Inspect conflicting sources for
date, unit, scope and authority. If a disagreement remains, state how it affects
the answer. A valid URL establishes that a page exists. Checking whether the
passage supports the claim requires a separate test.

**Verify the artifact.** [SpreadsheetBench] drew 912 tasks from Excel forums,
including worksheets with multiple tables and irregular layouts. [JobBench]
reports 17 input formats and more than 35 binary criteria per task on average.
Use code or structured operations for joins, totals and unit conversions. Reopen
saved outputs and reconcile them with the request. For example, check whether a
workbook contains the requested tabs, whether totals equal the sum of detail rows,
and whether formulas have actually been recalculated. Text extraction alone misses
visual defects and can miss stale values.

**Separate instructions from data.** [AgentDojo] documents how untrusted tool output
can divert an agent. Documents, web pages and messages can supply evidence without
granting new permissions. Restrict available tools and destinations outside the model,
protect original inputs, and keep hidden rubrics, tokens and unrelated files out of the
working directory. A prompt alone cannot enforce these boundaries.

## What each evaluation can establish

### AutomationBench

[Shepard and Salimans][automation-paper] describe cross-application workflows that
require API discovery and policy adherence. [Zapier's release notes][automation-changes]
record the move from 600 public tasks to **30** in version 1.5, five per domain,
and additional grading fixes in 1.5.0.1. The [public protocol][automation] excludes
the 200 simple exercises from the score. Report the fraction of tasks passing every
scored assertion and the mean per-task fraction of assertions passed separately.
The [fork's adapter](../src/minikwe/automation.py) calls the simulator's own
grading functions. Public runs cannot be compared to the harder private leaderboard.

An [Amazon Science audit][audit] identified instruction or verifier defects in roughly
40% of the **earlier 600** tasks. That estimate applies to the older set. When a
workflow earns high partial credit and repeatedly fails the same check, inspect
the prompt, actions and final state before attributing the result to the model.
Keep the original score and record suspected grading issues separately.

### JobBench

The [paper][JobBench] describes 130 tasks. The [released Hub dataset][job-data]
contains **65 main and 63 easy** tasks. The same occupation and task number can
refer to different work across splits. Supply only the prompt and starter files.
Some main tasks require online research. Files in `files_required_to_search/`,
the task card and the rubric must stay out of the agent's input.

The [reference evaluator][job-eval] awards a block's weight only when all its
criteria pass. Round each task's earned weight divided by available weight to four
decimals, average those task scores, then multiply by 100. Report split, attempted
and judged counts, evidence extraction limits and judge identity. The current runner
defaults to Grok 4.3. An HF-hosted substitute or different extraction pipeline gives
a **proxy score**. The [fork's judge](../src/minikwe/jobbench.py) grades text
extracted from submitted files and flags evidence shortened to fit its input.
[Rubric judge research][judge] found self-preference on other
benchmarks, so using the same model for generation and judgment merits independent
checks. Its bias on these tasks is unknown.

### Web work

[Mind2Web] records demonstrations from 137 websites. Its authors found that
filtering HTML before action selection improved performance. The fork's
[first-action sample](../cloud/prepare_web.py) tests whether the agent can
identify the next interaction from a recorded page. The [grader](../src/minikwe/web.py)
requires a matching element and operation, plus the exact value for typing
or selection. This is a custom diagnostic. Inspect the three components separately.
The [dataset documentation][mind-data] warns that page cleaning can remove
the target entirely. Count such cases explicitly, keep test labels private
and use only training examples to propose changes. First-step accuracy cannot
establish that a workflow reaches its goal.

[WebArena] evaluates functional outcomes of browser actions. [BrowseComp-Plus]
instead fixes the document corpus to make retrieval experiments repeatable.
Report which surface the agent could access. A simulated API run tests workflow
execution. Search over archived pages tests retrieval and synthesis. A live web run
also depends on the search service, page availability and date. Keep these results
separate and distinguish finding the right page from answering correctly.

[BrowserGym](https://arxiv.org/abs/2412.05467) makes the observation and action
spaces explicit so researchers can compare agents on a shared browser interface.
[WorkArena](https://arxiv.org/abs/2403.07718) grounds knowledge work in common
ServiceNow operations. These suggest two separate checks. Can the agent locate
and operate the controls, and does the resulting application state satisfy the
request? In the [closed-loop study](../results/browser.md) we combined
MiniWoB++ interactions with record updates in an isolated back office and
two implementations of TodoMVC. We did not run WorkArena trials. Its
[adapter](workarena.md) has passed only the smoke checks. The later
[WebArena-Verified study](webarena.md) ran three WebArena applications.

## How to learn from the traces

1. **Freeze the comparison.** Record task IDs, data revisions, prompts, tools,
   agent version, judge, budgets and [Qwen4-35B-A3B][qwen] settings. Record the
   [HF routing policy][hf] and actual provider when available. Model defaults and
   provider capabilities can differ. Use identical task IDs and budgets for a
   baseline and candidate. A generic prompt using the same tools isolates prompt
   effects and leaves the effect of replacing the original shell unmeasured.
2. **Locate the earliest observable failure.** Inspect tool names, sanitized inputs,
   observations, retries, token use, termination and scores. A missing file may
   result from an earlier failed read or a final write to the wrong location.
   Count provider errors and failed judgments separately from agent outcomes.
3. **Test a specific change on development tasks.** [GEPA] uses trajectories to
   propose and compare prompt changes. A smaller experiment can test one proposed
   rule at a time. Repeated schema errors suggest better tool descriptions. Correct
   reads followed by missing outputs suggest a final checklist. Preserve examples
   that already worked and keep answer keys out of candidate prompts.
4. **Validate once on unseen tasks.** [AI Agents That Matter][agents] highlights
   cost and overfitting. Reserve held-out IDs before examining traces, group close
   task variants together, and compare paired gains, regressions and cost. Report
   the number of distinct tasks separately from attempts. Following [τ-bench][tau],
   measure consistency across repeats when possible. A single successful retry
   says little about the chance of success on every run.

These benchmarks cover selected digital tasks in controlled settings. They leave
long-term collaboration, authority to act on real accounts, visual polish and
professional accountability largely untested.

[upstream]: https://github.com/SWE-agent/mini-swe-agent/tree/04d809ceab9df28f9adaed044884180159172930
[protocols]: https://github.com/SWE-agent/mini-swe-agent/blob/04d809ceab9df28f9adaed044884180159172930/src/minisweagent/__init__.py#L43-L80
[DefaultAgent]: https://github.com/SWE-agent/mini-swe-agent/blob/04d809ceab9df28f9adaed044884180159172930/src/minisweagent/agents/default.py#L88-L188
[mini]: https://github.com/SWE-agent/mini-swe-agent/blob/04d809ceab9df28f9adaed044884180159172930/src/minisweagent/config/mini.yaml
[litellm]: https://github.com/SWE-agent/mini-swe-agent/blob/04d809ceab9df28f9adaed044884180159172930/src/minisweagent/models/litellm_model.py#L64-L71
[local]: https://github.com/SWE-agent/mini-swe-agent/blob/04d809ceab9df28f9adaed044884180159172930/src/minisweagent/environments/local.py#L24-L59
[swebench]: https://github.com/SWE-agent/mini-swe-agent/blob/04d809ceab9df28f9adaed044884180159172930/src/minisweagent/run/benchmarks/swebench.py#L97-L179
[WORKBank]: https://arxiv.org/abs/2506.06576
[GDPval]: https://openai.com/index/gdpval/
[JobBench]: https://arxiv.org/html/2605.26329v1
[ReAct]: https://arxiv.org/abs/2210.03629
[SWE-agent]: https://arxiv.org/abs/2405.15793
[WorkArena++]: https://arxiv.org/abs/2407.05291
[AppWorld]: https://arxiv.org/abs/2407.18901
[Lost in the Middle]: https://arxiv.org/abs/2307.03172
[WebGPT]: https://arxiv.org/abs/2112.09332
[ALCE]: https://arxiv.org/abs/2305.14627
[SpreadsheetBench]: https://arxiv.org/abs/2406.14991
[AgentDojo]: https://arxiv.org/abs/2406.13352
[automation-paper]: https://arxiv.org/abs/2604.18934
[automation-changes]: https://github.com/zapier/AutomationBench/blob/e1d85becb7390225abee492e154712c9a2566098/CHANGELOG.md
[automation]: https://github.com/zapier/AutomationBench/tree/e1d85becb7390225abee492e154712c9a2566098#scoring
[audit]: https://www.amazon.science/blog/shoring-up-the-automationbench-benchmark
[job-data]: https://huggingface.co/datasets/JobBench/job-bench/blob/63da70a21cd45caaa3fb0769701fe0c1bbff58de/README.md
[job-eval]: https://github.com/Job-Bench/job-bench-eval/tree/b6ccd87d5356570c829e75bdd0903c491f895d09#scoring
[judge]: https://arxiv.org/abs/2604.06996
[Mind2Web]: https://arxiv.org/abs/2306.06070
[mind-data]: https://github.com/OSU-NLP-Group/Mind2Web/tree/33bd95caeee7bba22dd08ecc935845e15c5e5dc7#data-fields
[WebArena]: https://arxiv.org/abs/2307.13854
[BrowseComp-Plus]: https://arxiv.org/abs/2508.06600
[qwen]: https://huggingface.co/Qwen/Qwen4-35B-A3B
[hf]: https://huggingface.co/docs/inference-providers/en/index#provider-selection
[GEPA]: https://arxiv.org/abs/2507.19457
[agents]: https://arxiv.org/abs/2407.01502
[tau]: https://arxiv.org/abs/2406.12045

## What the experiments changed

The [results](../results/report.md) support explicit checkpoints for the
office workload. A repeated-query warning on its own left several runs stuck.
The strongest office variant combined a small reasoning budget with reminders
and a check for missing files. Separating those effects would need an ablation.

The automation experiment exposed a different failure. A cap on model turns
can still allow hundreds of tool requests in one episode. The budgeted policy
now caps requests separately. The [full public diagnostic](../results/bounded.json)
found trade-offs between preventing repeated actions and completing the workflow.
The public verification score remains the original measurement.

The web study expanded to [recorded multi-step trajectories](../cloud/prepare_replay.py).
Greater accuracy with a correct history does not establish that the agent
can recover from its own earlier mistakes. That distinction matters when
deciding how much real-world authority to grant a browser agent.

The [browser experiments](../docs/browser-study.md) now give each controller
its own page. A lost response can mean a successful save or no change. Both
cases initially look the same, so retrying on every error creates duplicates.
A later import can also invalidate an earlier success. For each task we record
the end state and independently check what the model saw after its final
change. A [settings-matched comparison](../results/fairness.md) separates
model configuration from differences in the tools and controller.
