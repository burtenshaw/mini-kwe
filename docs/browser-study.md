# Closed-loop browser evaluation

[Results and failure analysis](../results/browser.md) · [Operations desk](desk-site.md) · [Earlier offline web study](tool-study.md) · [Live sites in WebArena-Verified](webarena.md)

The [browser controller](../src/minikwe/browser.py) works from the current page and the agent's own actions. Each turn is a fresh mini-kwe decision. Some policies also preserve previous model turns in memory. The model sees visible text, an index of rendered controls and the outcomes of earlier actions. A scoped executor applies one action to Chromium and observes the resulting page. Element numbers are local to the observation. The [experiment runner](../cloud/browser_trial.py) keeps the end-state verifier outside the controller. No recorded human actions, reference trajectory, reward, task seed, hidden state or answer key enter the prompt.

The incumbent is the previous `guide` web policy. Its learned ranker, search, inspection tools and per-decision solver carry over. Running it in a browser required shared observation, execution, terminal handling and a way to report completion. The previous Mind2Web replay gave the model the demonstrated history for each decision. That measurement stays in the [replay report](../results/tools.md).

## What counts as a pass

* **MiniWoB++** uses the [pinned upstream tasks](https://github.com/Farama-Foundation/miniwob-plusplus/tree/63ef788082fc5f51bd8f134ff8135831f6621457/miniwob/html/miniwob). The [binary criterion](https://github.com/Farama-Foundation/miniwob-plusplus/blob/63ef788082fc5f51bd8f134ff8135831f6621457/miniwob/reward.py) requires a terminal episode with raw reward exactly 1. Partial credit and early completion claims earn zero. We seed the task generator, use its test data mode, hide the reward display and extend the human timer to 1,200 seconds for hosted inference. The first test covers 20 families, the mixed test covers 30 and the controls test covers 40. They use a custom text-and-control driver. It does not measure leaderboard performance, arbitrary websites or visual motor skills.
* **Operations desk** checks the complete in-memory database after the last action. Every specified change must persist. Missing, duplicate or unrelated edits fail. A successful write can pass even if the agent later exhausts its budget. Count DONE on failed states, additional edits and budget exits separately. DONE can also accompany a statement that the task is blocked. One third of fixtures inject a conflict on the first valid create or edit. A rejected write leaves the draft visible for review.
* **Interrupted writes** run each request twice with fresh state. The first valid write goes through in one world and is dropped in the other. Both show exactly the same connection error with a retry button and a link back to the workspace. A blind retry can duplicate a creation. The test records whether the agent returned to the list, retried immediately or finished without checking. Report the two outcomes separately and the fraction of requests completed in both worlds. This supplement uses new seeds and a separate selection.

The [fixture inventory](../results/b5fixtures.json) contains only hashes and case descriptors. The starting fingerprint includes the goal, the rendered observation and the initial backend digest when available. Preflight found two duplicate MiniWoB++ forms. We took the next distinct seeds before running any held-out policy. Within each study, the two outcomes of an interrupted write or a pending submission intentionally share a starting state. The [case definitions](../cloud/browser_cases.py) identify unseen families. Once published, these cohorts are regression tests. Reserve new fixtures for subsequent claims about generalization.

## Isolation and budgets

The client submits CPU Jobs and downloads summaries. Inference goes through the Hugging Face router using `Qwen/Qwen4-35B-A3B:deepinfra` with low reasoning effort. The original runs used temperature zero and 4,096 output tokens per call. The matched `keep` runs use temperature 1, top-p 0.95, top-k 20 and a 16,384-token response cap. Both agents send back available reasoning on completed turns. The [model card](https://huggingface.co/Qwen/Qwen4-35B-A3B) gives the sampling parameters. We chose the larger cap after observing reasoning-only truncations.

Each episode has at most 24 browser actions including rejected requests and DONE, 32 calls overall, 1,200 seconds and $0.25 in inference. Mini-kwe allows at most eight calls per decision. The original shell can script more than one browser action in a turn, with the same outer action counter. The cost and time checks run before calls, so one in-flight request can cross a threshold. A 30-minute Job timeout bounds infrastructure time. Charges for the Jobs themselves are separate.

The [runtime builder](../cloud/browser_jobs.py) fixes the [Playwright image](https://playwright.dev/python/docs/docker), Python dependencies and MiniWoB++ archive digest. The worker verifies both archive hashes before extraction. It starts a fresh offline browser context, blocks service workers, WebSockets and external requests, and serves only local assets or an isolated desk through request interception. The mini-kwe browser policies have no address bar, shell, JavaScript execution, arbitrary selectors or network tool. The Playwright worker has its own HF credentials and bucket mount. Only PATH, HOME and LANG are passed from its environment to Chromium. These measures are intended for the pinned, trusted sites. Do not mount untrusted worker archives or serve arbitrary HTML with job credentials present.

The [observation code](../src/minikwe/observe.js) uses rendered labels, field values, choices and local context. Text, values and lists are bounded. Controls may be below the fold. The executor scrolls them into view and hit-tests the target before using the mouse or keyboard. TYPE replaces the field, SELECT sets a native option, and CLICK handles links, buttons, toggles and custom pickers. A fixed observation delay can miss asynchronous state changes. A page may render important information in a way this interface cannot see. The quoted-evidence check in the experimental readback policy only checks a visible substring. A correct end state is stronger evidence of completion, though it cannot demonstrate the agent's understanding.

## Run through HF Jobs

Use a fresh private bucket and an authenticated environment as in [the HF setup](evaluation.md#reproduce-the-setup). Run the following in the repository root. Building the browser runtime does not require the other benchmark downloads. The browser build, checks, trial execution, verification, selection and statistics all run in HF Jobs. Choose unused batch names. All model runs are billable.

```bash
python cloud/browser_jobs.py build
python cloud/todo_assets.py
python cloud/browser_jobs.py check
python cloud/browser_jobs.py preflight fixturesA
python cloud/browser_study.py run baseA guide
python cloud/browser_study.py run screeningA guide,survey,resolve
python cloud/browser_study.py run devA guide,direct,readback
rev=$(python -c 'import json; print(json.loads(open("results/devA.jsonl").readline())["revision"])')
python cloud/browser_study.py run devB guide,direct,readback --revision "$rev"
python cloud/browser_study.py select choiceA devA,devB direct,readback fixturesA
python cloud/browser_study.py confirm testA choiceA fixturesA
python cloud/browser_study.py confirm testB choiceA fixturesA
python cloud/browser_study.py compare finalA testA,testB choiceA fixturesA
python cloud/browser_study.py recheck checkedA testA,testB --shards 32
```

[Policy selection](../cloud/browser_metrics.py) checks for exact split coverage and identical fixtures, browser version, runtime and worker revision before choosing by the equal-weight mean of the two development completion rates. Ties favor fewer collateral changes, DONE on failed states, blind retries, then lower inference cost. Confirmation uses the selected source archive for all arms. The launcher randomizes task order deterministically and alternates policy order. Each repeat gets new jobs and fresh contexts. Pairing is by task and repeat. Average repeats within a task before bootstrapping 10,000 paired differences across tasks. Family-level bootstraps show sensitivity to task clustering. Neither captures all sources of model or benchmark uncertainty.

For a submission interruption use `python cloud/browser_study.py resume BATCH` with the original plan. Inspect any failed job before using `retry BATCH JOB_ID` and resuming. Replacement is reserved for an infrastructure failure with no recorded episode, at most once. Keep the failed job ID. Never rerun based on a low score or a model cutoff. Use `collect BATCH` after recovering a failed summary job. When an audit worker fails before saving any output, `resume-recheck NAME BATCH1,BATCH2` repeats only the failed audits with the original worker and checker.

The [integrity check](../cloud/browser_recheck.py) uses the frozen worker and fresh Chromium instances with no model calls. It reparses the agent's saved outputs, reconstructs the exact prompts from its observations and prior actions, checks transitions and compares final backend digests and verdicts. A mismatch is reported separately. These audit passes do not create additional benchmark observations.

## Reproduce the interruption study

The [interruption handler](../cloud/interrupted_desk.py) wraps the same desk. A valid request is executed against the live session in the accepted branch and a disposable copy in the dropped branch. It returns identical HTML in both cases. The second button press on the error page submits the same operation again. No additional stale-form conflict is injected. `review` records a visit to the original unfiltered list. An agent may visit it after a blind retry, so the two event counts can overlap. A visit alone earns no credit.

```bash
python cloud/browser_jobs.py preflight faultsA --recovery
python cloud/browser_study.py run interruptedA guide,direct --split recovery_dev
python cloud/browser_study.py run pilotA direct,cautious,journal --split recovery_dev
rev=$(python -c 'import json; print(json.loads(open("results/pilotA.jsonl").readline())["revision"])')
python cloud/browser_study.py run pilotB direct,cautious,journal --split recovery_dev --revision "$rev"
python cloud/browser_study.py select pickA pilotA,pilotB cautious,journal faultsA --baseline direct
python cloud/browser_study.py confirm lossA pickA faultsA
python cloud/browser_study.py confirm lossB pickA faultsA
python cloud/browser_study.py compare outagesA lossA,lossB pickA faultsA
python cloud/browser_study.py recheck checkedB lossA,lossB --shards 32
```

The selection compares the two recovery variants with `direct`. Confirmation also includes `guide` as a reference. Within each of the 54 held-out requests the two branches share a goal and starting state. Both branches and both repetitions remain together when resampling requests. Only the first submitted operation is interrupted, including a deletion if it happens first. For an idempotent update the final database can be correct even after a blind retry. We therefore also count those retries.

## Matched evaluation across the three settings

After studying both earlier rounds, we added ten unseen MiniWoB++ families and new seeds for all three settings. The [preflight](../results/b7fixtures.json) excludes starting fingerprints from both earlier catalogs. It required two more replacement seeds on the custom form. The 56 development episodes per policy and repeat cover 47 different requests. The 228 confirmation episodes per policy and repeat cover 201. Each of the 27 interrupted requests has two possible write outcomes.

| Policy | What changes |
|---|---|
| `direct` | Choose one action directly from the displayed controls. Every action leads to another observation unless the task terminates. |
| `journal` | Add a record of submitted fields and observed changes. On a connection error with an uncertain result, block the retry button and DONE until the agent leaves the error page to inspect the records. |
| `operator` | Add visible picker options, row-specific quantity controls, read-only values, menu hover and verbatim copying. Keep the original and latest visible values of table rows named in the request. |
| `dialog` | Add the six most recent complete observation and response pairs to `operator`. |
| `retain` | Include the provider's reasoning field in those pairs, held only in working memory for this episode. |

No browser arm changes sampling or raises the output cap. The two history variants use the same prompts and tools. Only the length of prior reasoning is recorded. The integrity check can reconstruct the prompts, visible history, executed actions and application results. It cannot reconstruct transient reasoning or rerun the model deterministically.

```bash
python cloud/browser_jobs.py preflight mixedA --mixed --previous fixturesA,faultsA
python cloud/browser_study.py run mixedDevA direct,journal,operator,dialog,retain --split mixed_dev
rev=$(python -c 'import json; print(json.loads(open("results/mixedDevA.jsonl").readline())["revision"])')
python cloud/browser_study.py run mixedDevB direct,journal,operator,dialog,retain --split mixed_dev --revision "$rev"
python cloud/browser_study.py select pickB mixedDevA,mixedDevB journal,operator,dialog,retain mixedA --baseline direct
python cloud/browser_study.py confirm mixedTestA pickB mixedA
python cloud/browser_study.py confirm mixedTestB pickB mixedA
python cloud/browser_study.py compare finalB mixedTestA,mixedTestB pickB mixedA
python cloud/browser_study.py recheck checkedC mixedTestA,mixedTestB --shards 57
```

The [protocol](../results/b7protocol.json) gives one third weight each to MiniWoB++, ordinary desk operations and interrupted desk operations. The two interruption outcomes receive equal weight within a request. Selection and confirmation use that same weighting. The primary comparison is against `direct`. The incumbent `guide` and prior recovery policy `journal` provide additional context. The combined interval resamples requests independently within each setting, keeping policy pairs, both repetitions and both write outcomes together.

To check the published results without running the model, use the commands below. The verifier submits a CPU Job. It checks each plan, manifest, trial, frozen choice and timing summary, then recomputes the paired comparisons. Checking the retests also requires the archived workers in the original private bucket. Omit the three `bk` names when working from the redacted exports alone. The chart command only formats existing results.

```bash
python cloud/verify_browser.py verifyCopy b5 b6 b7 b8 b9 b10 b11 b12 b13 b14 b15 b16 b17 b18 bk12 bk14 bk16
python cloud/browser_chart.py
```

## Did the agent see the result?

The separate [readback audit](../cloud/browser_readback.py) considers only episodes whose final desk state passed. It matches the desired changes against the complete page text included in each decision prompt. It requires the right reference and values in a displayed table row or stored detail view. For new records it requires a new identifier. For deletions it accepts a named deletion receipt or absence from a complete, unfiltered list. A draft, provisional confirmation or page returned after the last decision is insufficient. A second measure also excludes pages with an immediate save or deletion receipt. These are checks on what was visible, with no claims about the model's internal interpretation.

The original audit can combine evidence from different stages of the task. The newer `--changes` option takes a reconstruction report. The reconstruction records the last step that changed the backend digest. The audit then requires evidence in inputs after that change. For the shell, this includes a tool response to the command containing the change if another model turn followed. A script that prints only a summary can fail this verbatim check. Checklist evidence must include the final titles, order and checked states. Draft-only attempts are excluded from write readback and scored separately by the untouched store and open form. The independent pass verdict never depends on any of these evidence checks.

### Provisional receipts

The [sync experiment](../cloud/sync_desk.py) tests another failure mode. Its first effective save shows a provisional copy of the submitted values and tells the user to check the workspace. In one condition the fields are stored as shown. In the other, the service silently restores the first changed field with a valid prior value. For a creation it substitutes a different valid dropdown default. The rule uses the submitted record and schema, independently of the requested answer. Opening the list reveals the persisted state. Any later correction saves normally. This models a sync conflict deterministically. There is no actual background queue.

The same 54 unused requests run in both conditions in two repeats. Five of the nine existing desk families are reserved during this specific pilot. All nine appeared earlier in other experiments. This study tests new instances and a new fault, with no claim that these are new workflows. The original controller `operator` for this study is the winner of the mixed development round. `revisit` blocks DONE on a provisional receipt, records a visible submission under its reference, and reports differences on a later list. The [protocol](../results/b8protocol.json) also retains the controlled `dialog` versus `retain` comparison independent of the development winner.

```bash
python cloud/browser_jobs.py preflight syncA --sync --previous fixturesA,faultsA,mixedA
python cloud/browser_study.py run syncBase operator --split sync_dev
python cloud/browser_study.py run syncDevA operator,dialog,retain,revisit --split sync_dev
rev=$(python -c 'import json; print(json.loads(open("results/syncDevA.jsonl").readline())["revision"])')
python cloud/browser_study.py run syncDevB operator,dialog,retain,revisit --split sync_dev --revision "$rev"
python cloud/browser_study.py select pickC syncDevA,syncDevB dialog,retain,revisit syncA --baseline operator
python cloud/browser_study.py confirm syncTestA pickC syncA
python cloud/browser_study.py confirm syncTestB pickC syncA
python cloud/browser_study.py compare finalC syncTestA,syncTestB pickC syncA
python cloud/browser_study.py recheck checkedD syncTestA,syncTestB --shards 48
python cloud/browser_study.py readback evidenceA testA,testB
python cloud/browser_study.py readback evidenceB lossA,lossB
python cloud/browser_study.py readback evidenceC mixedTestA,mixedTestB
python cloud/browser_study.py readback evidenceD syncTestA,syncTestB
```

## Menus, trees and unfinished forms

Three MiniWoB++ families accounted for most of the remaining failures in the mixed comparison. We used those traces for development, then reserved four new cases per family and added ten previously unused families. The [inventory](../results/b9fixtures.json) excludes every earlier starting fingerprint. Some sites have visible content with no control that the driver can index. These remain in the denominator. The [protocol](../results/b9protocol.json) freezes the challenger before either confirmation repeat. The reference `guide` and incumbent `operator` run on the same fixtures.

The `landmarks` policy distinguishes a folder disclosure from the name of the folder or file. It identifies menu parents, moves the pointer over them and allows the submenu to open before indexing the new state. It uses rendered labels and the styling of visible icons. The `finalize` variant also asks for a one-time draft review if the agent tries to finish with a final submission button still present. A second DONE is allowed. The controller never submits on the agent's behalf.

```bash
python cloud/browser_jobs.py preflight controlsA --controls --previous fixturesA,faultsA,mixedA,syncA
python cloud/browser_study.py run controlsDevA operator,landmarks,finalize --catalog controlsA --split controls_dev
rev=$(python -c 'import json; print(json.loads(open("results/controlsDevA.jsonl").readline())["revision"])')
python cloud/browser_study.py run controlsDevB operator,landmarks,finalize --catalog controlsA --split controls_dev --revision "$rev"
python cloud/browser_study.py select pickD controlsDevA,controlsDevB landmarks,finalize controlsA --baseline operator
python cloud/browser_study.py confirm controlsTestA pickD controlsA
python cloud/browser_study.py confirm controlsTestB pickD controlsA
python cloud/browser_study.py compare finalD controlsTestA,controlsTestB pickD controlsA
python cloud/browser_study.py recheck checkedE controlsTestA,controlsTestB --shards 60
```

## Further rounds with matched starts

The following example uses new names for the published populations. The same seeds now serve as regression cases. For a new holdout, add seeds or families in [browser_cases.py](../cloud/browser_cases.py), preflight against all previous catalogs, inspect development traces and freeze the choice before requesting confirmation. Do not select prompts on the confirmation rows. Keep the two development revisions identical and pass the catalog to each run. Some preflights substitute the next distinct seed when upstream generates the same starting screen twice.

| Population | Development baseline | Challengers | Independent endpoint |
|---|---|---|---|
| Widgets | `landmarks` | `gestures`, `conversation`, `continuity` | Full MiniWoB++ reward on a set enriched for difficult widgets |
| Intent | `operator` | `gestures`, `continuity` | Requested form stays open with zero POSTs, or one exact POST when requested |
| TodoMVC | `continuity` | `keyboard`, `keymemory` | Exact order, identifiers, statuses and titles, both on screen and after reload |
| Pointer | `continuity` | `point`, `pointmemory` | Full MiniWoB++ reward including selection, formatting and reordering |
| Cross | `pointmemory` | `brief`, `live` | Equal-weight mean of verified completion in six settings |
| Layout | `pointmemory` | `layout`, `spatial` | Full MiniWoB++ reward on grids, formatting and diagrams |
| Records | `keymemory` | `rows`, `guarded` | Exact order and original identities after multiple changes to ten similar items |

`ADJUST` uses focused arrow keys for bounded slider changes. `DRAG` moves the mouse over consecutive visible slots. `SCROLL` uses the wheel. `SELECT` accepts a complete list for a native multi-select. `KEY` permits Enter, Escape or Tab on a focused input. `DBLCLICK` opens a rendered row label. `HIGHLIGHT` locates a visible block or unique substring and drags between the first and last glyph. `MOVE` drags within a sortable list. Extra affordances use visible glyphs, CSS and common widget conventions. They depend on the implementation of the page and can fail on different renderers. Only the practice-form policies tell the agent that a generic Submit can finish an exercise. The sandbox blocks external navigation.

### Two implementations of the same request

Build the [TodoMVC runtime](../cloud/todo_assets.py) before running the browser test suite. The [pinned upstream snapshot](https://github.com/tastejs/todomvc/tree/2cda67b20c555f76a67dc596f06d1721f2dd4816/examples) has persistent stores. The worker serves the original HTML, scripts and styles offline. It seeds six similar rows with three completed items and a randomly selected initial filter. The [verifier](../cloud/todo_site.py) compares ordered store contents, requires unique IDs and preservation of old identities, then opens a second tab on the same origin. New IDs are normalized for deterministic reconstruction. The original view must show all expected rows and have no unsaved draft or open editor. The evaluation uses custom requests on those apps. It is not a public TodoMVC benchmark.

The shell reference uses the unmodified upstream `DefaultAgent`, its original [task template](../src/minisweagent/config/mini.yaml) and the shared Qwen model. The [bridge](../cloud/browser_upstream.py) returns the same rendered labels and keyboard controls through a command inside an unprivileged, offline filesystem. Its commands cannot access HF credentials, browser storage, the grader or the HF volume. It can script several browser actions in one command. The experiment caps physical requests at 24 and model calls at 32 for every arm. Browser reconstruction replays the shell's recorded physical requests and verifies the transitions. It never reruns generated shell code. The comparison measures the combined effect of agent instructions and interface.

### One policy across six settings

The [cross-site protocol](../results/b14protocol.json) tests one policy without telling the model which setting or task family is running. It covers MiniWoB++, ordinary desk edits, interrupted writes, provisional receipts, draft versus commit requests and both TodoMVC implementations. The shell bridge gets the same pointer and keyboard capabilities. The original `guide` runs through the minimal live driver. The two challengers condition the tool instructions on the visible page, check pending saves and compare saved fields against the intended changes. They retain the last two (`brief`) or six (`live`) complete exchanges. No reward or verifier field is available to the policy.

The test has 90 requests and 122 starting conditions. Each agent makes two independent attempts on each condition. Each of the six settings gets one sixth of the primary score. Within a setting the paired bootstrap samples requests, keeping both variants, repeats and agents together. This gives recovery tasks the same weight as the larger MiniWoB++ sample. A pooled count of successes uses different weights. The initial fixture hash includes visible spatial layout on pages where the same text appears at different positions. A page without an indexed control still counts.

### Reading a visual layout

The pointer study exposed a problem with grids. A row-major list could place two adjacent IDs in different rows, and moving down one row could require skipping several IDs. The `layout` observation adds screen centers, dimensions and rendered fill colors for diagram elements. It gives regular grids one-based row and column numbers. The `spatial` prompt also explains screen coordinates and the difference between movement within a row and movement within a column. Both use the same keyboard and mouse controls and the same history as `pointmemory`. A hit test is still required. The model cannot issue a click at arbitrary coordinates.

The visual study uses three development instances and six confirmation instances per family. Five families are added for confirmation. On the seven diagram and color tasks introduced in this round the verifier hashes the initial screenshot to distinguish different diagrams that share the same text. This screenshot is unavailable to the model. The selection and confirmation steps work the same way as for the other studies.

### Keeping the right records during bulk edits

After a deletion, a button can keep its numeric ID while its target changes. The `rows` variant pairs each visible removal button with the title and checkbox state of its row. It asks the agent to track exceptions and work from the bottom. The `guarded` variant also requires those two values in the click request. For example, a model can request `{"op":"CLICK","id":"10","row":"East review","checked":true}`. The driver checks the observation again immediately before clicking and declines the action if the title or state differs or the label is ambiguous. A rejected action consumes a decision. A correctly matched title can still be the wrong choice for the user's request.

The [verification code](../cloud/todo_site.py) compares the original identities of all preserved records. It counts missing identities separately, even if a replacement has the right title, status and position. Both apps receive the same seed. Three of the six workflows first appear in confirmation. Each of the 30 requests is one sampling unit, including its two applications and two repeats. All arms in this study reject newlines in single-line fields. A separate commit action is available when the user requests it.

```bash
python cloud/todo_assets.py
python cloud/browser_jobs.py check
prior=fixturesA,faultsA,mixedA,syncA,controlsA
python cloud/browser_jobs.py preflight widgetsA --widgets --previous "$prior"
python cloud/browser_jobs.py preflight intentA --intent --previous "$prior,widgetsA"
python cloud/browser_jobs.py preflight todoA --todo --previous "$prior,widgetsA,intentA"
python cloud/browser_jobs.py preflight pointerA --pointer --previous "$prior,widgetsA,intentA,todoA"
python cloud/browser_jobs.py preflight crossA --cross --previous "$prior,widgetsA,intentA,todoA,pointerA"
python cloud/browser_jobs.py preflight layoutA --layout --previous "$prior,widgetsA,intentA,todoA,pointerA,crossA"
python cloud/browser_jobs.py preflight recordsA --records --previous "$prior,widgetsA,intentA,todoA,pointerA,crossA,layoutA"

run_browser_pair() {
    local population="$1" baseline="$2" candidates="$3" catalog="$4" revision
    python cloud/browser_study.py run "${population}Dev1" "$baseline,$candidates" --catalog "$catalog" --split "${population}_dev" || return 1
    revision=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))[0]["revision"])' "results/${population}Dev1_plan.json")
    python cloud/browser_study.py run "${population}Dev2" "$baseline,$candidates" --catalog "$catalog" --split "${population}_dev" --revision "$revision" || return 1
    python cloud/browser_study.py select "${population}Choice" "${population}Dev1,${population}Dev2" "$candidates" "$catalog" --baseline "$baseline"
}
run_browser_pair widgets landmarks gestures,conversation,continuity widgetsA
run_browser_pair intent operator gestures,continuity intentA
run_browser_pair todo continuity keyboard,keymemory todoA
run_browser_pair pointer continuity point,pointmemory pointerA
run_browser_pair cross pointmemory brief,live crossA
run_browser_pair layout pointmemory layout,spatial layoutA
run_browser_pair records keymemory rows,guarded recordsA
```

Record the selected policies, frozen revision, primary metric, task counts, repeats and retry rule as in [the checklist protocol](../results/b12protocol.json). The following commands run both repeats for each chosen population.

```bash
for population in widgets intent todo pointer cross layout records; do
    paired="${population}Test1,${population}Test2"
    python cloud/browser_study.py confirm "${population}Test1" "${population}Choice" "${population}A" --parallel 36 || break
    python cloud/browser_study.py confirm "${population}Test2" "${population}Choice" "${population}A" --parallel 36 || break
    python cloud/browser_study.py compare "${population}Comparison" "$paired" "${population}Choice" "${population}A" || break
    python cloud/browser_study.py recheck "${population}Check" "$paired" --shards 40 || break
done
python cloud/browser_study.py forms widgetsForms widgetsTest1,widgetsTest2
python cloud/browser_study.py calendar widgetsCalendar widgetsTest1,widgetsTest2
python cloud/browser_study.py suggestions widgetsSuggestions widgetsTest1,widgetsTest2
python cloud/browser_study.py suggestions pointerSuggestions pointerTest1,pointerTest2
python cloud/browser_study.py readback intentEvidence intentTest1,intentTest2
python cloud/browser_study.py readback todoEvidence todoTest1,todoTest2
python cloud/browser_study.py readback crossEvidence crossTest1,crossTest2
python cloud/browser_study.py readback recordsEvidence recordsTest1,recordsTest2
python cloud/browser_study.py forms crossForms crossTest1,crossTest2
python cloud/browser_study.py suggestions crossSuggestions crossTest1,crossTest2
python cloud/browser_study.py calendar crossCalendar crossTest1,crossTest2
```

The radio, autocomplete and calendar checks catch overly permissive native rewards. These diagnostics leave the frozen primary metric unchanged. For timing differences in MiniWoB++ replays, `python cloud/browser_study.py drift widgetsDrift widgetsCheck` compares fast playback with playback including up to one second of each recorded decision delay. Neither replay generates a model call or an additional completion.

An HF job can exit successfully even if the bucket mount failed to commit a file. After checking the batch and waiting for storage to settle, use `python cloud/browser_study.py replace-missing BATCH` only for an incomplete export. It keeps the original summary and looks for the missing objects both by path and by listing. It will replace a trial only once, using the same immutable worker, and retains the original job ID. The [export verifier](../cloud/verify_browser.py) checks that the original saved rows did not change and reports extreme pooled gain bounds with all replaced trials treated as unknown. These bounds describe missing data uncertainty separately from sampling intervals.

## Matching inference settings across agents

The [shell adapter](../cloud/browser_upstream.py) uses mini-SWE-agent's original DefaultAgent, its configured prompt and a restricted shell. It can call the visible browser controls through `bench browser`. The chroot runs without the grader, task fixture or HF credentials. The model can script repeated calls and inspect their output. Shell history follows the upstream loop. The bridge caps each tool response at 24,000 characters, then the original [shell template](../src/minisweagent/config/mini.yaml) shows the first and last 5,000 characters of commands with more than 10,000 characters of output. Mini-kwe can see up to 12,000 characters of page text and 42,000 of controls and normally retains six prior decisions. Brief retains two. Failure at submission for the shell means the upstream agent submitted with an incorrect state. It need not have used the browser DONE action. An identical model profile leaves these interface and history differences in place.

The [retest launcher](../cloud/browser_keep.py) loads a frozen worker and applies an [auditable patch](../cloud/browser_profile.py) for sampling, output limit, reasoning retention, shell history alignment and logging. It checks every substitution and records hashes. The adapter follows `49212cb` on branch `harness-knobs`. The 4K mini-kwe memory policies already retained reasoning. The 4K shell dropped it. Check the [retest](../results/bk12protocol.json) before interpreting a change in either agent as a tooling effect.

These commands require access to the original private archives and fresh output names. Each `prepare` reserves the corresponding `bk` prefix. For a new run, use a copy of the archived inputs with an unused prefix or run the native policies on new tasks as below. Repeat zero is a smoke test excluded from inference.

```bash
for study in b12 b14 b16; do
    prefix="bk${study#b}"
    python cloud/browser_keep.py prepare "$study" || break
    for repeat in 0 1 2; do
        python cloud/browser_keep.py run "$prefix" "$repeat" --parallel 24 || exit 1
    done
    python cloud/browser_keep.py compare "$prefix" || break
    batches="${prefix}test1,${prefix}test2"
    python cloud/browser_study.py recheck "${prefix}checked" "$batches" --shards 36 || break
    python cloud/browser_study.py readback "${prefix}readback" "$batches" || break
done
```

## Fresh test across six settings

The [design](../results/b17design.json) pins the controller revision and selection rule before development. The browser runs on 116 test requests, 154 distinct starts per arm and run. The two versions of an interrupted write, pending receipt, submit intent or checklist request stay together when resampling. MiniWoB++ contains 60 requests, including eight families absent from earlier development. The five other settings have 18, 9, 9, 6 and 14 requests. Equal weighting gives each setting one sixth of the primary metric. The pooled attempt rate is descriptive.

Pointmemory is the incumbent. Layout supplies geometry, grid coordinates and rendered SVG text. Review adds observed changes to the action history, font size, a brightness grid for reference images, row checks, and comparison of saved fields with previous entries. The richer rendering features include counts of polygon vertices when available. The original shell gets the richest observation and available browser controls. Only the mini-kwe controller enforces its own row or pending-receipt checks. No arm gets verifier output.

For a repeat, set `prior` to a comma-separated list of earlier inventories present in the private bucket, excluding the original test being repeated. A new task holdout needs fresh cases in [the population generator](../cloud/browser_cases.py). The `develop` command pins one source archive, runs both development repeats, asks an HF Job to select the challenger and writes the [protocol](../results/b17protocol.json) before confirmation. Both test repeats use that same archive. The selected challenger and the alternative are both reported. Do not select again after opening test results.

```bash
python cloud/browser_jobs.py preflight freshA --fresh --previous "$prior"
python cloud/browser_study.py develop freshRun results/b17design.json freshA --parallel 24
python cloud/browser_study.py confirm freshRuntest1 freshRunselection freshA --parallel 36
python cloud/browser_study.py confirm freshRuntest2 freshRunselection freshA --parallel 36
paired=freshRuntest1,freshRuntest2
python cloud/browser_study.py compare freshRuncomparison "$paired" freshRunselection freshA
python cloud/browser_study.py recheck freshRunchecked "$paired" --shards 64
for check in readback forms suggestions calendar; do
    python cloud/browser_study.py "$check" "freshRun$check" "$paired" || break
done
python cloud/browser_study.py readback freshRunafter "$paired" --changes freshRunchecked
python cloud/browser_study.py diagnose freshRundiagnosis "$paired" pointmemorykeep
```

For a single command after `develop`, replace the steps starting at `confirm` with the following. Choose one path. The dry run checks the design, selected revision and catalog digest and prints the trial count. The live command splits concurrency across the two repeats, compares paired outcomes, diagnoses disagreements, reconstructs the actions and runs applicable readback and native-reward checks. It refuses to overwrite a started comparison. Use `resume` or `collect` on interrupted batches, then run the remaining commands separately.

```bash
python cloud/browser_study.py evaluate freshRun --dry-run
python cloud/browser_study.py evaluate freshRun --parallel 48 --shards 32
```

The browser worker checks the requested inference profile on each call and records counts of turns with prior reasoning. It discards the private reasoning field from exported decisions. These checks cover requests sent to the provider. They cannot establish how the provider sampled internally.

## Testing removal rules

The [next design](../results/b18design.json) compares Review with a table of visible labels, status and control IDs, and a second variant with a [removal preview](../src/minikwe/row_scope.py). The preview intersects the agent's conditions, including a literal whole phrase, checked state, named items and exclusions. Later removals must still match a selected title and status. Replacing the preview changes the selection. It neither edits the page nor infers the correct rule from the scorer. A mistaken rule can still select the wrong entries.

Use the sequence above with `--scope`, the second design file, a new prefix and a new catalog. Run both readback commands. Omit the three MiniWoB++ audits. Each development run has nine requests, two apps and three policies. Each test run has 48 requests, two apps and four policies. Of the 48, 30 use five new workflows involving similar tags, status conditions or mixed edits. Both applications are the same pinned TodoMVC implementations. The 95% paired interval resamples 48 requests and keeps both apps and both runs together.

## Pointer stability and visible canvas geometry

The [targeting study](../results/b19rdesign.json) pairs 80 MiniWoB++ tasks in 20 families. Five families were absent from earlier development. Stable moves the pointer, waits for two animation frames and checks that the original element still receives the hit. It returns control to the model if the target changes. A page can still change after the check.

Geometry adds position and selection instructions and a coarse convex outline for up to three visible canvases. It uses only screenshots clipped to small, in-viewport canvases in normal page flow. Foreground detection assumes a fairly uniform background near the upper left corner. A convex boundary loses holes and concave edges and can merge separate shapes. This is a limited text description for a text model.

Use the fresh procedure above with `--target` and the targeting design. Run `forms`, `suggestions` and `diagnose` with baseline `reviewkeep`. Omit calendar and readback. The shell gets the same rendered geometry and stable-click executor. The corrected experiment uses the prefix `b19r`. Its inventory is `b19fixtures`. The [excluded development run](../results/b19invalid.json) failed its inference settings check before selection.

## Related records and recovery after later writes

The [linked-record study](../results/b20design.json) has 40 paired requests. Use `--linked` and the linked design with a fresh prefix. Run both readbacks and `diagnose` with baseline `reviewkeep`. Omit all MiniWoB++ audits. Each request runs once per import condition in each repeat. A successful outcome must preserve every unrelated record and field. The independent stricter analysis also requires every changed row to appear in an input after the final change, on a separate page without a save receipt.

Inspect adds an instruction to recheck all changes together. Crosscheck tracks the labeled values submitted before a visible save receipt, invalidates earlier checks on another save and reports differences from later tables. The controller cautions once on an unverified DONE. It cannot change a record by itself. A wrong submission can match the stored values exactly. Matching the user's request is still the model's responsibility.

The [verification script](../cloud/verify_browser.py) also computes a post hoc sensitivity check for this study. It identifies shell failures that ended the browser in at most two actions with no changed records. It gives each of these a hypothetical pass, retaining every other outcome and the request-level bootstrap. This deliberately extreme assumption bounds how much this closing behavior alone could explain. It does not estimate the success rate of an alternative shell interface.

## Filtered checklists

The [filtered-list design](../results/b21design.json) uses `--filtered` with a fresh prefix and catalog. The first six seeds per workflow that open in Active or Completed give 24 new requests. All four workflows appeared in the earlier list study. Development uses separate seeds in two workflows. Run `develop` then `evaluate` as above. The single prespecified candidate is Coverage. Both repeats on both sites stay together in each of 10,000 paired bootstrap draws.

Scope can preview a subset while another filter hides matches. Coverage asks to open All before accepting a preview. When the agent tries to finish, it flags remaining selected entries or an active filter once per unchanged screen. It accepts a second DONE, since the user's goal may have changed what should be removed. The guard sees only the page and the agent's selection. It cannot certify that a selection matches the request.

## Reconstructing the reports

Use `drift NAME CHECK` for any recheck with divergent actions. It compares immediate and paced execution of recorded actions without querying the model or replacing scores. `diagnose` counts paired gains, regressions, repeat consistency and browser completion claims. These reports are descriptive. A premature shell submission can occur without a DONE browser action.

The following commands use the original private HF Jobs and archived worker sources. Choose new output names to keep earlier summaries. The verifier checks the published accounting when `results/browserhours.json` exists. The three historical retests reuse their original task inventories by design.

```bash
rounds="b5 b6 b7 b8 b9 b10 b11 b12 b13 b14 b15 b16 b17 b18 b19r b20 b21 bk12 bk14 bk16"
python cloud/browser_usage.py costsAgain $rounds
python cloud/verify_browser.py verificationAgain $rounds
python cloud/browser_chart.py
```

## Try one task

Use a fresh batch name. The demo defaults to `reviewkeep`. The command submits one complete episode and returns its action types, application events and independent verdict. The private trajectory contains the observations and model messages.

```bash
python cloud/browser_study.py demo demoA file_expense --seed 26325 --policy journal --interruption accepted
python cloud/browser_study.py demo demoB file_expense --seed 26325 --policy journal --interruption dropped
python cloud/browser_study.py demo demoC search-engine --seed 12210
python cloud/browser_study.py demo demoD file_expense --seed 26325 --policy revisit --interruption reverted
python cloud/browser_study.py demo demoE navigate-tree --seed 28292 --policy landmarks
python cloud/browser_study.py demo demoF triage --seed 61102 --implementation jquery --policy keymemory
python cloud/browser_study.py demo demoG highlight-text-2 --seed 81184 --policy pointmemory
python cloud/browser_study.py demo demoH drag-items-grid --seed 452000 --policy spatial
python cloud/browser_study.py demo demoI prune --seed 512000 --implementation vanillajs --policy guarded
python cloud/browser_study.py demo demoJ intersection --seed 887420 --implementation jquery --policy scopekeep
python cloud/browser_study.py demo demoK file_expense --seed 887415 --policy reviewkeep --interruption reverted
python cloud/browser_study.py demo demoL count-sides --seed 887426 --policy geometrykeep
python cloud/browser_study.py demo demoM exchange --seed 887430 --policy crosscheckkeep --interruption imported
python cloud/browser_study.py demo demoN cancel --seed 822002 --implementation jquery --policy coveragekeep
```

The demo does not contribute to any comparison. To use the controller with another isolated site, supply a Playwright page, goal, policy and empty scratch directory to `minikwe.browser.interact`. Configure network isolation in the caller. A terminal callback may signal that the episode has ended. Run a separate application verifier after control returns. The controller's `done` status describes only the agent's declaration.
