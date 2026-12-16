"""Paired comparison of policy arms on identical tasks, averaging repeats within each task."""

import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path


def load(batches: list[str]) -> list[dict]:
    return [row for batch in batches for row in json.loads(Path(f"results/{batch}.json").read_text())]


def interval(diffs: list[float], seed: int = 20261216) -> tuple[float, float]:
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(diffs, k=len(diffs))) / len(diffs) for _ in range(10_000))
    return means[249], means[9749]


def compare(rows: list[dict], baseline: str) -> dict:
    by = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by[r["policy"]][r["index"]].append(r)
    if baseline not in by:
        raise ValueError(f"No {baseline} trials in these batches")
    tasks = sorted(set.intersection(*(set(t) for t in by.values())))
    report = {}
    for policy, runs in by.items():
        trials = [r for i in tasks for r in runs[i]]
        score = {i: sum(r["score"] for r in runs[i]) / len(runs[i]) for i in tasks}
        passed = {i: sum(bool(r.get("passed")) for r in runs[i]) / len(runs[i]) for i in tasks}
        base = {i: sum(r["score"] for r in by[baseline][i]) / len(by[baseline][i]) for i in tasks}
        base_pass = {i: sum(bool(r.get("passed")) for r in by[baseline][i]) / len(by[baseline][i]) for i in tasks}
        diffs = [score[i] - base[i] for i in tasks]
        pass_diffs = [passed[i] - base_pass[i] for i in tasks]
        report[policy] = dict(
            tasks=len(tasks),
            trials=len(trials),
            score=round(sum(score.values()) / len(tasks), 4),
            passes=sum(bool(r.get("passed")) for r in trials),
            delta=round(sum(diffs) / len(tasks), 4),
            delta_ci=[round(x, 4) for x in interval(diffs)],
            pass_delta=round(sum(pass_diffs) / len(tasks), 4),
            pass_delta_ci=[round(x, 4) for x in interval(pass_diffs)],
            wins=sum(d > 1e-9 for d in diffs),
            losses=sum(d < -1e-9 for d in diffs),
            status=dict(Counter(r["status"] for r in trials)),
            length_stops=sum(r.get("length_stops", 0) for r in trials),
            empty=sum(r["status"] != "Submitted" or not r.get("details", {}).get("files", 1) for r in trials),
            steps=round(sum(r["steps"] for r in trials) / len(trials), 1),
            tokens_per_trial=round(sum(r["tokens"] for r in trials) / len(trials)),
            generated_per_trial=round(sum(r.get("generated_tokens", 0) for r in trials) / len(trials)),
            cost=round(sum(r["cost"] for r in trials), 3),
            seconds=round(sum(r.get("seconds", 0) for r in trials) / len(trials), 1),
            repeats=sum(r.get("repeats", 0) for r in trials),
        )
    return report


if __name__ == "__main__":
    baseline, *batches = sys.argv[1:]
    print(json.dumps(compare(load(batches), baseline), indent=1))
