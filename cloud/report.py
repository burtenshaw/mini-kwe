"""Reproduce the full, paired analysis on HF Jobs using private traces."""

import json
from pathlib import Path

import huggingface_hub as hf
from launch import BUCKET, upload

selection = json.loads(Path("results/selection.json").read_text())
plan = json.loads(Path("cloud/plan.json").read_text())
plan["replay"] = {"holdout": list(range(50))}
config = {
    "plan": plan,
    "diagnostic": "bounded",
    "selection": selection,
    "batches": ["testautomation", "testoffice", "testweb", "replaypilot", "replayA", "replayB"],
    "development": [
        "pilot",
        "autodev",
        "webdev",
        "deskdev",
        "focusdesk",
        "focusweb",
        "focusauto",
        "checkdesk",
        "checkweb",
        "checkauto",
        "gendesk",
        "genweb",
        "genauto",
    ],
}
script = """set -eu
cd /tmp
echo "$KWE_REV  /out/src/$KWE_REV.zip" | sha256sum -c -
python -m zipfile -e "/out/src/$KWE_REV.zip" .
echo "$1" > analysis-config.json
python cloud/analysis.py
"""
revision = upload()
job = hf.run_job(
    image="python:3.13-slim",
    command=["bash", "-ec", script, "_", json.dumps(config)],
    env={"KWE_REV": revision},
    name="kwe-paired-analysis",
    flavor="cpu-basic",
    timeout="15m",
    volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
)
print(job.id, flush=True)
if hf.wait_for_job(job.id, poll_interval=5).status.stage != "COMPLETED":
    raise RuntimeError(f"Check hf jobs logs {job.id}")
hf.download_bucket_files(BUCKET, [("summary.json", "results/summary.json")], raise_on_missing_files=True)
Path("results/analysis.json").write_text(json.dumps(dict(config, job=job.id, revision=revision), indent=2) + "\n")
data = json.loads(Path("results/summary.json").read_text())
Path("results/comparison.html").write_text(Path("cloud/chart.html").read_text().replace("__DATA__", json.dumps(data)))
