"""Freeze development winners, evaluate the three arms, then report paired differences on HF Jobs."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import huggingface_hub as hf
import typer
from launch import BUCKET, upload
from tools_study import CONTROLS, run

app = typer.Typer()
FINALISTS = {
    "automation": ["verify", "ledger", "steward"],
    "office": ["checkpoint", "publisher", "proof"],
    "web": ["checkpoint", "navigator", "guide", "scout"],
    "replay": ["checkpoint", "navigator", "guide", "scout"],
}


def analyze(name: str, config: dict, *, worker: str = "tool_metrics") -> None:
    if not name.isalnum() or not hf.bucket_info(BUCKET).private:
        raise ValueError("Choose an alphanumeric study and private volume")
    target = Path(f"results/{name}.json")
    if target.exists():
        raise ValueError("Choose a new report name")
    revision = upload()
    config = dict(config, output=target.name)
    command = """cd /tmp
echo "$KWE_REV  /out/src/$KWE_REV.zip" | sha256sum -c -
python -m zipfile -e "/out/src/$KWE_REV.zip" .
if [[ "$2" == *_study.py ]]; then
    python "$2" --worker "$1"
else
    python "$2" "$1"
fi
"""
    job = hf.run_job(
        image="python:3.13-slim",
        command=[
            "bash",
            "-ec",
            command,
            "_",
            json.dumps(config),
            f"cloud/{worker}.py",
        ],
        env={"KWE_REV": revision},
        name="kwe-" + name,
        flavor="cpu-basic",
        timeout="15m",
        volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
    )
    print(job.id, flush=True)
    if hf.wait_for_job(job.id, poll_interval=5).status.stage != "COMPLETED":
        raise RuntimeError(f"Check hf jobs logs {job.id}")
    hf.download_bucket_files(BUCKET, [(target.name, target)], raise_on_missing_files=True)
    target.with_name(name + "_run.json").write_text(
        json.dumps(dict(config, job=job.id, revision=revision), indent=2) + "\n"
    )


@app.command()
def choose(name: str, prefix: str = "d2") -> None:
    """Select solely on the declared development sets. Break score ties by token cost."""
    if not prefix.isalnum():
        raise ValueError("Use an alphanumeric prefix")
    batches = {s: [prefix + s + p for p in policies] for s, policies in FINALISTS.items()}
    analyze(name, dict(development=batches))


@app.command()
def confirm(prefix: str, selection: Path, revision: str = "") -> None:
    """Lock a single code archive across all suites. Keep control and upstream trials independent."""
    selected = json.loads(selection.read_bytes())
    rev = revision or upload()

    def submit(suite: str) -> None:
        run(prefix, suite, ",".join([CONTROLS[suite], selected[suite]["challenger"], "upstream"]), True, rev)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(submit, CONTROLS))


@app.command()
def report(name: str, prefixes: str, selection: Path, office: str = "", automation: str = "") -> None:
    """Compare frozen cohorts. Explicit suite prefixes can identify a replacement runtime or repeat."""
    selected = json.loads(selection.read_bytes())
    overrides = {"office": office, "automation": automation}
    runs = {s: (overrides.get(s) or prefixes).split(",") for s in selected}
    if any(not all(p.isalnum() for p in group) or len(set(group)) != len(group) for group in runs.values()):
        raise ValueError("Use distinct alphanumeric run names")
    batches = [
        p + s + a
        for s, item in selected.items()
        for p in runs[s]
        for a in (CONTROLS[s], item["challenger"], "upstream")
    ]
    (rev,) = {
        json.loads(line)["revision"] for b in batches for line in Path(f"results/{b}.jsonl").read_text().splitlines()
    }
    analyze(
        name,
        dict(
            prefixes=runs,
            selection=selected,
            trial_revision=rev,
            development={k: v["batches"] for k, v in selected.items()},
        ),
    )

    chart(name)


@app.command()
def chart(name: str, followup: Path | None = None, replay: Path | None = None) -> None:
    """Render the primary comparison and optional independent follow-ups in one offline chart."""
    data = json.loads(Path(f"results/{name}.json").read_bytes())
    if followup:
        study = json.loads(followup.read_bytes())["prior"]

        def totals(runs: list[dict]) -> dict:
            return {key: sum(r[key] for r in runs) for key in ("tasks", "pass_count", "cost", "tokens")}

        for key, arm in (("previous", "verify"), ("upstream", "upstreamlow")):
            contrast = study["contrasts"][arm + "_deliberate"]
            repeats = contrast["repeats"]
            attempts = study["arms"]["deliberate"]
            runs = attempts[:repeats] if key == "previous" else attempts[-repeats:]
            control = study["arms"][arm]
            data[key]["followup"] = dict(strict=contrast["strict"], control=totals(control), candidate=totals(runs))
    if replay:
        study = json.loads(replay.read_bytes())
        for key, arm in (("previous", "checkpoint"), ("upstream", "upstream")):
            data[key]["replication"] = dict(
                control=study["arms"][arm],
                candidate=study["arms"]["guide"],
                paired=study["contrasts"][arm + "_guide"]["accuracy"],
            )
    html = Path("cloud/chart.html").read_text().replace("__DATA__", json.dumps(data, separators=(",", ":")))
    Path(f"results/{name}.html").write_text(html)


@app.command()
def audit(name: str, report_run: Path) -> None:
    """Verify every model request, task and episode budget from raw traces."""
    analyze(name, json.loads(report_run.read_bytes()), worker="tool_traces")


if __name__ == "__main__":
    app()
