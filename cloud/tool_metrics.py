"""Reproduce second-round model selection and paired results from sanitized HF exports."""

import json
import sys
from collections import Counter
from pathlib import Path

from analysis import compare, describe
from tools_study import CONFIRM, CONTROLS, DEV


def read(root: Path, batch: str) -> list[dict]:
    rows = json.loads((root / f"{batch}.json").read_bytes())
    if not rows or any(r["batch"] != batch for r in rows):
        raise ValueError(f"Unknown trials in {batch}")
    return rows


def metrics(rows: list[dict]) -> dict:
    desc = describe(rows)
    desc["tools"] = dict(sum((Counter(r["tools"]) for r in rows), Counter()))
    return desc


def development(root: Path, batches: dict[str, list[str]]) -> dict:
    result = {}
    seen = set()
    for suite, runs in batches.items():
        stats = {}
        ids = None
        for batch in runs:
            rows = sorted(read(root, batch), key=lambda r: r["index"])
            (policy,) = {r["policy"] for r in rows}
            if (
                {r["suite"] for r in rows} != {suite}
                or policy in stats
                or [r["index"] for r in rows] != sorted(DEV[suite])
            ):
                raise ValueError(f"Wrong development sample {batch}")
            task_ids = [r["task_id"] for r in rows]
            if len(set(task_ids)) != len(rows) or (ids and ids != task_ids) or seen.intersection(task_ids):
                raise ValueError("Unmatched task ids or split overlap")
            ids = task_ids
            stats[policy] = metrics(rows)
        seen.update(ids)
        if CONTROLS[suite] not in stats:
            raise ValueError("Missing incumbent")

        def key(policy: str) -> tuple:
            s = stats[policy]
            return (s["pass_count"] if suite == "automation" else 0, s["score"], -s["tokens"])

        candidate = max((p for p in stats if p != CONTROLS[suite]), key=key)
        result[suite] = dict(challenger=candidate, control=CONTROLS[suite], stats=stats, batches=runs)
    return result


def compare_arms(rows: list[dict], suite: str, choice: str, baseline: str, repeats: int) -> dict:
    plan = {suite: dict(dev=DEV[suite], holdout=CONFIRM[suite])}
    selection = {"web" if suite == "replay" else suite: dict(challenger=choice)}
    pair = [r for r in rows if r["policy"] in (choice, baseline)]
    result = compare(pair, plan, selection, baseline=baseline, repeats=repeats)[suite]
    result["control"] = result.pop(baseline)
    result["control_name"] = baseline
    for role, policy in [("control", baseline), ("candidate", choice)]:
        result[role]["tools"] = dict(sum((Counter(r["tools"]) for r in rows if r["policy"] == policy), Counter()))
    return result


def report(root: Path, config: dict) -> dict:
    selection = development(root, config["development"])
    if selection != config["selection"]:
        raise ValueError("Candidate selection mismatch")
    seen = {r["task_id"] for sets in config["development"].values() for batch in sets for r in read(root, batch)}
    output = {"previous": {}, "upstream": {}}
    for suite, item in selection.items():
        candidate = item["challenger"]
        arms = [CONTROLS[suite], candidate, "upstream"]
        rows = [
            dict(r, replicate=i)
            for i, prefix in enumerate(config["prefixes"][suite])
            for policy in arms
            for r in read(root, f"{prefix}{suite}{policy}")
        ]
        ids = {r["task_id"] for r in rows}
        if seen & ids or len(ids) != len(CONFIRM[suite]) or {r["revision"] for r in rows} != {config["trial_revision"]}:
            raise ValueError("Overlap, cohort or archive mismatch")
        seen.update(ids)
        for key, base in [("previous", CONTROLS[suite]), ("upstream", "upstream")]:
            output[key][suite] = compare_arms(rows, suite, candidate, base, len(config["prefixes"][suite]))
    return output


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    root = Path("/out")
    result = report(root, config) if "selection" in config else development(root, config["development"])
    (root / config["output"]).write_text(json.dumps(result, indent=2) + "\n")
