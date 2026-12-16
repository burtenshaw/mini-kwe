"""One generation of paired policy selection. Runs in a private HF Job."""

import json
import sys
from pathlib import Path
from statistics import mean

from inspect_runs import summarize


def select(rows: list[dict], plan: dict, candidates: list[str]) -> dict:
    if len(set(candidates)) != len(candidates) or len(candidates) < 2 or "basic" in candidates:
        raise ValueError("Provide two or more distinct alternatives to basic")
    result = {}
    for suite, split in plan.items():
        ids = sorted(split["dev"])
        if set(ids).intersection(split["holdout"]) or len(set(ids)) != len(ids):
            raise ValueError("Invalid split")
        metrics = {}
        reference = None
        for policy in ["basic", *candidates]:
            cohort = sorted(
                (r for r in rows if r["suite"] == suite and r["policy"] == policy), key=lambda r: r["index"]
            )
            if [r["index"] for r in cohort] != ids:
                raise ValueError(f"Missing, duplicate or non-development rows in {suite}/{policy}")
            tasks = [r["task_id"] for r in cohort]
            if reference is not None and tasks != reference:
                raise ValueError("Mismatched tasks")
            reference = tasks
            metrics[policy] = {
                "pass": mean(r["passed"] for r in cohort),
                "score": mean(r["score"] for r in cohort),
                "usd": mean(r["cost"] for r in cohort),
            }

        def rank(p: str) -> tuple:
            m = metrics[p]
            return (m["pass"] if suite == "automation" else m["score"], m["score"], -m["usd"])

        challenger = max(candidates, key=rank)
        result[suite] = dict(metrics=metrics, challenger=challenger, incumbent=max(["basic", challenger], key=rank))
    return result


if __name__ == "__main__":
    root = Path("/out")
    rows = [r for batch in sys.argv[3:] for r in summarize(root, batch)]
    selected = select(rows, json.loads(Path("cloud/plan.json").read_text()), sys.argv[2].split(","))
    (root / f"{sys.argv[1]}.json").write_text(json.dumps(selected, indent=2))
    print(selected)
