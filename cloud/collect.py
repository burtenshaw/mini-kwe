"""Run trace analysis remotely and verify the identity of every returned trial."""

import json
import os
import sys
from pathlib import Path

import huggingface_hub as hf

bucket = os.environ["BUCKET"]
batches = sys.argv[1:]
job = hf.run_job(
    image="python:3.13-slim",
    command=["python", "-c", Path("cloud/inspect_runs.py").read_text(), *batches],
    name="kwe-analyze-" + batches[0],
    flavor="cpu-basic",
    timeout="10m",
    volumes=[hf.Volume(type="bucket", source=bucket, mount_path="/out", read_only=False)],
)
print(job.id, flush=True)
if hf.wait_for_job(job.id, poll_interval=5).status.stage != "COMPLETED":
    raise RuntimeError(f"Collection failed, inspect hf jobs logs {job.id}")
for batch in batches:
    path = Path("results") / f"{batch}.json"
    hf.download_bucket_files(bucket, [(path.name, path)], raise_on_missing_files=True)
    records = [json.loads(line) for line in path.with_suffix(".jsonl").read_text().splitlines()]

    def key(r: dict) -> tuple:
        return r["suite"], r["policy"], r["index"], r["revision"]

    data = json.loads(path.read_text())
    if sorted(map(key, records)) != sorted(map(key, data)):
        path.unlink()
        raise ValueError(f"Incomplete {batch}: {len(data)}/{len(records)}")
    path.write_text(json.dumps(data, indent=2) + "\n")
    for row in data:
        print(batch, row["policy"], row["index"], round(row["score"], 3), row["steps"], row["errors"], row["repeats"])
