"""Prespecify a small matched pilot before considering the other Easy tasks."""

import json
from pathlib import Path

import huggingface_hub as hf
import typer
from launch import BUCKET, upload
from office_keep import indices, schedule
from office_keep_report import digest
from office_round import check
from tool_report import analyze

app = typer.Typer()
ARMS = ("publisherkeep", "tablespluskeep")
PILOT = [48, 36, 28, 24]


def plan(prefix: str, revision: str) -> dict:
    check(prefix)
    path = Path(f"results/{prefix}plan.json")
    if not path.exists():
        if next(iter(hf.list_bucket_tree(BUCKET, prefix=path.name)), None) is not None:
            raise ValueError("Choose a fresh pilot prefix")
        data = dict(
            arms=ARMS,
            pilot=PILOT,
            remaining=[i for i in indices() if i not in PILOT],
            rule="Positive pilot mean score difference, at least two task wins and no extra empty submissions.",
            trial_revision=revision or upload(),
        )
        path.write_text(json.dumps(data, indent=2) + "\n")
        hf.batch_bucket_files(BUCKET, add=[(path.read_bytes(), path.name)])
    data = json.loads(path.read_bytes())
    if data["pilot"] != PILOT or sorted(PILOT + data["remaining"]) != indices() or tuple(data["arms"]) != ARMS:
        raise ValueError("Unexpected pilot plan")
    if revision and data["trial_revision"] != revision:
        raise ValueError("Use the original pilot archive")
    return data


@app.command()
def fixtures(prefix: str, revision: str = "") -> None:
    data = plan(prefix, revision)
    analyze(
        prefix + "fixtures",
        dict(pilot=data["pilot"], trial_revision=data["trial_revision"]),
        worker="office_plus_check",
    )


@app.command()
def run(prefix: str, revision: str = "", remaining: bool = False) -> None:
    data = plan(prefix, revision)
    if remaining and not json.loads(Path(f"results/{prefix}pilot.json").read_bytes())["expand"]:
        raise ValueError("The pilot did not meet its expansion rule")
    phase = "remaining" if remaining else "pilot"
    schedule([prefix + phase + n for n in ("1", "2")], ARMS, data[phase], data["trial_revision"], slots=12)


@app.command()
def files(prefix: str) -> None:
    check(prefix)
    config = json.loads(Path(f"results/{prefix}pilot_run.json").read_bytes())
    analyze(prefix + "files", dict(plan=config["plan"], exports=config["exports"]), worker="office_plus_files")


@app.command()
def report(prefix: str, remaining: bool = False) -> None:
    data = plan(prefix, "")
    phase = "remaining" if remaining else "pilot"
    batches = [prefix + phase + n for n in ("1", "2")]
    jobs, exports = set(), {}
    receipt = Path(f"results/{prefix}regrades.jsonl")
    regrades = [json.loads(x) for x in receipt.read_text().splitlines()] if receipt.exists() else []
    for batch in batches:
        path = Path(f"results/{batch}.jsonl")
        rows = [json.loads(x) for x in path.read_text().splitlines()]
        trials = json.loads(path.with_suffix(".json").read_bytes())
        expected = sorted((i, p) for i in data[phase] for p in ARMS)
        if sorted((r["index"], r["policy"]) for r in rows) != expected:
            raise ValueError("Incomplete manifest")
        for r in rows:
            if (
                (r["batch"], r["suite"], r["split"]) != (batch, "office", "easy")
                or r["job"] in jobs
                or r["revision"] != data["trial_revision"]
            ):
                raise ValueError("Unmatched job")
            jobs.add(r["job"])
            (trial,) = [t for t in trials if t["policy"] == r["policy"] and t["index"] == r["index"]]
            if revision := trial["details"].get("regrade_revision"):
                attempts = [a for a in regrades if all(a[k] == v for k, v in r.items())]
                if not attempts or attempts[-1]["regrade_revision"] != revision or revision != data["trial_revision"]:
                    raise ValueError("Unmatched grading recovery")
        exports[batch] = digest(trials)
    analyze(prefix + phase, dict(plan=data, prefix=prefix, phase=phase, exports=exports), worker="office_plus_report")


if __name__ == "__main__":
    app()
