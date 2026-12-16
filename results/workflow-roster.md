# AutomationBench pilot for checking proposed records

**This pilot retained `deliberatekeep`.** The [discussion lookup
study](workflow-evidence.md) supersedes that decision.
Roster gained one full pass in 18 attempts but
lost 2.32 percentage points of partial credit and used 26.9% more tokens.
Both policies had identical average results on each of the four HR tasks.
We stopped after the [pilot](wrpilot.json) because partial credit fell.

| Policy | Passes per repeat | Full passes | Partial credit | Tokens | Inference cost |
|---|---:|---:|---:|---:|---:|
| `deliberatekeep` | 6, 6 | 12/18 | 92.31% | 7.46M | $0.248 |
| `rosterkeep` | 7, 6 | 13/18 | 89.99% | 9.47M | $0.278 |

The paired difference in full passes was +5.56 points (95% interval
−11.11 to +22.22). The partial-credit interval was −12.50 to +5.07.
Roster gained one pass each on competitive research and support ticket
transfer. It lost one on stakeholder mapping. In that attempt, Roster
reviewed the list twice and eventually found literal mentions of every
entry, yet made no Salesforce PATCH requests. The other three attempts
at that task made six each. Roster scored 23.5% on that attempt.

## Reading the traces

* **Goal setting** passed once per policy. The two failed attempts each
  missed a required spreadsheet row and an exclusion check. On the Roster
  attempt that failed, every proposed and excluded entry had a match.
* **Interview coordination** scored 69.6% on all four attempts. Each made
  six calendar event POSTs and seven Gmail POSTs. Both Roster attempts
  proposed six entries and excluded 16. Both missed event count, event
  exclusion and recipient checks.
* **Tool use** was high. Roster ran 19 checks in 18 attempts. In 16
  attempts it ran before the first API request using a method other than
  GET or HEAD. Some POSTs can be queries, so this is a timing indicator.
  No check flagged duplicates. Ten attempts had unmatched entries.
* **Literal matching** missed 101 of 282 submitted entries. Of these, 100
  had at least three words and 94 contained punctuation such as parentheses
  or a colon. Each had at least one component of four or more characters
  in an earlier GET reply. This suggests that labels with added context
  can defeat the lookup. A match also cannot settle conflicting eligibility
  rules. HF Job `6b23065becc075d8acb6a0ed` checked input shapes and API
  activity without exporting record contents.

## What prompted this pilot

Every agent in the [earlier retest](workflow-keep.md) missed two HR
workflows on both attempts. In goal setting, each submitted two rows
and missed both an inclusion and an exclusion check. In interview
coordination, each made six calendar event POSTs and missed event and
recipient checks.

We compared message IDs in the lists returned by the API with IDs in
individual detail replies. Two of six goal-setting attempts and four of
six interview attempts fetched all the IDs in their lists. The policies
still failed. This suggests checking how the agent applies evidence to
its proposed actions. The counts cannot establish that the agent found
every relevant source. HF Job `6b23044b0b2303e8158cdbf8` computed these
counts privately.

The [optional tool](../src/minikwe/workflow.py) `review_roster` accepts
two arrays of literal names or IDs, one for proposed actions and one for
exclusions. It checks case-insensitive duplicates and returns short
excerpts from prior GET responses for each record, flagging missing
mentions. It only inspects replies available to that agent. It never
fetches records, chooses who qualifies or performs a write. The
[instructions](../src/minikwe/workflow_round.py) ask the agent to resolve
conflicts before making group changes. Aliases, shared names, case-sensitive
IDs and incomplete evidence can all mislead a literal lookup.

## Design

The nine tasks combine the six previous development tasks with the
remaining HR cases where `deliberatekeep` missed at least once, indices
11, 23 and 29. This deliberately favors known failure cases. All tasks
had been seen before. We ran two new attempts per task and policy.
The comparison uses only these fresh scores. Before collecting them,
we required more full passes and at least equal mean partial credit for
a separate test on the 21 remaining public cases.

Both arms used one source archive, private Hugging Face Jobs, the
AutomationBench 1.5.0.1 simulator and `Qwen/Qwen4-35B-A3B:deepinfra` via
HF Inference Providers. They used the [same settings](workflow-keep.md#protocol)
with prior reasoning held in memory, low reasoning effort, 16,384 tokens
per response, 50 turns and pre-call limits of $0.25 and 1,200 seconds.
Reported costs exclude compute and storage. We averaged attempts within
each task and used 10,000 paired task bootstrap resamples with seed
20261216. The intervals omit further provider variability.

## Verification

The [HF audit](wrpilot_run.json) matched prompts, tool sets, usage and
limits. All 36 attempts submitted and reused prior reasoning. Saved
messages contained no reasoning fields. Deliberate made 314 calls and
Roster made 348. Each had 18 replies with no tool calls. Neither had
a length stop, reasoning-only cutoff or read-only stall.

All nine workflow tests passed on HF Job `6b2304c8ecc075d8acb69a2a`.
The [verification job](wrverified_run.json) reproduced the paired scores
from sanitized exports for [36 distinct trials](wrverified.json),
totaling 662 calls, 16,930,264 tokens and $0.527 in reported inference.

With the [HF setup](../docs/evaluation.md#reproduce-the-setup), use
`python cloud/workflow_roster_verify.py wr --output wrrecheck` for the
[verifier](../cloud/workflow_roster_verify.py) or
`python cloud/workflow_roster.py wrStudy` for a fresh
[pilot](../cloud/workflow_roster.py). Both submit billed HF Jobs.
