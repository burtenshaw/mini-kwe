"""Run the shell baseline and frozen knowledge policies on the same HF Jobs fixtures."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import huggingface_hub as hf
import typer
from launch import BUCKET, launch, upload
from loop import PLAN, wait

app = typer.Typer()
SPLITS = PLAN | {"replay": {"holdout": list(range(50))}}
SELECTION = json.loads(Path("results/selection.json").read_bytes())


@app.command()
def run(prefix: str, revision: str = "") -> None:
    """Use one immutable archive and interleave paired submissions within each suite."""
    if not prefix.isalnum() or (revision and not re.fullmatch("[a-f0-9]{64}", revision)):
        raise ValueError("Use an alphanumeric batch prefix and a SHA-256 archive revision")
    if not hf.bucket_info(BUCKET).private:
        raise ValueError("Use a private bucket for benchmarks")
    revision = revision or upload()

    def submit(suite: str) -> None:
        fixture = "automation" if suite == "dev" else suite
        ids = PLAN["automation"]["dev"] if suite == "dev" else SPLITS[suite]["holdout"]
        policy = SELECTION["web" if fixture == "replay" else fixture]["challenger"]
        batch = prefix + suite
        launch(batch, fixture, f"upstream,{policy}", ",".join(map(str, ids)), revision=revision)
        wait([batch])

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(submit, [*SPLITS, "dev"]))


@app.command()
def report(prefix: str, *, repeat: str = "", diagnostic: bool = False, audits: bool = False) -> None:
    """Run paired analysis and verify both agents saw the same task text, model and limits."""
    if not prefix.isalnum() or (diagnostic and audits):
        raise ValueError("Check batch prefix and report type")
    batches = [prefix + s for s in SPLITS]
    dev = prefix + "dev"
    if diagnostic:
        batches = [p + s for p in ("swe", "matched") for s in SPLITS]
        dev = "publicdev"
    name = "preflight" if diagnostic else "upstream"
    manifest = [
        json.loads(line) for b in [*batches, dev] for line in Path(f"results/{b}.jsonl").read_text().splitlines()
    ]
    (trial_revision,) = {r["revision"] for r in manifest}
    config = dict(
        plan=SPLITS,
        selection=SELECTION,
        batches=batches,
        development=dev,
        trial_revision=trial_revision,
        output=f"{name}_summary.json",
    )
    if repeat:
        if repeat == prefix or not repeat.isalnum() or diagnostic:
            raise ValueError("Use a distinct alphanumeric prefix for the replication")
        config["replications"] = [dict(batches=[repeat + s for s in SPLITS], development=repeat + "dev")]
    if audits:
        config["audits"] = [p + "office" for p in (prefix, repeat) if p]
    revision = upload()
    command = """cd /tmp
echo "$KWE_REV  /out/src/$KWE_REV.zip" | sha256sum -c -
python -m zipfile -e "/out/src/$KWE_REV.zip" .
python cloud/head_to_head.py "$1"
"""
    job = hf.run_job(
        image="python:3.13-slim",
        command=["bash", "-ec", command, "_", json.dumps(config)],
        env={"KWE_REV": revision},
        name=f"kwe-{name}-comparison",
        flavor="cpu-basic",
        timeout="15m",
        volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
    )
    print(job.id, flush=True)
    if hf.wait_for_job(job.id, poll_interval=5).status.stage != "COMPLETED":
        raise RuntimeError(f"Check hf jobs logs {job.id}")
    output = Path("results") / config["output"]
    hf.download_bucket_files(BUCKET, [(output.name, output)], raise_on_missing_files=True)
    Path(f"results/{name}_run.json").write_text(
        json.dumps(dict(config, job=job.id, revision=revision), indent=2) + "\n"
    )
    if not diagnostic:
        template = Path("cloud/chart.html").read_text()
        Path("results/upstream.html").write_text(template.replace("__DATA__", output.read_text()))


if __name__ == "__main__":
    app()
