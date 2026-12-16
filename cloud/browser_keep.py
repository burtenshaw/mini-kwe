"""Repeat a frozen browser comparison with the same model-card profile on both sides."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import huggingface_hub as hf
import typer
from browser_cases import frozen_cases
from browser_jobs import private, runtime
from browser_metrics import digest
from browser_profile import CONTROLLERS, overlay
from browser_study import ROOT, analyze, require_name, submit_batch
from launch import BUCKET

app = typer.Typer()


def load(name: str) -> dict:
    require_name(name)
    return json.loads((ROOT / f"{name}.json").read_bytes())


@app.command()
def prepare(study: str) -> None:
    """Pin an inference-only overlay on an exact archived worker and publish the retest protocol."""
    private()
    arms = ["upstreamkeep", *(p + "keep" for p in CONTROLLERS[study])]
    source = load(study + "protocol")
    prefix = "bk" + study[1:]
    path = ROOT / f"{prefix}protocol.json"
    if path.exists():
        raise FileExistsError(path)
    original = source["revision"]
    with TemporaryDirectory() as folder:
        archive = Path(folder) / "original.zip"
        hf.download_bucket_files(BUCKET, [(f"src/{original}.zip", archive)], raise_on_missing_files=True)
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == original
        content, changes = overlay(archive.read_bytes())
    revision = hashlib.sha256(content).hexdigest()
    hf.batch_bucket_files(BUCKET, add=[(content, f"src/{revision}.zip")])
    protocol = {
        k: source[k]
        for k in (
            "catalog",
            "split",
            "tasks",
            "runtime",
            "model",
            "reasoning_effort",
            "endpoints",
            "uncertainty",
            "retry",
            "trials_per_task_per_policy",
            "application",
        )
    }
    protocol.update(
        source=study,
        original=original,
        revision=revision,
        changed_files=changes,
        catalog_digest=digest(load(source["catalog"])),
        policies=arms,
        batches=[prefix + "test1", prefix + "test2"],
        temperature=1.0,
        top_p=0.95,
        top_k=20,
        keep=True,
        upstream_commit="49212cb9c6db13bd2761f12961989b2f744890e3",
        limits=dict(source["limits"], tokens=16384),
        primary=f"Compare {arms[1]} against {arms[0]} on the same fixtures, repeating the original weighting. These are retests, not fresh holdouts.",
        secondary="Other controller comparisons and within-agent differences from the earlier 4K run are exploratory.",
    )
    path.write_text(json.dumps(protocol, indent=2) + "\n")
    print(prefix, revision, arms)


@app.command()
def run(prefix: str, repeat: int, parallel: int = 24) -> None:
    """Use repeat zero only for one matched development smoke test."""
    protocol = load(prefix + "protocol")
    catalog = load(protocol["catalog"])
    assert repeat in (0, 1, 2) and protocol["runtime"] == runtime() == catalog["runtime"]
    assert digest(catalog) == protocol["catalog_digest"]
    split = protocol["split"] if repeat else protocol["split"].replace("_test", "_dev")
    cohort = frozen_cases(split, catalog)
    batch = protocol["batches"][repeat - 1] if repeat else prefix + "pilot"
    assert cohort
    submit_batch(batch, protocol["policies"], split, cohort if repeat else cohort[:2], parallel, protocol["revision"])


@app.command()
def compare(prefix: str) -> None:
    protocol = load(prefix + "protocol")
    analyze(
        prefix + "comparison",
        [
            "keep",
            ",".join(protocol["batches"]),
            protocol["catalog"],
            protocol["split"],
            protocol["revision"],
            protocol["source"],
            *protocol["policies"],
        ],
    )


if __name__ == "__main__":
    app()
