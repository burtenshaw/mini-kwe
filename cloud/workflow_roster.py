"""Small matched workflow pilot with a conditional second retest on disjoint public tasks."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from analysis import compare
from tool_metrics import read
from tools_study import CONFIRM, DEV
from workflow_round_traces import ROOT, audit, cutoffs

CONTROL, CANDIDATE = "deliberatekeep", "rosterkeep"
PILOT = [*DEV["automation"], 11, 23, 29]
REMAINING = sorted(set(CONFIRM["automation"]) - set(PILOT))


def promising(comparison: dict) -> bool:
    return comparison["strict"]["delta"] > 0 and comparison["paired"]["delta"] >= 0


def reviews(row: dict) -> dict:
    path = ROOT / row["batch"] / "automation" / CANDIDATE / str(row["index"]) / "trace.json"
    messages = json.loads(path.read_bytes())["messages"]
    replies = iter(m["content"] for m in messages if m["role"] == "tool")
    checks = []
    first = None
    for turn, msg in enumerate((m for m in messages if m["role"] == "assistant"), 1):
        for call in msg.get("tool_calls", []):
            fn = call["function"]
            reply = next(replies)
            if reply.startswith(("Invalid JSON.", "Truncated batch.", "Arguments must")):
                continue
            if fn["name"] == "api_fetch" and not first:
                if json.loads(fn["arguments"]).get("method") not in ("GET", "HEAD"):
                    first = turn
            if fn["name"] == "review_roster" and reply.startswith("{") and reply.endswith("}"):
                check = json.loads(reply)
                checks.append(
                    dict(
                        turn=turn,
                        included=check["included"],
                        excluded=check["excluded"],
                        repeated=len(check["repeated"]),
                        unseen=len(check["unseen"]),
                    )
                )
    return dict(batch=row["batch"], index=row["index"], first_other_method=first, checks=checks)


def report(root: Path, batches: list[str], replication: bool, *, traces: bool = True) -> dict:
    tasks = REMAINING if replication else PILOT
    if len(set(batches)) != len(batches) or len(batches) != 2 * len(range(0, len(tasks), 9)):
        raise ValueError("Provide two matched attempts per block")
    rows = []
    for n, batch in enumerate(batches):
        block, repeat = divmod(n, 2)
        group = read(root, batch)
        expected = [(p, i) for p in (CONTROL, CANDIDATE) for i in tasks[9 * block : 9 * block + 9]]
        if sorted((r["policy"], r["index"]) for r in group) != sorted(expected):
            raise ValueError(f"Unmatched block {batch}")
        rows.extend(dict(r, replicate=repeat) for r in group)
    (revision,) = {r["revision"] for r in rows}
    comparison = compare(
        rows,
        {"automation": {"holdout": tasks}},
        {"automation": {"challenger": CANDIDATE}},
        baseline=CONTROL,
        repeats=2,
    )["automation"]
    result = dict(batches=batches, tasks=tasks, revision=revision, comparison=comparison)
    if traces:
        with ThreadPoolExecutor(12) as pool:
            checks = list(pool.map(reviews, [r for r in rows if r["policy"] == CANDIDATE]))
        result.update(traces=audit(rows), cutoffs=cutoffs(batches), reviews=checks)
    return result


def study(prefix: str, replication: bool = False, revision: str = "") -> None:
    from huggingface_hub import bucket_info
    from launch import BUCKET, launch, upload
    from loop import wait
    from tool_report import analyze

    if not prefix.isalnum() or not bucket_info(BUCKET).private:
        raise ValueError("Use an alphanumeric prefix and private bucket")
    if replication:
        pilot = json.loads(Path(f"results/{prefix}pilot.json").read_bytes())
        if not promising(pilot["comparison"]) or pilot["tasks"] != PILOT:
            raise ValueError("Replication requires more full passes without a lower mean score")
        revision = pilot["revision"]
    revision = revision or upload()
    stage = "replication" if replication else "pilot"
    tasks = REMAINING if replication else PILOT
    batches = []
    for offset in range(0, len(tasks), 9):
        block = prefix + stage + str(offset // 9)
        indices = ",".join(map(str, tasks[offset : offset + 9]))
        pair = [block + "a", block + "b"]
        with ThreadPoolExecutor(2) as pool:
            jobs = [
                pool.submit(launch, name, "automation", policies, indices, revision=revision)
                for name, policies in zip(pair, [f"{CONTROL},{CANDIDATE}", f"{CANDIDATE},{CONTROL}"], strict=True)
            ]
            for job in jobs:
                job.result()
        wait(pair)
        batches.extend(pair)
    analyze(prefix + stage, dict(batches=batches, replication=replication), worker="workflow_roster")


if __name__ == "__main__":
    if sys.argv[1:] and sys.argv[1].startswith("{"):
        config = json.loads(sys.argv[1])
        target = ROOT / config.pop("output")
        target.write_text(json.dumps(report(ROOT, **config), indent=2) + "\n")
    else:
        import typer

        typer.run(study)
