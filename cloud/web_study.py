"""Measure replay accuracy and the cost of the page index on a fresh Mind2Web sample."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from analysis import compare, describe, paired
from tool_metrics import read
from tool_traces import audit

ARMS = ("upstream", "checkpoint", "guide", "navigator", "scout")
INDICES = list(range(11000, 11100))
PAIRS = (("checkpoint", "guide"), ("upstream", "guide"), ("navigator", "guide"), ("guide", "scout"))


def run(prefix: str, revision: str = "") -> None:
    from launch import launch, upload
    from loop import wait

    rev = revision or upload()

    def submit(policy: str) -> None:
        batch = prefix + policy
        launch(batch, "replay", policy, ",".join(map(str, INDICES)), revision=rev)
        wait([batch])

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(submit, ARMS))


def results(root: Path, prefix: str) -> dict:
    groups = {}
    for arm in ARMS:
        rows = sorted(read(root, prefix + arm), key=lambda r: r["index"])
        if [r["index"] for r in rows] != INDICES or any(
            r["suite"] != "replay"
            or r["policy"] != arm
            or r["efforts"] != {"low": r["steps"]}
            or r["score"] != mean(s["correct"] for s in r["details"]["actions"])
            for r in rows
        ):
            raise ValueError(f"Invalid replay arm {arm}")
        groups[arm] = rows
    (revision,) = {r["revision"] for rows in groups.values() for r in rows}
    pairs = {}
    for left, right in PAIRS:
        match = compare(
            groups[left] + groups[right],
            {"replay": {"holdout": INDICES}},
            {"web": {"challenger": right}},
            baseline=left,
        )["replay"]
        first = [[r["details"]["actions"][0] for r in groups[a]] for a in (left, right)]
        pairs[f"{left}_{right}"] = dict(
            accuracy=match["paired"], perfect=match["strict"], first=paired(*first, "correct")
        )
    stats = {
        arm: dict(describe(rows), first=sum(r["details"]["actions"][0]["correct"] for r in rows))
        for arm, rows in groups.items()
    }
    return dict(revision=revision, arms=stats, contrasts=pairs)


def report(name: str, prefix: str) -> None:
    from tool_report import analyze

    if not prefix.isalnum():
        raise ValueError("Invalid run name")
    analyze(name, dict(prefix=prefix), worker="web_study")


if __name__ == "__main__":
    if sys.argv[1] == "--worker":
        config = json.loads(sys.argv[2])
        root = Path("/out")
        prefix = config["prefix"]
        report_data = results(root, prefix)
        cohorts = [sorted(read(root, prefix + arm), key=lambda r: r["index"]) for arm in ARMS]
        with ThreadPoolExecutor(12) as pool:
            report_data["traces"] = dict(sum(pool.map(audit, zip(*cohorts, strict=True)), Counter()))
        (root / config["output"]).write_text(json.dumps(report_data, indent=2) + "\n")
    else:
        import typer

        app = typer.Typer()
        app.command()(run)
        app.command()(report)
        app()
