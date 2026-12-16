"""Orchestrate one generation. All training decisions and scoring execute on HF Jobs."""

import json
import subprocess
import sys
from pathlib import Path

import huggingface_hub as hf
import typer
from launch import BUCKET, launch, upload

app = typer.Typer()
PLAN = json.loads(Path("cloud/plan.json").read_text())


def wait(batches: list[str]) -> None:
    jobs = {
        json.loads(line)["job"] for batch in batches for line in Path(f"results/{batch}.jsonl").read_text().splitlines()
    }
    results = hf.wait_for_job(sorted(jobs), poll_interval=10)
    failed = [j.id for j in results if j.status.stage != "COMPLETED"]
    if failed:
        raise RuntimeError(f"Failed trials: {failed}")
    subprocess.run([sys.executable, "cloud/collect.py", *batches], check=True)


@app.command()
def develop(prefix: str, candidates: str = "verify,focus,checkpoint,deliver") -> None:
    """Run all policies on development rows only and freeze the best alternative per suite."""
    batches = []
    for suite, split in PLAN.items():
        batches.append(f"{prefix}{suite}")
        launch(batches[-1], suite, "basic," + candidates, ",".join(map(str, split["dev"])))
    wait(batches)
    choose(prefix, candidates, ",".join(batches))


@app.command()
def choose(prefix: str, candidates: str, batches: str) -> None:
    """Select from completed HF batches without spending any further inference tokens."""
    if not prefix.isalnum() or any(not b.isalnum() for b in batches.split(",")):
        raise ValueError("Invalid run name")
    revision = upload()
    command = """set -eu
    cd /tmp
    echo "$KWE_REV  /out/src/$KWE_REV.zip" | sha256sum -c -
    python -m zipfile -e "/out/src/$KWE_REV.zip" .
    python cloud/optimize.py "$@"
    """
    job = hf.run_job(
        image="python:3.13-slim",
        command=["bash", "-ec", command, "_", prefix, candidates, *batches.split(",")],
        env={"KWE_REV": revision},
        name="kwe-select-" + prefix,
        flavor="cpu-basic",
        timeout="10m",
        volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
    )
    print(job.id, flush=True)
    if hf.wait_for_job(job.id, poll_interval=5).status.stage != "COMPLETED":
        raise RuntimeError("Selection failed, inspect the HF job logs")
    path = Path(f"results/{prefix}.json")
    hf.download_bucket_files(BUCKET, [(path.name, path)], raise_on_missing_files=True)
    print(path.read_text())


@app.command()
def confirm(prefix: str, selection: Path, suite: str) -> None:
    """Evaluate the baseline and frozen challenger on new tasks, excluding development rows."""
    choice = json.loads(selection.read_text())[suite]["challenger"]
    indices = PLAN[suite]["holdout"]
    if set(indices).intersection(PLAN[suite]["dev"]):
        raise ValueError("Overlapping folds")
    launch(prefix, suite, "basic," + choice, ",".join(map(str, indices)))
    wait([prefix])


if __name__ == "__main__":
    app()
