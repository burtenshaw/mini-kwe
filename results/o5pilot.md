# Appendix · Shorter office drafts

**Scribe did not reduce the number of tasks with malformed write requests.**
It used fewer tokens and scored 1.1 points below surveyor, with a paired
95% interval from −13.0 to +9.0. It scored higher on five tasks, tied on
four and scored lower on three. Publisher remains the default. Scribe is
available as an experiment with `--policy scribe`.

| [Pilot results](o5pilot.json) | Surveyor | Scribe |
|---|---:|---:|
| Mean weighted score | 60.0% | 58.9% |
| Tasks with malformed write requests | 2/12 | 2/12 |
| Malformed write requests | 3 | 2 |
| Tasks with a file saved by turn 10 | 7/12 | 6/12 |
| Tasks with any file saved | 12/12 | 11/12 |
| Successful appends | 4 | 13 |
| Responses cut off during reasoning | 7 | 4 |
| Agent and judge tokens | 4.78M | 4.15M |
| Reported inference cost | $0.179 | $0.163 |

Two scribe turns qualified for a recovery reminder. The [next turn saved
a file](https://huggingface.co/jobs/burtenshaw/6b22fc8b0b2303e8158cb2b8)
after both rejections, compared with two of three for surveyor. Neither
policy [repeated a successful save](https://huggingface.co/jobs/burtenshaw/6b22fcb60b2303e8158cb32b)
on those next turns. Elsewhere the models requested identical full-file
writes four times for scribe and nine times for surveyor. Neither repeated
a successful append.

The missing submission came from another failure. On task 51 all 18 of
scribe’s attempted exports referenced an unknown column. Across both arms
all 11 responses that reached the token limit used all 4,096 tokens for
reasoning and returned neither text nor tool calls.

This pilot reuses the 12 Easy **development tasks** from the [office study](office-round.md).
The [previous retest](o4failures.json) motivated the change. Surveyor made 55
malformed write requests, including all 18 attempted writes
on the one task where surveyor saved nothing. That task was outside the
development sample. This pilot gives no held-out estimate of the effect.

## Intervention

[Scribe](../src/minikwe/office_round.py) uses surveyor’s tools and asks for a
useful first file by turn 10, with save requests under 3,000 characters.
It suggests appending short sections or exporting SQL tables. If the last
batch had a save rejected for invalid JSON and no successful saves, it
prompts the next response to make a smaller request under 1,000 characters.
Those sizes are guidance. The tool layer never replays a request.
The [regression tests](../tests/kwe/test_office_round.py) check that the
reminder skips malformed reads, successful batches and stale errors.

## Protocol

Each policy had one fresh attempt per task with the same model, runtime,
reasoning effort, temperature, turn budget and 4,096-token response limit
as the original comparison. The [HF test job](https://huggingface.co/jobs/burtenshaw/6b22fadb0b2303e8158cab09)
passed 36 tests on the [trial archive](o5dev.jsonl). The [analysis](o5pilot_run.json)
pairs the [sanitized trial records](o5dev.json) by task, checks the original
prompts and usage records, and reconstructs reminder opportunities from
tool results. Intervals use 10,000 paired task resamples with seed 20261216.
On task 45, the judge returned extra text after the JSON object. The
[recovery job](o5regrades.jsonl) graded surveyor’s saved files without
another agent attempt. Surveyor’s totals include those extra judge calls.

With a prepared private bucket and a fresh prefix, the following command
launches 24 billed agent runs, their judgments and the analysis on HF Jobs.

```bash
python cloud/office_round.py pilot freshDrafts
```
