"""Run development repeats and then test one frozen office challenger."""

import hashlib
import io
import json
import zipfile
from pathlib import Path

import huggingface_hub as hf
import judge_audit
import typer
from launch import BUCKET, launch, upload
from loop import wait
from regrade import submit
from tool_report import analyze
from tools_study import DEV

app = typer.Typer()
ARMS = ["publisher", "auditor", "surveyor"]


def check(prefix: str, *, runtime: bool = True) -> None:
    if not prefix.isalnum() or not hf.bucket_info(BUCKET).private:
        raise ValueError("Use an alphanumeric prefix and a private bucket")
    if runtime and not any(e.path == "office-v2.tgz" for e in hf.list_bucket_tree(BUCKET, prefix="office-v2.tgz")):
        raise ValueError("Build the office-v2 runtime")


def archive(manifest: Path, revision: str) -> str:
    if not manifest.exists():
        return revision or upload()
    (previous,) = {json.loads(line)["revision"] for line in manifest.read_text().splitlines()}
    if revision and revision != previous:
        raise ValueError("The previous batch used a different archive")
    return previous


@app.command()
def prepare(prefix: str) -> None:
    check(prefix)
    analyze(prefix + "fixtures", {}, worker="office_round_fixtures")


@app.command()
def run(prefix: str, phase: str, revision: str = "") -> None:
    """Run a new phase or resume with its original archive."""
    check(prefix)
    fixtures = json.loads(Path(f"results/{prefix}fixtures.json").read_bytes())
    if phase == "development":
        revision = archive(Path(f"results/{prefix}dev1.jsonl"), revision)
        arms = ARMS
        groups = {f"{prefix}dev{n}": fixtures["development"] for n in (1, 2)}
        split = "easy"
    elif phase in ("retest", "auxiliary"):
        selection = json.loads(Path(f"results/{prefix}development.json").read_bytes())
        revision = selection["revision"]
        arms = [ARMS[0], selection["challenger"]]
        ids = fixtures[phase]
        groups = {f"{prefix}{phase}{i // 18 + 1}": ids[i : i + 18] for i in range(0, len(ids), 18)}
        split = "main" if phase == "auxiliary" else "easy"
    else:
        raise ValueError("Choose development, retest or auxiliary")
    print(revision, flush=True)
    for batch, indices in groups.items():
        path = Path(f"results/{batch}.json")
        if not path.with_suffix(".jsonl").exists():
            launch(batch, "office", ",".join(arms), ",".join(map(str, indices)), revision=revision, office_split=split)
        if not path.exists():
            wait([batch])
    config = dict(phase=phase, revision=revision, arms=arms, groups=groups, split=split, fixtures=fixtures)
    analyze(prefix + phase, config, worker="office_round_report")


@app.command()
def pilot(prefix: str, revision: str = "") -> None:
    """Compare small drafts to surveyor on the 12 development tasks only."""
    check(prefix)
    batch = prefix + "dev"
    path = Path(f"results/{batch}.jsonl")
    revision = archive(path, revision)
    if not path.exists():
        launch(batch, "office", "surveyor,scribe", ",".join(map(str, sorted(DEV["office"]))), revision=revision)
    if not path.with_suffix(".json").exists():
        wait([batch])
    analyze(prefix + "pilot", dict(batch=batch, trial_revision=revision), worker="office_round_pilot")


@app.command()
def regrade(prefix: str, batch: str, policy: str, index: int) -> None:
    """Recover a missing judgment on the original uploaded files, preserving the trial ID."""
    check(prefix)
    if not batch.isalnum() or not batch.startswith(prefix):
        raise ValueError("Unexpected batch name")
    submit(batch, policy, index, manifest=Path(f"results/{prefix}regrades.jsonl"))


@app.command()
def diagnose(prefix: str) -> None:
    """Count invalid requests and long trajectories on the completed retest."""
    check(prefix, runtime=False)
    run = json.loads(Path(f"results/{prefix}retest_run.json").read_bytes())
    analyze(prefix + "failures", dict(groups=run["groups"], arms=run["arms"]), worker="office_round_traces")


@app.command()
def audit(prefix: str) -> None:
    """Reverse rubric order on exactly the submitted files for both evaluation splits."""
    check(prefix)
    revision = archive(Path(f"results/{prefix}retest1audit.jsonl"), "")
    for phase in ("retest", "auxiliary"):
        config = json.loads(Path(f"results/{prefix}{phase}_run.json").read_bytes())
        for batch in config["groups"]:
            path = Path(f"results/{batch}audit.json")
            if not path.with_suffix(".jsonl").exists():
                judge_audit.launch(batch, revision)
            if not path.exists():
                judge_audit.collect(batch)


@app.command()
def verify(prefix: str, output: str = "") -> None:
    """Rebuild paired measurements and audit counts from the sanitized exports on HF Jobs."""
    check(prefix, runtime=False)
    files = [Path(f"results/{prefix}fixtures.json")]
    for suffix in ("regrades.jsonl", "failures.json"):
        if (extra := Path(f"results/{prefix}{suffix}")).exists():
            files.append(extra)
    for phase in ("development", "retest", "auxiliary"):
        config = Path(f"results/{prefix}{phase}_run.json")
        files.extend([config, Path(f"results/{prefix}{phase}.json")])
        for batch in json.loads(config.read_bytes())["groups"]:
            if not batch.isalnum() or not batch.startswith(prefix):
                raise ValueError("Unexpected batch name")
            for run in [batch] if phase == "development" else [batch, batch + "audit"]:
                files.extend([Path(f"results/{run}.json"), Path(f"results/{run}.jsonl")])
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for path in sorted(files):
            archive.writestr(zipfile.ZipInfo(path.name), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    digest = hashlib.sha256(data.getvalue()).hexdigest()
    hf.batch_bucket_files(BUCKET, add=[(data.getvalue(), f"validation/{digest}.zip")])
    analyze(output or prefix + "verified", dict(prefix=prefix, digest=digest), worker="office_round_verify")


if __name__ == "__main__":
    app()
