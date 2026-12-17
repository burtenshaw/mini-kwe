"""Summarize WebArena-Verified trajectories by arm without exporting page text or reasoning."""

import gzip
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import huggingface_hub as hf
import typer
from arena_jobs import emit, read
from launch import BUCKET

app = typer.Typer()
MOVED = ("executed", "finished", "no visible change")


def reply(trace: dict) -> list[str]:
    """Task type and status of the final response, including a shell submission given as text."""
    done = [s["action"] for s in trace["steps"] if s["outcome"] == "finished"]
    text = json.dumps(done[0]) if done else str(trace.get("answer"))
    found = [re.search(rf'"{key}"\s*:\s*"(\w+)"', text) for key in ("task_type", "status")]
    return [m[1].upper() if m else "" for m in found]


def features(trace: dict, row: dict) -> dict:
    steps = trace["steps"]
    task_type, reported = reply(trace)
    seen = Counter((s["before"]["body"], json.dumps(s["action"], sort_keys=True)) for s in steps)
    return dict(
        id=row["id"],
        site=row["site"],
        policy=row["policy"],
        passed=row["verdict"]["passed"],
        ended=row["status"],
        task_type=task_type,
        reported=reported,
        failed=[a for c in row["verdict"]["checks"] for a, state in c["assertions"] if state != "success"],
        ops=Counter(str(s["action"].get("op")) for s in steps),
        rejected=sum(not s["outcome"].startswith(MOVED) for s in steps),
        unchanged=sum(s["outcome"] == "no visible change" for s in steps),
        repeated=sum(n - 1 for n in seen.values() if n > 1),
        pages=len({p["url"] for p in trace["pages"]}),
    )


def mode(f: dict) -> str:
    """One primary failure label per unsuccessful trial."""
    if f["passed"]:
        return "passed"
    if f["ended"] != "done":
        return "no final response"
    if f["reported"] != "SUCCESS":
        return "reported failure"
    if any("navigation" in a or "network" in a for a in f["failed"]):
        return "missing or wrong site request"
    return "wrong final response"


@app.command()
def summarize(name: str, batches: str) -> None:
    """Download each trajectory once, keep only counts and labels, and group them by arm."""
    rows = [r for b in batches.split(",") for r in read(b)]
    with TemporaryDirectory() as work:
        paths = [
            (f"arena/trials/{r['batch']}/{r['policy']}/{r['id']}/trace.json.gz", Path(work) / f"{i}.gz")
            for i, r in enumerate(rows)
        ]
        hf.download_bucket_files(BUCKET, paths, raise_on_missing_files=True)
        trials = [features(json.loads(gzip.decompress(p.read_bytes())), r) for (_, p), r in zip(paths, rows)]
    by = defaultdict(list)
    for f in trials:
        f["mode"] = mode(f)
        by[f["policy"]].append(f)
    report = dict(batches=batches.split(","), policies={})
    for policy, group in sorted(by.items()):
        report["policies"][policy] = dict(
            trials=len(group),
            modes=Counter(f["mode"] for f in group),
            reported=Counter(f"{f['task_type']} {f['reported']}".strip() for f in group if f["ended"] == "done"),
            ops=sum((f["ops"] for f in group), Counter()),
            rejected=sum(f["rejected"] for f in group),
            unchanged=sum(f["unchanged"] for f in group),
            repeated=sum(f["repeated"] for f in group),
            sites={s: Counter(f["mode"] for f in group if f["site"] == s) for s in sorted({f["site"] for f in group})},
        )
    report["trials"] = sorted(trials, key=lambda f: (f["policy"], f["id"]))
    emit(name, report)
    for policy, row in report["policies"].items():
        print(policy, dict(row["modes"]), "rejected", row["rejected"], "repeated", row["repeated"])


if __name__ == "__main__":
    app()
