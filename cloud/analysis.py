"""Recompute paired metrics from de-identified rows inside HF Jobs."""

import json
import random
from collections import Counter
from pathlib import Path
from statistics import mean

from inspect_runs import summarize


def describe(rows: list[dict]) -> dict:
    d = [r["details"] for r in rows]
    metrics = dict(
        tasks=len(rows),
        pass_count=sum(r["passed"] for r in rows),
        score=mean(r["score"] for r in rows),
        steps=mean(r["steps"] for r in rows),
        repeats=sum(r["repeats"] for r in rows),
        errors=sum(r["errors"] for r in rows),
        length_stops=sum(r["length_stops"] for r in rows),
        truncated_tools=sum(r["truncations"] for r in rows),
        statuses=dict(Counter(r["status"] for r in rows)),
        cost=sum(r["cost"] for r in rows),
        tokens=sum(r["tokens"] for r in rows),
        model_seconds=sum(r["seconds"] for r in rows),
    )
    suite = rows[0]["suite"]
    if suite == "automation":
        metrics["failed_assertions"] = Counter(f for item in d for f in item["failed"])
        metrics["domains"] = {
            domain: mean(r["score"] for r in rows if r["details"]["domain"] == domain)
            for domain in sorted({item["domain"] for item in d})
        }
    if suite == "office":
        metrics.update(
            files=sum(x["files"] for x in d),
            empty=sum(x["files"] == 0 for x in d),
            reopened=sum(r["read_after_last_write"] for r in rows),
            judge_calls=sum(r["judge_calls"] for r in rows),
            shortened=sum(x["truncated"] for x in d),
        )
        for key in ["blocks", "blocks_passed", "criteria", "criteria_passed"]:
            metrics[key] = sum(x[key] for x in d)
    if suite in ("web", "replay"):
        actions = (
            [step for x in d for step in x["actions"]]
            if suite == "replay"
            else [dict(x, correct=r["passed"]) for x, r in zip(d, rows)]
        )
        metrics["decisions"] = len(actions)
        metrics["sites"] = len({x["website"] for x in d})
        metrics["step_statuses"] = Counter(status for x in d for status in x.get("statuses", []))
        for key in ("element", "operation", "available", "rendered", "correct"):
            metrics[key] = sum(x[key] for x in actions)
        metrics["by_op"] = {
            op: [
                sum(x["correct"] for x in actions if x["expected_op"] == op),
                sum(x["expected_op"] == op for x in actions),
            ]
            for op in sorted({x["expected_op"] for x in actions})
        }
    return metrics


def paired(a: list[dict], b: list[dict], key: str) -> dict:
    deltas = [y[key] - x[key] for x, y in zip(a, b, strict=True)]
    rng = random.Random(20261216)
    samples = sorted(sum(rng.choices(deltas, k=len(deltas))) / len(deltas) for _ in range(10000))
    return dict(
        delta=mean(deltas),
        interval=[samples[249], samples[9749]],
        wins=sum(v > 0 for v in deltas),
        ties=deltas.count(0),
        losses=sum(v < 0 for v in deltas),
    )


def fixture(suite: str, details: dict) -> tuple:
    if suite == "automation":
        return (details["contract_sha256"],)
    if suite == "office":
        return tuple(details[k] for k in ("revision", "split", "protocol", "max_score", "blocks", "criteria"))
    if suite == "replay":
        return (details["website"], *(fixture("web", action) for action in details["actions"]))
    return tuple(details[k] for k in ("website", "available", "rendered", "expected_op"))


def reduce_trials(rows: list[dict], repeats: int) -> tuple[dict, list[dict]]:
    metrics = describe(rows)
    if repeats == 1:
        return metrics, rows
    tasks = [rows[i : i + repeats] for i in range(0, len(rows), repeats)]
    metrics.update(
        tasks=len(tasks),
        trials=len(rows),
        pass_changed=sum(len({r["passed"] for r in task}) > 1 for task in tasks),
        score_range=mean(max(r["score"] for r in task) - min(r["score"] for r in task) for task in tasks),
        runs=[
            dict(score=mean(r["score"] for r in run), pass_count=sum(r["passed"] for r in run))
            for run in zip(*tasks, strict=True)
        ],
    )
    return metrics, [{key: mean(r[key] for r in group) for key in ("score", "passed")} for group in tasks]


def compare(rows: list[dict], plan: dict, selection: dict, *, baseline: str = "basic", repeats: int = 1) -> dict:
    result = {}
    seen = set()
    for suite, split in plan.items():
        choice = selection["web" if suite == "replay" else suite]["challenger"]
        expected = [(i, n) for i in sorted(split["holdout"]) for n in range(repeats)]

        def key(row: dict) -> tuple[int, int]:
            return row["index"], row.get("replicate", 0)

        def cohort(policy: str) -> list:
            trials = sorted([r for r in rows if r["suite"] == suite and r["policy"] == policy], key=key)
            if list(map(key, trials)) != expected:
                raise ValueError(f"Incomplete or duplicated {suite}/{policy}")
            return trials

        if baseline == choice or set(split["holdout"]).intersection(split.get("dev", [])):
            raise ValueError("Invalid baseline or overlapping folds")
        a, b = cohort(baseline), cohort(choice)
        ids = [r["task_id"] for r in a[::repeats]]
        if len(set(ids)) != len(ids) or set(ids) & seen:
            raise ValueError("Reused tasks")
        seen.update(ids)
        for i, pair in enumerate(zip(a, b, strict=True)):
            reference = a[i - i % repeats]
            for trial in pair:
                if trial["task_id"] != reference["task_id"] or trial["revision"] != reference["revision"]:
                    raise ValueError("Unmatched task or source revision")
                if fixture(suite, trial["details"]) != fixture(suite, reference["details"]):
                    raise ValueError(f"Mismatched {suite} fixtures")
        a_stats, a_means = reduce_trials(a, repeats)
        b_stats, b_means = reduce_trials(b, repeats)
        result[suite] = {
            "challenger": choice,
            baseline: a_stats,
            "candidate": b_stats,
            "paired": paired(a_means, b_means, "score"),
            "strict": paired(a_means, b_means, "passed"),
        }
    if sum(s[baseline]["tasks"] * 2 * repeats for s in result.values()) != len(rows):
        raise ValueError("Unexpected rows")
    return result


if __name__ == "__main__":
    root = Path("/out")
    run = json.loads(Path("analysis-config.json").read_text())
    rows = [r for batch in run["batches"] for r in summarize(root, batch)]
    report = compare(rows, run["plan"], run["selection"])
    report["accounting"] = {}
    development = [r for b in run["development"] for r in summarize(root, b)]
    for split, trials in [("evaluation", rows), ("development", development)]:
        report["accounting"][split] = {k: sum(r[k] for r in trials) for k in ("cost", "tokens", "steps", "judge_calls")}
        report["accounting"][split]["trials"] = len(trials)
    dev = [r for r in development if r["suite"] == "automation"]
    combined = dev + [r for r in rows if r["suite"] == "automation"]
    full = {}
    for p in ("basic", "verify"):
        runs = [r for r in combined if r["policy"] == p]
        if sorted(r["index"] for r in runs) != list(range(30)):
            raise ValueError("Incomplete public split")
        full[p] = describe(runs)
    report["public_including_dev"] = full
    if run.get("diagnostic"):
        bounded = sorted(summarize(root, run["diagnostic"]), key=lambda r: r["index"])
        reference = sorted([r for r in combined if r["policy"] == "verify"], key=lambda r: r["index"])
        if [r["task_id"] for r in reference] != [r["task_id"] for r in bounded]:
            raise ValueError("Unpaired diagnostic")
        full["bounded"] = describe(bounded)
        full["bounded"].update(
            blocked=sum(r["blocked"] for r in bounded),
            max_executed=max(sum(r["tools"].values()) - r["blocked"] for r in bounded),
        )
        report["diagnostic_vs_verify"] = dict(
            paired=paired(reference, bounded, "score"), strict=paired(reference, bounded, "passed")
        )
    (root / "summary.json").write_text(json.dumps(report, indent=2))
