"""Diagnostic pilot and matched retest of a read-only discussion tool."""

import json
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from analysis import compare
from tool_metrics import read
from tools_study import CONFIRM, DEV
from workflow_round_traces import ROOT, audit, cutoffs

CONTROL, CANDIDATE = "deliberatekeep", "discusskeep"
PILOT = [5, 6, 7, 23, 28, 29]
REMAINING = sorted(set(DEV["automation"] + CONFIRM["automation"]) - set(PILOT))


def regression(result: dict) -> bool:
    passes, credit = result["strict"]["delta"], result["paired"]["delta"]
    return (passes <= -0.25 and credit < 0) or (passes <= 0 and credit <= -0.10)


def exposure(row: dict) -> dict:
    """A read in the same model turn as an update cannot have informed that update."""
    path = ROOT / row["batch"] / "automation" / row["policy"] / str(row["index"]) / "trace.json"
    messages = json.loads(path.read_bytes())["messages"]
    replies = iter(m["content"] for m in messages if m["role"] == "tool")
    first = row["steps"] + 1
    reads = []
    counts = Counter()
    for turn, msg in enumerate((m for m in messages if m["role"] == "assistant"), 1):
        for call in msg.get("tool_calls", []):
            fn, reply = call["function"], next(replies)
            if reply.startswith(("Invalid JSON.", "Truncated batch.", "Arguments must")):
                continue
            if fn["name"] == "read_discussion":
                args = json.loads(fn["arguments"])
                if match := re.match(r'^\{"reads":(\d+),', reply):
                    counts["nested_gets"] += int(match[1])
                    if not reply.endswith("}"):
                        counts["truncated"] += 1
                        continue
                    result = json.loads(reply)
                    gets = [result["history"], *result["replies"]]
                    assert len(gets) == result["reads"] <= 5
                    counts["errors"] += sum("error" in data for data in gets)
                    counts["unexpanded_roots"] += len(result["remaining_roots"])
                    reads.append((turn, args["kind"], args["id"], result["history"]))
                    reads.extend((turn, "replies", args["id"], data) for data in result["replies"])
                    counts["selected"] += 1
                elif reply.startswith("["):
                    counts["listed"] += 1
                else:
                    counts["rejected"] += 1
            if fn["name"] != "api_fetch":
                continue
            args = json.loads(fn["arguments"])
            if args.get("method") not in ("GET", "HEAD"):
                first = min(first, turn)
                continue
            if not reply.startswith("{") or not reply.endswith("}"):
                continue
            base, _, route = urlsplit(str(args.get("url", ""))).path.rpartition("/")
            if route in ("conversations.list", "users.conversations"):
                reads.append((turn, "list", None, json.loads(reply)))
            if route in ("conversations.history", "conversations.replies"):
                kind = "channel" if route == "conversations.history" else "replies"
                params = args.get("params")
                channel = params.get("channel") if isinstance(params, dict) else None
                reads.append((turn, kind, channel, json.loads(reply)))
            if base.endswith("/threads"):
                reads.append((turn, "thread", route, json.loads(reply)))
    listed, opened = set(), set()
    for turn, kind, key, data in reads:
        if turn >= first or "error" in data:
            continue
        if kind == "list":
            listed.update(c["id"] for c in data.get("channels", []) if c.get("id"))
        elif kind == "channel":
            opened.add(key)
            counts["history_messages"] += len(data.get("messages", []))
        elif kind == "replies":
            counts["chat_replies"] += sum(
                bool(m.get("thread_ts")) and m.get("ts") != m["thread_ts"] for m in data.get("messages", [])
            )
        elif kind == "thread":
            counts["mail_threads"] += bool(data.get("messages"))
            counts["multi_message_threads"] += len(data.get("messages", [])) > 1
    return dict(
        batch=row["batch"],
        index=row["index"],
        policy=row["policy"],
        first_other_method=first if first <= row["steps"] else None,
        listed_channels=len(listed),
        opened_channels=len(opened),
        unopened_channels=len(listed - opened),
        **counts,
    )


def trials(root: Path, batches: list[str], tasks: list[int]) -> list[dict]:
    if len(set(batches)) != len(batches) or 3 * len(batches) != len(tasks):
        raise ValueError("Provide two attempts per block of six tasks")
    rows = []
    for n, batch in enumerate(batches):
        block, repeat = divmod(n, 2)
        group = read(root, batch)
        expected = [(p, i) for p in (CONTROL, CANDIDATE) for i in tasks[6 * block : 6 * block + 6]]
        if sorted((r["policy"], r["index"]) for r in group) != sorted(expected):
            raise ValueError(f"Unmatched block {batch}")
        rows.extend(dict(r, replicate=repeat) for r in group)
    return rows


def paired_results(rows: list[dict], tasks: list[int]) -> dict:
    return compare(
        rows,
        {"automation": {"holdout": tasks}},
        {"automation": {"challenger": CANDIDATE}},
        baseline=CONTROL,
        repeats=2,
    )["automation"]


def report(root: Path, batches: list[str], previous: list[str], *, traces: bool = True) -> dict:
    tasks = REMAINING if previous else PILOT
    rows = trials(root, batches, tasks)
    result = dict(batches=batches, previous=previous, tasks=tasks, comparison=paired_results(rows, tasks))
    if previous:
        rows = trials(root, previous, PILOT) + rows
        result["overall"] = paired_results(rows, sorted(PILOT + REMAINING))
    (result["revision"],) = {r["revision"] for r in rows}
    if traces:
        with ThreadPoolExecutor(12) as pool:
            result["exposure"] = list(pool.map(exposure, rows))
        result.update(traces=audit(rows), cutoffs=cutoffs(previous + batches))
    return result


def rolling(entries: list[tuple[str, str, int]], revision: str) -> None:
    """Keep up to twelve single-trial workers busy across batches with the original runtime."""
    import huggingface_hub as hf
    from launch import BUCKET, COMMAND

    if not hf.bucket_info(BUCKET).private or len(entries) != len(set(entries)):
        raise ValueError("Use a private bucket and distinct trial IDs")
    manifests = {b: Path("results") / f"{b}.jsonl" for b, _, _ in entries}
    for batch, path in manifests.items():
        existing = hf.list_bucket_tree(BUCKET, prefix=batch + "/", recursive=True)
        if not batch.isalnum() or path.exists() or next(iter(existing), None) is not None:
            raise ValueError(f"Existing batch {batch}")
    for path in manifests.values():
        path.touch(exist_ok=False)
    lock = Lock()

    def run(entry: tuple[str, str, int]) -> None:
        batch, policy, index = entry
        job = hf.run_job(
            image="python:3.13-slim",
            command=["bash", "-ec", COMMAND, "_", "automation", "automation", policy, str(index), batch],
            env={"KWE_REV": revision},
            secrets={"HF_TOKEN": hf.get_token()},
            flavor="cpu-basic",
            timeout="30m",
            name=f"kwe-{batch}-automation-{policy}-{index}",
            volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
        )
        row = dict(batch=batch, suite="automation", policy=policy, index=index, job=job.id, revision=revision)
        with lock, manifests[batch].open("a") as f:
            print(json.dumps(row), file=f)
            print(batch, job.id, policy, index, flush=True)
        if hf.wait_for_job(job.id, poll_interval=10).status.stage != "COMPLETED":
            raise RuntimeError(f"Check failed job {job.id}")

    with ThreadPoolExecutor(12) as pool:
        list(pool.map(run, entries))


def study(prefix: str, complete: bool = False, revision: str = "") -> None:
    from huggingface_hub import bucket_info, wait_for_job
    from launch import BUCKET, launch, upload
    from loop import wait
    from tool_report import analyze

    if not prefix.isalnum() or not bucket_info(BUCKET).private:
        raise ValueError("Use an alphanumeric prefix and private bucket")
    previous = []
    if complete:
        pilot = json.loads(Path(f"results/{prefix}pilot.json").read_bytes())
        if pilot["tasks"] != PILOT or regression(pilot["comparison"]):
            raise ValueError("Stop after a clear pilot regression or mismatched tasks")
        revision = pilot["revision"]
        previous = pilot["batches"]
    revision = revision or upload()
    stage = "remaining" if complete else "pilot"
    tasks = REMAINING if complete else PILOT
    batches = []
    entries = []
    for offset in range(0, len(tasks), 6):
        indices = tasks[offset : offset + 6]
        for repeat, policies in enumerate(((CONTROL, CANDIDATE), (CANDIDATE, CONTROL)), 1):
            batch = prefix + stage + str(offset // 6) + str(repeat)
            batches.append(batch)
            if complete:
                entries.extend((batch, p, i) for i in indices for p in policies)
            else:
                launch(batch, "automation", ",".join(policies), ",".join(map(str, indices)), revision=revision)
                records = Path(f"results/{batch}.jsonl").read_text().splitlines()
                jobs = wait_for_job([json.loads(r)["job"] for r in records], poll_interval=10)
                if any(j.status.stage != "COMPLETED" for j in jobs):
                    raise RuntimeError(f"Check failed jobs in {batch}")
    if complete:
        rolling(entries, revision)
    wait(batches)
    analyze(prefix + stage, dict(batches=batches, previous=previous), worker="workflow_evidence")


if __name__ == "__main__":
    if sys.argv[1:] and sys.argv[1].startswith("{"):
        config = json.loads(sys.argv[1])
        target = ROOT / config.pop("output")
        target.write_text(json.dumps(report(ROOT, **config), indent=2) + "\n")
    else:
        import typer

        typer.run(study)
