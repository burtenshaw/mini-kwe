"""Reconcile trial job IDs with HF running times. Do not fetch prompts, model output or logs."""

import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import huggingface_hub as hf
import typer
from browser_study import manifest, require_name

ROOT = Path("results")
PRICE = "https://huggingface.co/docs/hub/en/jobs-pricing"


def batch_usage(name: str) -> dict:
    rows = manifest(name)
    expected = {job for r in rows for job in (r["job"], *r.get("failed_jobs", []))}
    assert len(rows) == len(json.loads((ROOT / f"{name}.json").read_bytes()))
    jobs = {j.id: j for j in hf.list_jobs(labels={"kwe_browser_batch": name}) if j.id in expected}

    def fetch(job_id: str) -> hf.JobInfo:
        return hf.inspect_job(job_id=job_id)

    with ThreadPoolExecutor(4) as pool:
        for j in pool.map(fetch, sorted(expected - jobs.keys())):
            jobs[j.id] = j
    assert set(jobs) == expected
    for row in rows:
        job = jobs[row["job"]]
        assert job.status.stage == "COMPLETED" and job.environment["KWE_REV"] == row["revision"]
        assert job.command[-4:-1] == [name, row["split"], row["policy"]]
        assert json.loads(job.command[-1]) == row["case"]
    assert all(j.flavor == "cpu-basic" for j in jobs.values())
    times = {key: jobs[key].durations.running_secs for key in sorted(expected)}
    return dict(
        jobs=len(times),
        replacements=len(times) - len(rows),
        running_seconds=sum(times.values()),
        rounded_running_minutes=sum(math.ceil(t / 60) for t in times.values()),
        timing_sha256=hashlib.sha256(json.dumps(times).encode()).hexdigest(),
    )


def main(name: str, prefixes: list[str]) -> None:
    """Summarize running time of completed model trials by round, excluding analysis and setup."""
    require_name(name)
    for prefix in prefixes:
        require_name(prefix)
    batches = {}
    for prefix in prefixes:
        for path in sorted(ROOT.glob(f"{prefix}*_plan.json")):
            batch = path.stem.removesuffix("_plan")
            batches[batch] = batch_usage(batch)
            print(batch, batches[batch]["jobs"], flush=True)
    total = {
        field: sum(r[field] for r in batches.values())
        for field in ("jobs", "replacements", "running_seconds", "rounded_running_minutes")
    }
    data = dict(flavor="cpu-basic", source=PRICE, hourly_usd=0.01, total=total, batches=batches)
    (ROOT / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    typer.run(main)
