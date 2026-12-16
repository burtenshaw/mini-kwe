"""Recompute the checked-in study on HF Jobs using only its public summary files."""

import hashlib
import io
import json
import zipfile
from pathlib import Path

import huggingface_hub as hf
from launch import BUCKET


def run() -> None:
    if not hf.bucket_info(BUCKET).private:
        raise ValueError("Use a private bucket")
    target = Path("results/toolsverified.json")
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for pattern in ("cloud/*.py", "cloud/plan.json", "results/*.json", "results/*.jsonl"):
            for path in sorted(Path(".").glob(pattern)):
                if path not in (target, Path("results/toolsverified_run.json")):
                    archive.writestr(zipfile.ZipInfo(str(path)), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    revision = hashlib.sha256(data.getvalue()).hexdigest()
    hf.batch_bucket_files(BUCKET, add=[(data.getvalue(), f"validation/{revision}.zip")])
    command = """cd /tmp
echo "$KWE_REV  /out/validation/$KWE_REV.zip" | sha256sum -c -
python -m zipfile -e "/out/validation/$KWE_REV.zip" .
python cloud/verify_tools.py > "/out/validation/$KWE_REV.json"
"""
    job = hf.run_job(
        image="python:3.13-slim",
        command=["bash", "-ec", command],
        env={"KWE_REV": revision},
        name="kwe-verify-tools",
        flavor="cpu-basic",
        timeout="8m",
        volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
    )
    print(job.id, flush=True)
    if hf.wait_for_job(job.id, poll_interval=5).status.stage != "COMPLETED":
        raise RuntimeError(f"Check hf jobs logs {job.id}")
    hf.download_bucket_files(BUCKET, [(f"validation/{revision}.json", target)], raise_on_missing_files=True)
    target.with_name("toolsverified_run.json").write_text(
        json.dumps(dict(job=job.id, revision=revision), indent=2) + "\n"
    )
    print(target.read_text())


if __name__ == "__main__":
    run()
