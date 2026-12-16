"""Run training on HF Jobs. Keep training identifiers and features on the private volume."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import huggingface_hub as hf
import typer
from launch import BUCKET, COMMAND, upload


def run(prefix: str, revision: str = "", fit_only: bool = False) -> None:
    if not prefix.isalnum() or not hf.bucket_info(BUCKET).private:
        raise ValueError("Choose an alphanumeric run name and private volume")
    rev = revision or upload()
    command = (
        COMMAND.split("python -m minikwe.evaluate")[0]
        + """
if [ "$2" = fit ]; then
    pip install --quiet --disable-pip-version-check --only-binary=:all: numpy==2.2.6 scipy==1.15.3 scikit-learn==1.6.1
    export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
fi
python cloud/train_ranker.py "$3" "$2"
"""
    )

    def submit(stage: str) -> str:
        job = hf.run_job(
            image="python:3.13-slim",
            command=["bash", "-ec", command, "_", "base", stage, prefix],
            env={"KWE_REV": rev},
            name=f"kwe-{prefix}-{stage}",
            flavor="cpu-basic",
            timeout="25m",
            volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
        )
        print(stage, job.id, flush=True)
        return job.id

    manifest = Path(f"results/{prefix}.json")
    if not fit_only:
        with ThreadPoolExecutor(5) as pool:
            jobs = list(pool.map(submit, map(str, range(1, 11))))
        manifest.write_text(json.dumps(dict(revision=rev, shards=jobs), indent=2) + "\n")
        if any(j.status.stage != "COMPLETED" for j in hf.wait_for_job(jobs, poll_interval=10)):
            raise RuntimeError("Training feature extraction failed")
    job = submit("fit")
    manifest.write_text(
        json.dumps(json.loads(manifest.read_bytes()) | dict(fit=job, fit_revision=rev), indent=2) + "\n"
    )
    if hf.wait_for_job(job, poll_interval=5).status.stage != "COMPLETED":
        raise RuntimeError("Failed to fit ranker")
    hf.download_bucket_files(
        BUCKET, [(f"{prefix}/ranker.json", Path("src/minikwe/ranker.json"))], raise_on_missing_files=True
    )


if __name__ == "__main__":
    typer.run(run)
