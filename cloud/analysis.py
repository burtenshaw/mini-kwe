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


def compare(rows: list[dict], plan: dict, selection: dict) -> dict:
    result = {}
    seen = set()
    for suite, split in plan.items():
        choice = selection["web" if suite == "replay" else suite]["challenger"]

        def cohort(policy: str) -> list:
            trials = sorted(
                [r for r in rows if r["suite"] == suite and r["policy"] == policy], key=lambda r: r["index"]
            )
            if [r["index"] for r in trials] != sorted(split["holdout"]):
                raise ValueError(f"Incomplete or duplicated {suite}/{policy}")
            return trials

        a, b = cohort("basic"), cohort(choice)
        ids = [r["task_id"] for r in a]
        if ids != [r["task_id"] for r in b] or len(set(ids)) != len(ids) or set(ids) & seen:
            raise ValueError("Non-paired or reused tasks")
        seen.update(ids)
        if any(x["revision"] != y["revision"] for x, y in zip(a, b)):
            raise ValueError("Mismatched paired source code")
        if suite == "automation" and any(
            x["details"]["contract_sha256"] != y["details"]["contract_sha256"] for x, y in zip(a, b)
        ):
            raise ValueError("Mismatched AutomationBench contracts")
        result[suite] = dict(
            challenger=choice,
            basic=describe(a),
            candidate=describe(b),
            paired=paired(a, b, "score"),
            strict=paired(a, b, "passed"),
        )
    if sum(s["basic"]["tasks"] * 2 for s in result.values()) != len(rows):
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
