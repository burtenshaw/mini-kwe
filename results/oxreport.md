# JobBench table feedback retest

**Keep `publisherkeep` as the incumbent.** Tables Plus saved inference
cost, but its four-task lead did not carry over to the other 28 tasks.
Both groups contain previously seen Easy tasks. We report them separately.

## Other 28 tasks

Across [56 fresh attempts per arm](oxremaining.json), Tables Plus scored
70.55% against Publisher’s 72.85%. The paired difference was −2.30 points
with a 95% interval [−6.40, +1.63]. It won nine tasks, tied six and lost
13. Perfect submissions fell from seven to six. Reported inference cost
fell 11.5% from $1.110 to $0.982 and tokens fell from 26.59M to 23.53M.

The arms passed almost the same number of individual criteria. Tables
Plus gained 97 and lost 99 of 2,316, but gained 43 and lost 51 complete
rubric blocks. The largest declines were on tasks 35, 3 and 5, which
together lost 14 blocks and gained one.

Tables Plus resolved 26 of 32 schema requests, including eight filename
or source lookups. Missing-table errors fell from six to two. Missing
columns rose from 36 to 40 despite similar-name guidance on 19 errors.
Both arms made 442 queries that returned rows and had four reasoning-only
length cutoffs. All 224 files opened and contained text.

The [HF audit](oxremaining_run.json) verified the [first](oxremaining1.json)
and [second](oxremaining2.json) exports against the [first](oxremaining1.jsonl)
and [second](oxremaining2.jsonl) job manifests and private traces.
One malformed judge response on task 38 required a [same-file regrade](oxregrades.jsonl)
of the two saved Tables Plus files in repeat two. The agent ran once for
that attempt. Totals include the failed judge call.

## Four-task pilot

The [pilot](oxpilot.json) met the expansion rule. Tables Plus averaged
55.77% against Publisher’s 53.08%. Its 2.69-point lead had a wide
95% interval [−16.90, +22.29]. It won two tasks and lost two. Every
trial saved files. Reported inference fell from $0.254 to $0.180 and
token use from 7.53M to 4.52M.

| Easy index | Publisherkeep | Tablespluskeep | Criteria gained / lost |
|---|---:|---:|---:|
| 24 | 49.36% | 44.23% | 5 / 6 |
| 28 | 70.27% | 89.53% | 13 / 2 |
| 36 | 87.50% | 58.83% | 1 / 6 |
| 48 | 5.19% | 30.52% | 27 / 1 |

All nine schema calls succeeded without filename resolution. Three of
six missing-column errors produced similar-name suggestions. All three
oversized exports occurred on task 48 and were followed by a successful
export. A later save does not establish that all requested data survived.
All 38 submitted files were readable and nonempty.

On task 48, the [file audit](oxfiles.json) found 7.75M and 1.80M extracted
characters in the two Tables Plus submissions. The judge received 79,997
and 79,998 characters including file headers. Five of six files were
shortened in the first repeat and one of two in the second. The first
repeat included four 9,000-row spreadsheet parts and a 7,254-row part.
Row counts alone cannot verify that those parts cover every record.

## Design

[Tables Plus](../src/minikwe/office_plus.py) keeps the Tables prompt and
adds three changes based on the [earlier tool errors](oterrors.json).

- Schema accepts exact input filenames and returns the SQL table ID.
  For workbooks with multiple sheets it asks for a specific table.
- A missing-column error suggests similar names and explains SQL quoting.
  The tool never substitutes a suggestion or retries the statement.
- An oversized export explains the shared row and character limits and
  how to check the size. It leaves any previously saved file intact.

The [frozen plan](oxplan.json) compares `tablespluskeep` with
`publisherkeep` on four previously seen tasks. It expands to the
remaining 28 only with a higher pilot mean, wins on at least two task
averages and no increase in empty submissions. The comparison measures
the full policy against Publisher. It cannot isolate the effect of
feedback alone.

Both arms used one [tested archive](oxtests.json), the
[existing Qwen keep settings](office-keep.md) and two fresh repeats.
Differences average scores within each task first. The 95% intervals
resample matched tasks 10,000 times with seed 20261216.

On the [real fixtures](oxfixtures.json) the workspace resolved all 42
table sources. It accepted eight unambiguous filenames, distinguished
two multi-sheet workbooks and rejected both oversized exports without
writing files. Missing-column feedback appeared on all 42 checks.

The [HF audit](oxpilot_run.json) rebuilt the [first](oxpilot1.json)
and [second](oxpilot2.json) exports, verified matching prompts and rubric
scores, and opened the saved files with the frozen runtime to check names
and extracted lengths against the judge records. The manifests for
[repeat one](oxpilot1.jsonl) and [repeat two](oxpilot2.jsonl) identify
each job. Only de-identified measurements leave the private bucket.

## Reproduction

Use the original HF bucket and a fresh prefix. Run the final three
commands only when the new pilot meets the expansion rule.

```sh
python cloud/office_plus.py fixtures oxnew --revision d007d96bfe494e08642273ecd905c1519bd8610992584a2fb36e36bd10bff671
python cloud/office_plus.py run oxnew
python cloud/collect.py oxnewpilot1 oxnewpilot2
python cloud/office_plus.py report oxnew
python cloud/office_plus.py files oxnew
python cloud/office_plus.py run oxnew --remaining
python cloud/collect.py oxnewremaining1 oxnewremaining2
python cloud/office_plus.py report oxnew --remaining
```
