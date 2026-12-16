# Document-only JobBench development pilot

**Retain publisherkeep.** Reader reduced missing-table errors from 11 to 4.
It scored lower on average, earned two fewer perfect scores and cost 8.8%
more. The intervals include both a loss and a gain.

| Sample | Publisherkeep | Readerkeep | Paired change in points and 95% interval | Wins / ties / losses |
|---|---:|---:|---:|---:|
| All 12 tasks | 75.13% | 72.95% | −2.18 [−7.38, +2.49] | 4 / 2 / 6 |
| Other 11 tasks | 81.31% | 78.16% | −3.14 [−8.43, +1.65] | 3 / 2 / 6 |

On task 48, Reader improved in both repeats and averaged 15.6% against
Publisher’s 7.1%. Missing-table errors on that task fell from nine to
four. The other 11 tasks accounted for only two such errors with Publisher
and none with Reader. This left little room for that fix to help elsewhere.

| Measure across 24 trials per arm | Publisherkeep | Readerkeep |
|---|---:|---:|
| Perfect scores | 9 | 7 |
| Rubric blocks passed out of 276 | 219 | 215 |
| Criteria passed out of 948 | 840 | 841 |
| Queries returning rows / all queries | 5 / 20 | 11 / 19 |
| Missing-table errors on queries / exports | 10 / 1 | 4 / 0 |
| Saved by turn 10 | 13 | 17 |
| Agent response cutoffs | 1 | 2 |
| Turn limit exits | 1 | 0 |
| Agent and judge tokens | 13.78M | 14.65M |
| Reported inference cost | $0.448 | $0.487 |

All 48 trials saw an empty inventory of SQL tables and saved files.
Each agent cutoff consumed all 16,384 tokens in reasoning without a
tool call. The judge hit its response cap once on Publisher. All trials
received scores through the standard judge with no separate regrades.

## Design

Task 48 drove 46 of 47 missing-table errors after empty inventory in the
[earlier retest](office-keep.md). This separate pilot uses fresh submissions
on previously seen Easy tasks. Its [fixed sample](ozfixtures.json) includes
that task plus 11 drawn with seed 20261216 from the other 17 eligible tasks.
Each required at least one supported document, no CSV or XLSX inputs and
no external search. We report the comparison both with and without task 48.

The opt-in `readerkeep` variant builds on `publisherkeep`. It tells the
agent to read source values from documents when inventory lists no tables.
An empty inventory and any subsequent missing-table error include an
example calculation using inline values. Both arms can run the same SQL
and export tools. [All 40 tests in tests/kwe passed](oztests.json) on the
trial archive.

Each arm ran twice on each task using the same HF model, sampling, limits
and judge as the [keep retest](office-keep.md). Pairing averages the two
scores within each task first. The 95% intervals use 10,000 paired task
resamples with seed 20261216.

## Reproduction

The [paired report](ozpilot.json) and [analysis receipt](ozpilot_run.json)
use the [first export](oz1.json) and [second export](oz2.json), checked
against the manifests for [repeat one](oz1.jsonl) and [repeat two](oz2.jsonl).
With the study's private HF bucket, choose a fresh prefix and run the
following commands.

```sh
python cloud/office_zero.py prepare oznew
python cloud/office_zero.py run oznew --revision 50668b1c305708a4462c0e1c34b46f4b7c0cbb18fac562de6cc15e4381090d9a
python cloud/collect.py oznew1 oznew2
python cloud/office_zero.py report oznew
```
