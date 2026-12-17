"""Fixed WorkArena splits and paired statistics. No credentials, network or HF Jobs."""

import hashlib
from collections import defaultdict
from statistics import mean

from knob_report import interval

PREFIXES = {"create": "form", "order": "catalog", "filter": "filter", "sort": "sort", "knowledge": "knowledge"}


def group(task: str) -> str:
    name = task.removeprefix("workarena.servicenow.")
    return "dashboard" if "chart" in name else PREFIXES[name.split("-")[0]]


def order(task: str) -> str:
    return hashlib.sha256(f"kwe-workarena-1-{task}".encode()).hexdigest()


def splits(tasks: list[str]) -> dict:
    """Hash order within each task group. The first half selects, its first type per group develops, all types test."""
    by = defaultdict(list)
    for task in sorted(tasks, key=order):
        by[group(task)].append(task)
    seen = sorted(t for members in by.values() for t in members[: (len(members) + 1) // 2])
    develop = sorted(by[g][0] for g in ("filter", "form", "catalog", "dashboard"))
    return dict(
        develop=[dict(task=t, seed=0) for t in develop],
        select=[dict(task=t, seed=1) for t in seen],
        test=[dict(task=t, seed=s) for t in sorted(tasks) for s in (2, 3)],
        seen=seen,
    )


def paired(rows: list[dict], baseline: str, types: set[str] | None = None) -> dict:
    """Pair arms on each task and seed, average seeds within a task type, then resample task types."""
    score = defaultdict(dict)
    for r in rows:
        if types is None or r["task"] in types:
            score[r["policy"]][(r["task"], r["seed"])] = float(r["passed"])
    keys = set.intersection(*(set(s) for s in score.values()))
    tasks = sorted({task for task, _ in keys})
    by_type = {p: {t: mean(s[k] for k in keys if k[0] == t) for t in tasks} for p, s in score.items()}
    report = dict(baseline=baseline, instances=len(keys), types=len(tasks), policies={})
    for policy, s in sorted(score.items()):
        diffs = [by_type[policy][t] - by_type[baseline][t] for t in tasks]
        report["policies"][policy] = dict(
            passed=int(sum(s[k] for k in keys)),
            rate=mean(s[k] for k in keys),
            difference=mean(diffs),
            interval=interval(diffs),
            wins=sum(d > 0 for d in diffs),
            losses=sum(d < 0 for d in diffs),
        )
    return report
