"""Reconcile both keep repeats against the original Easy task identities and inspect private traces."""

import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from analysis import compare, fixture, paired
from inspect_runs import summarize
from office_round_report import audit
from tool_metrics import read

ARMS = ("publisherkeep", "auditorkeep", "surveyorkeep")
ROOT = Path("/out")
REFERENCE = "f1bofficepublisher"


def digest(rows: list[dict]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def inspect(row: dict) -> tuple[str, Counter]:
    prompt, counts = audit(ROOT, row)
    folder = ROOT / row["batch"] / "office" / row["policy"] / str(row["index"])
    details = json.loads((folder / "result.json").read_bytes())["details"]
    blocks = details["rubrics"]
    misses = [sum(not passed for passed, _ in b["checks"].values()) for b in blocks]
    score = sum(b["weight"] for b, n in zip(blocks, misses, strict=True) if n == 0)
    maximum = sum(b["weight"] for b in blocks)
    if (
        row["score"] != round(score / maximum, 4)
        or row["passed"] != (score == maximum)
        or row["details"]["total_score"] != score
        or row["details"]["max_score"] != maximum
        or row["details"]["blocks_passed"] != misses.count(0)
        or row["details"]["criteria"] - row["details"]["criteria_passed"] != sum(misses)
    ):
        raise ValueError(f"Inconsistent rubric score in {folder}")
    counts["single_miss_blocks"] = misses.count(1)
    counts["million_token_episodes"] = int(row["tokens"] >= 1_000_000)
    counts["million_token_total"] = row["tokens"] if counts["million_token_episodes"] else 0
    counts["episodes_with_invalid_write"] = int(counts["invalid_write_json"] > 0)
    return prompt, counts


def examine(rows: list[dict], config: dict, reference: dict[int, dict]) -> dict:
    by_arm = {p: [] for p in ARMS}
    prompts = {}
    with ThreadPoolExecutor(12) as pool:
        for r, (prompt, counts) in zip(rows, pool.map(inspect, rows), strict=True):
            i, p = r["index"], r["policy"]
            initial = reference[i]
            if (
                r["revision"] != config["trial_revision"]
                or r["suite"] != "office"
                or r["task_id"] != initial["task_id"]
                or r["details"]["split"] != "easy"
                or r["details"]["requires_search"]
                or fixture("office", r["details"]) != fixture("office", initial["details"])
                or not prompt
                or prompts.setdefault(i, prompt) != prompt
                or counts["cutoffs"] + counts["judge_cutoffs"] != r["length_stops"]
                or (p != "surveyorkeep" and counts["saw_value_counts"])
            ):
                raise ValueError(f"Unmatched trial at {r['batch']}/{p}/{i}")
            by_arm[p].append((i, counts))
    summary = {}
    for p, records in by_arm.items():
        total = Counter(
            invalid_json=0, invalid_write_json=0, repeated_invalid_json=0, saved_by_revise=0, saved_by_turn_ten=0
        )
        for _, record in records:
            total.update(record)
        events = (
            "cutoffs",
            "cutoffs_no_tools",
            "cutoffs_empty",
            "reasoning_only_cutoffs",
            "invalid_write_json",
            "million_token_episodes",
            "agent_cost_at_limit",
            "turns_at_limit",
        )
        total["episodes_with_history"] = sum(bool(c["calls_with_reasoning_history"]) for _, c in records)
        total["episodes_with_revisions"] = sum(bool(c["saved_by_revise"]) for _, c in records)
        summary[p] = dict(total, indices={k: sorted({i for i, c in records if c[k]}) for k in events})
    return summary


def report(config: dict) -> dict:
    reference = {r["index"]: r for r in read(ROOT, REFERENCE)}
    if sorted(reference) != config["indices"] or len(reference) != 32:
        raise ValueError("Unexpected Easy reference tasks")
    first = config["batches"][0]
    if config.get("preflight"):
        sample = summarize(ROOT, first)
        if sorted((r["policy"], r["index"]) for r in sample) != sorted((p, min(reference)) for p in ARMS):
            raise ValueError("Expected one matched first task")
        return examine(sample, config, reference)
    rows = []
    for n, batch in enumerate(config["batches"]):
        trials = read(ROOT, batch)
        if digest(trials) != config["exports"][batch]:
            raise ValueError(f"Mismatch between local and private export for {batch}")
        rows.extend(dict(r, replicate=n) for r in trials)
    if len(rows) != len(reference) * len(ARMS) * 2:
        raise ValueError("Expected two complete matched repeats")
    stats = {}
    contrasts = {}
    for arm in ARMS[1:]:
        result = compare(
            [r for r in rows if r["policy"] in (ARMS[0], arm)],
            {"office": dict(holdout=sorted(reference))},
            {"office": dict(challenger=arm)},
            baseline=ARMS[0],
            repeats=2,
        )["office"]
        stats[ARMS[0]] = result[ARMS[0]]
        stats[arm] = result["candidate"]
        contrasts[arm] = dict(score=result["paired"], perfect=result["strict"])
    averages = {}
    for p in ARMS:
        sample = [r for r in rows if r["policy"] == p]
        stats[p].update(
            tools=sum((Counter(r["tools"]) for r in sample), Counter()),
            zero_scores=sum(r["score"] == 0 for r in sample),
            regrades=sum("regrade_revision" in r["details"] for r in sample),
            unreadable_packages=sum(r["details"].get("unreadable_packages", 0) for r in sample),
            criterion_fraction=mean(r["details"]["criteria_passed"] / r["details"]["criteria"] for r in sample),
        )
        averages[p] = [
            {k: mean(r[k] for r in sample if r["index"] == i) for k in ("score", "cost", "tokens", "steps")}
            for i in sorted(reference)
        ]
        if p != ARMS[0]:
            for key in ("cost", "tokens", "steps"):
                contrasts[p][key] = paired(averages[ARMS[0]], averages[p], key)
    return dict(
        trial_revision=config["trial_revision"],
        stats=stats,
        contrasts=contrasts,
        surveyor_vs_auditor={
            key: paired(averages["auditorkeep"], averages["surveyorkeep"], key) for key in ("score", "cost", "tokens")
        },
        traces=examine(rows, config, reference),
    )


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    (ROOT / config["output"]).write_text(json.dumps(report(config), indent=2) + "\n")
