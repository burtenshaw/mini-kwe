# JobBench Easy table tools

**Keep `tableskeep` opt-in.** It averaged 71.77% against Publisher’s
71.07%, with an uncertain 0.70-point lead. It used 19.3% fewer tokens
and cost 11.5% less. Perfect submissions fell from 11 to 8 per 64 trials.

| Sample | Publisherkeep | Tableskeep | Paired change in points and 95% interval | Wins / ties / losses |
|---|---:|---:|---:|---:|
| All 32 tasks | 71.07% | 71.77% | +0.70 [−3.56, +4.93] | 13 / 7 / 12 |
| Four reported tasks | 59.90% | 52.96% | −6.94 [−25.92, +9.49] | 1 / 1 / 2 |
| Other 28 tasks | 72.67% | 74.46% | +1.79 [−2.22, +6.05] | 12 / 6 / 10 |

## What the four reported tasks showed

| Easy index | Publisherkeep | Tableskeep | Criteria gained / lost | Blocks gained / lost |
|---|---:|---:|---:|---:|
| 24 | 44.24% | 44.24% | 10 / 8 | 2 / 2 |
| 28 | 92.23% | 83.45% | 0 / 4 | 0 / 3 |
| 36 | 93.38% | 58.83% | 1 / 9 | 0 / 6 |
| 48 | 9.74% | 25.33% | 21 / 1 | 3 / 0 |

- **24** — All 56 columns were visible. Publisher mentioned column 49
  by name in four query or export calls. Tables had no literal mentions.
  This check misses wildcard access.
- **28** — Inventory shrank from 39,125 to 6,906 characters. All 2,479
  columns across 36 tables stayed accessible. Missing-column errors
  fell from 11 to one, yet Tables lost four criteria in repeat two.
- **36** — All 593 data rows from three text files loaded. All four
  Tables exports failed, three on missing columns.
- **48** — Both headerless files retained all 86,363 rows. Tables returned
  rows on 35 of 39 queries, up from one of nine. Only ten of 31 exports
  succeeded. Twelve exceeded size limits and seven had syntax errors.
  Both attempts reached the turn limit.

Across the [full sample](otcomparison.json), Tables gained 140 criterion
passes and lost 116 against Publisher on the same task and repeat.
[Only 15 gains and 13 losses](otlosses.json) recurred in both repeats.
Blocks require every criterion to pass. Tables passed 559 of 744 versus
Publisher’s 552. Five of seven [failed schema calls](oterrors.json) used
input filenames where the tool expected table IDs.

All 128 trials saved files and received scores without separate regrades.
Tables had eight response cutoffs versus Publisher’s four. All twelve
used 16,384 tokens in reasoning alone. Inference totaled $1.257 and
28.62M tokens versus $1.421 and 35.48M, excluding HF compute and storage.

## Checks and reproduction

[Tables](../src/minikwe/office_tables.py) recognizes consistently delimited
TXT, TSV and PSV files with at least three nonblank single-line records.
[Header inference](otlayout.json) can be ambiguous. Raw text remains
readable. Inventory drops samples and then columns as needed. The paginated
`schema` tool exposes full names and examples.

The [profile](otprofile.json) and [fixture checks](otfixtures.json)
verified every imported text field. The [frozen archive](otcoverage.json)
covered 126 tables and 4,072 columns. [All 47 tests passed](ottests.json).

This retest used [32 previously seen tasks](f1bofficepublisher.jsonl),
one new archive and unchanged [Qwen keep settings](office-keep.md).
Scores average two fresh repeats per task before 10,000 paired bootstrap
resamples with seed 20261216. The four-task breakdown is descriptive.
The [HF audit](otcomparison_run.json) rebuilt [repeat one](ot1.json)
and [repeat two](ot2.json) from private traces and verified scores,
settings and checksums. Job IDs are in the [first](ot1.jsonl) and
[second](ot2.jsonl) manifests.

With the original private HF bucket and a fresh prefix, run

```sh
python cloud/office_tables.py fixtures otnew
python cloud/office_tables.py run otnew --revision 2791f5ee277ec88ac611aa0422408fc7bc1b8f4a06a8ef705e7ed6e3f1a90120
python cloud/collect.py otnew1 otnew2
python cloud/office_tables.py report otnew
```
