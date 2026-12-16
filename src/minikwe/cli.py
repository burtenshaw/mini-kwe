"""Submit an office task to HF Jobs. Only the explicitly selected folder leaves this machine."""

import io
import json
import os
import uuid
import zipfile
from pathlib import Path

import huggingface_hub as hf
import typer

from minikwe.office_round import OFFICE_PROMPTS

app = typer.Typer(add_completion=False)
WORKER = """
set -eu
cd /tmp
python -m zipfile -e "/out/work/$RUN/input.zip" .
if [ -f /out/office-v2.tgz ]; then
    tar xzf /out/office-v2.tgz
else
    tar xzf /out/office.tgz
fi
export PYTHONPATH=/tmp/lib:/tmp/src MSWEA_SILENT_STARTUP=1
python -m minikwe.cli
"""


def work() -> None:
    from minikwe.agent import KEEP, Router, solve
    from minikwe.office import workspace_for

    root = Path("/out/work") / os.environ["RUN"]
    source = Path("inputs")
    source.mkdir(exist_ok=True)
    policy = os.environ["POLICY"]
    workspace = workspace_for(KEEP.get(policy, policy), source, Path("outputs"))
    trace = Path("trace.json")
    answer = solve(
        Path("task.txt").read_text(),
        workspace.tools,
        workspace.execute,
        router=Router(),
        trace=trace,
        policy=policy,
        steps=32,
    )
    Path("answer.txt").write_text(answer)
    with zipfile.ZipFile("result.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in [trace, Path("answer.txt"), *workspace.outputs.iterdir()]:
            archive.write(path)
    (root / "result.zip").write_bytes(Path("result.zip").read_bytes())


@app.command()
def run(
    task: str,
    inputs: Path,
    destination: Path,
    bucket: str = typer.Option(..., envvar="BUCKET"),
    policy: str = "publisherkeep",
) -> None:
    """Send a task and a flat folder of reference files to a prepared private HF bucket."""
    if policy not in (
        "basic",
        "verify",
        "focus",
        "checkpoint",
        "deliver",
        "bounded",
        "recover",
        "analyst",
        "editor",
        "publisher",
        "proof",
        *OFFICE_PROMPTS,
        *(p + "keep" for p in ("publisher", "proof", *OFFICE_PROMPTS)),
    ):
        raise typer.BadParameter("Unknown policy")
    if destination.exists() or inputs.is_symlink() or not inputs.is_dir():
        raise typer.BadParameter("Supply an input directory and a new output directory")
    if not hf.bucket_info(bucket).private:
        raise typer.BadParameter("Use a private bucket")
    files = sorted(inputs.iterdir())
    if any(
        f.is_symlink()
        or not f.is_file()
        or f.suffix.lower() not in (".csv", ".txt", ".md", ".xlsx", ".pdf", ".docx", ".json", ".xml", ".html", ".htm")
        or f.name.startswith(".")
        for f in files
    ):
        raise typer.BadParameter("Use only supported, non-hidden regular reference files, without subdirectories")
    run_id = uuid.uuid4().hex
    data = io.BytesIO()
    src = Path(__file__).resolve().parents[1]
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("task.txt", task)
        for f in files:
            archive.write(f, "inputs/" + f.name)
        for package in ["minikwe", "minisweagent"]:
            for f in (src / package).rglob("*.py"):
                archive.write(f, "src/" + str(f.relative_to(src)))
    hf.batch_bucket_files(bucket, add=[(data.getvalue(), f"work/{run_id}/input.zip")])
    job = hf.run_job(
        image="python:3.13-slim",
        command=["bash", "-ec", WORKER],
        env={"RUN": run_id, "POLICY": policy},
        secrets={"HF_TOKEN": hf.get_token()},
        name="mini-kwe-" + run_id[:10],
        timeout="25m",
        flavor="cpu-basic",
        volumes=[hf.Volume(type="bucket", source=bucket, mount_path="/out", read_only=False)],
    )
    typer.echo(f"HF job {job.id} • work/{run_id}")
    if hf.wait_for_job(job.id, poll_interval=5).status.stage != "COMPLETED":
        raise RuntimeError(f"Check hf jobs logs {job.id}")
    destination.mkdir(parents=True)
    output = destination / "result.zip"
    hf.download_bucket_files(bucket, [(f"work/{run_id}/result.zip", output)], raise_on_missing_files=True)
    with zipfile.ZipFile(output) as archive:
        archive.extractall(destination)
    status = json.loads((destination / "trace.json").read_bytes())["info"]["exit_status"]
    typer.echo(status)
    typer.echo((destination / "answer.txt").read_text())
    if status != "Submitted":
        raise typer.Exit(1)


if __name__ == "__main__":
    work()
