"""Summarize WebArena-Verified trajectories by arm without exporting page text or reasoning."""

import gzip
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote

import huggingface_hub as hf
import typer

from minikwe.web import prediction_from

app = typer.Typer()
ROOT = Path("results/arena")
BASES = {
    "__SHOPPING_ADMIN__": "http://localhost:7780/admin",
    "__SHOPPING__": "http://localhost:7770",
    "__REDDIT__": "http://localhost:9999",
}
MOVED = ("executed", "finished", "no visible change")


def reply(trace: dict) -> list[str]:
    """Task type and status of the accepted response, also when saved by the shell or encoded as a string."""
    done = [s["action"] for s in trace["steps"] if s["outcome"] == "finished"]
    final = done[0] if done else prediction_from(str(trace.get("answer")))
    value = final if "task_type" in final else final.get("value")
    value = prediction_from(value) if isinstance(value, str) else value
    return [str(value.get(k, "")).upper() if isinstance(value, dict) else "" for k in ("task_type", "status")]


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
    rows = [r for b in batches.split(",") for r in json.loads((ROOT / f"{b}.json").read_bytes())]
    with TemporaryDirectory() as work:
        paths = [
            (f"arena/trials/{r['batch']}/{r['policy']}/{r['id']}/trace.json.gz", Path(work) / f"{i}.gz")
            for i, r in enumerate(rows)
        ]
        hf.download_bucket_files(os.environ["BUCKET"], paths, raise_on_missing_files=True)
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
    with (ROOT / f"{name}.json").open("x") as stream:
        print(json.dumps(report, indent=2), file=stream)
    for policy, row in report["policies"].items():
        print(policy, dict(row["modes"]), "rejected", row["rejected"], "repeated", row["repeated"])


def path(url: str) -> str:
    for name, base in BASES.items():
        url = url.replace(name, base)
    return unquote(url).split("?")[0].rstrip("/")


def fold(url: str) -> str:
    """Ignore case, spaces, underscores and hyphens when comparing request paths."""
    return re.sub(r"[\s_-]", "", path(url).lower())


def near_misses(checks: list[dict], expected: list[dict], urls: list[str]) -> list[str]:
    """Literal expected URLs that were never requested but match a request once folded."""
    found = []
    for check, spec in zip(checks, expected, strict=True):
        wanted = spec.get("expected", {}).get("url", [])
        wanted = [wanted] if isinstance(wanted, str) else wanted
        if (
            check["evaluator"] != "NetworkEventEvaluator"
            or check["status"] == "success"
            or spec.get("should_not_exist")
        ):
            continue
        for url in wanted:
            if (
                not url.startswith("^")
                and fold(url) in {fold(u) for u in urls}
                and path(url) not in {path(u) for u in urls}
            ):
                found.append(url)
    return found


@app.command()
def audit(name: str, batches: str, dataset: Path) -> None:
    """Flag failed network checks where a recorded request differs from a literal reference URL only in spelling."""
    tasks = {t["task_id"]: t for t in json.loads(dataset.read_bytes())}
    rows = [r for b in batches.split(",") for r in json.loads((ROOT / f"{b}.json").read_bytes())]
    rows = [
        r
        for r in rows
        if any(c["evaluator"] == "NetworkEventEvaluator" and c["status"] != "success" for c in r["verdict"]["checks"])
    ]
    with TemporaryDirectory() as work:
        paths = [
            (f"arena/trials/{r['batch']}/{r['policy']}/{r['id']}/network.har.gz", Path(work) / f"{i}.gz")
            for i, r in enumerate(rows)
        ]
        hf.download_bucket_files(os.environ["BUCKET"], paths, raise_on_missing_files=True)
        logs = [json.loads(gzip.decompress(p.read_bytes()))["log"]["entries"] for _, p in paths]
    flagged = []
    for row, entries in zip(rows, logs, strict=True):
        if found := near_misses(
            row["verdict"]["checks"], tasks[row["id"]]["eval"], [e["request"]["url"] for e in entries]
        ):
            flagged.append(dict(id=row["id"], policy=row["policy"], batch=row["batch"], expected=found))
    report = dict(
        batches=batches.split(","), audited=len(rows), flagged=flagged, tasks=sorted({f["id"] for f in flagged})
    )
    with (ROOT / f"{name}.json").open("x") as stream:
        print(json.dumps(report, indent=2), file=stream)
    print(len(rows), "failed network checks audited.", "Tasks with spelling-only near misses:", report["tasks"])


if __name__ == "__main__":
    app()
