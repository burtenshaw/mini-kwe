"""Development only. Test a read-progress reminder against the identical workflow prompt."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

from analysis import compare
from tool_metrics import read
from tools_study import DEV
from workflow_round_traces import ROOT, audit, cutoffs


def progress(row: dict) -> tuple[str, dict]:
    folder = ROOT / row["batch"] / "automation" / row["policy"] / str(row["index"])
    messages = json.loads((folder / "trace.json").read_bytes())["messages"]
    rejected = {
        m["tool_call_id"]
        for m in messages
        if m["role"] == "tool" and m["content"].startswith(("Invalid JSON.", "Truncated batch.", "Arguments must"))
    }
    events = dict(batch=row["batch"], index=row["index"], reminders=[], reads=0, first_other_method_turn=None)
    turn = 0
    for message in messages:
        if message.get("extra", {}).get("workflow_checkpoint"):
            if row["policy"] != "progress" or events["first_other_method_turn"]:
                raise ValueError(f"Unexpected checkpoint at {folder}")
            events["reminders"].append(turn)
        if message["role"] != "assistant" or events["first_other_method_turn"]:
            continue
        turn += 1
        for call in message.get("tool_calls", []):
            fn = call["function"]
            if fn["name"] == "api_fetch" and call["id"] not in rejected:
                if json.loads(fn["arguments"]).get("method") not in ("GET", "HEAD"):
                    events["first_other_method_turn"] = turn
                    break
                events["reads"] += 1
    return messages[0]["content"], events


def behavior(records: list[dict]) -> dict:
    turns = [r["first_other_method_turn"] for r in records if r["first_other_method_turn"]]
    return dict(
        reminded=sum(bool(r["reminders"]) for r in records),
        reminders=sum(len(r["reminders"]) for r in records),
        read_only=len(records) - len(turns),
        median_turn=median(turns) if turns else None,
        median_reads=median(r["reads"] for r in records),
        episodes=records,
    )


def report(batches: list[str], root: Path = ROOT, *, traces: bool = True) -> dict:
    if len(set(batches)) != 2 or len(batches) != 2:
        raise ValueError("Use two distinct development batches")
    rows = [dict(r, replicate=i) for i, batch in enumerate(batches) for r in read(root, batch)]
    (revision,) = {r["revision"] for r in rows}
    paired = compare(
        rows,
        {"automation": {"holdout": DEV["automation"]}},
        {"automation": {"challenger": "progress"}},
        baseline="reconcile",
        repeats=len(batches),
    )["automation"]
    summary = dict(
        revision=revision,
        batches=batches,
        stats={"reconcile": paired["reconcile"], "progress": paired["candidate"]},
        strict=paired["strict"],
        partial=paired["paired"],
    )
    if not traces:
        return summary
    details = {}
    systems = set()
    for arm in ("reconcile", "progress"):
        group = [r for r in rows if r["policy"] == arm]
        with ThreadPoolExecutor(12) as pool:
            prompts, records = zip(*pool.map(progress, group), strict=True)
        systems.update(prompts)
        details[arm] = behavior(list(records))
    if len(systems) != 1:
        raise ValueError("Initial instructions differ across pilot episodes")
    return dict(summary, behavior=details, traces=audit(rows), cutoffs=cutoffs(batches))


def study(prefix: str) -> None:
    from huggingface_hub import bucket_info
    from launch import BUCKET, launch, upload
    from loop import wait
    from tool_report import analyze

    if not prefix.isalnum() or not bucket_info(BUCKET).private:
        raise ValueError("Use a fresh alphanumeric prefix and private bucket")
    revision = upload()
    batches = [prefix + "dev1", prefix + "dev2"]

    def submit(batch: str) -> None:
        launch(batch, "automation", "reconcile,progress", ",".join(map(str, DEV["automation"])), revision=revision)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(submit, batches))
    wait(batches)
    analyze(prefix + "pilot", dict(batches=batches), worker="workflow_round_pilot")


if __name__ == "__main__":
    if sys.argv[1:] and sys.argv[1].startswith("{"):
        config = json.loads(sys.argv[1])
        (ROOT / config["output"]).write_text(json.dumps(report(config["batches"]), indent=2) + "\n")
    else:
        import typer

        typer.run(study)
