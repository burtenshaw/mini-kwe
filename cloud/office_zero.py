"""Run a document-only Easy development pilot on HF Jobs."""

import json
from pathlib import Path

import huggingface_hub as hf
import typer
from launch import launch
from office_keep_report import digest
from office_round import archive, check
from office_zero_report import ARMS
from tool_report import analyze

app = typer.Typer()


@app.command()
def prepare(prefix: str) -> None:
    check(prefix)
    analyze(prefix + "fixtures", dict(focus=48, seed=20261216), worker="office_zero_report")


@app.command()
def run(prefix: str, revision: str = "") -> None:
    check(prefix)
    ids = json.loads(Path(f"results/{prefix}fixtures.json").read_bytes())["selected"]
    if not 8 <= len(ids) <= 12 or len(ids) != len(set(ids)):
        raise ValueError("Unexpected development set")
    rev = archive(Path(f"results/{prefix}1.jsonl"), revision)
    jobs = []
    for n in (1, 2):
        batch = prefix + str(n)
        path = Path(f"results/{batch}.jsonl")
        if not path.exists():
            launch(batch, "office", ",".join(ARMS), ",".join(map(str, ids)), revision=rev)
        archive(path, rev)
        staged = [json.loads(x)["job"] for x in path.read_text().splitlines()]
        if len(staged) != len(ARMS) * len(ids):
            raise ValueError("Incomplete manifest")
        jobs.extend(staged)
        if n == 1 and len(staged) * 2 > 40:
            # Keep the focus pair running while freeing enough slots for the second repeat.
            hf.wait_for_job(staged[2 : 2 + len(staged) * 2 - 40], poll_interval=10)
    for job in hf.wait_for_job(jobs, poll_interval=10):
        if job.status.stage != "COMPLETED":
            print(job.status.stage, job.id, flush=True)


@app.command()
def report(prefix: str) -> None:
    check(prefix)
    batches = [prefix + n for n in ("1", "2")]
    rev = archive(Path(f"results/{batches[0]}.jsonl"), "")
    archive(Path(f"results/{batches[1]}.jsonl"), rev)
    fixtures = json.loads(Path(f"results/{prefix}fixtures.json").read_bytes())
    jobs = set()
    for batch in batches:
        rows = [json.loads(x) for x in Path(f"results/{batch}.jsonl").read_text().splitlines()]
        expected = sorted((i, p) for i in fixtures["selected"] for p in ARMS)
        if sorted((r["index"], r["policy"]) for r in rows) != expected:
            raise ValueError(f"Incomplete manifest for {batch}")
        for r in rows:
            if (r["batch"], r["suite"], r["split"]) != (batch, "office", "easy") or r["job"] in jobs:
                raise ValueError("Repeated job or inconsistent manifest")
            jobs.add(r["job"])
    exports = {b: digest(json.loads(Path(f"results/{b}.json").read_bytes())) for b in batches}
    analyze(
        prefix + "pilot",
        dict(fixtures=fixtures, batches=batches, exports=exports, trial_revision=rev),
        worker="office_zero_report",
    )


if __name__ == "__main__":
    app()
