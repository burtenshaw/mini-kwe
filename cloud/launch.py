"""Submit immutable, individually addressable trials to Hugging Face Jobs."""

import hashlib
import io
import json
import os
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import BoundedSemaphore

import huggingface_hub as hf
import yaml

BUCKET = os.environ["BUCKET"]
SUBMISSIONS = BoundedSemaphore(12)
RECOMMENDED = {"web": "guide", "replay": "guide", "office": "publisherkeep", "automation": "discusskeep"}
COMMAND = """
set -eu
cd /tmp
echo "$KWE_REV  /out/src/$KWE_REV.zip" | sha256sum -c -
python -m zipfile -e "/out/src/$KWE_REV.zip" /tmp
runtime="$1"
if [ "$runtime" = office ] && [ -f /out/office-v2.tgz ]; then runtime=office-v2; fi
tar xzf "/out/$runtime.tgz"
if [[ "${3:-}" == upstream* ]] && [ "$1" != base ]; then
    mkdir -p /tmp/extra
    tar xzf /out/shell.tgz -C /tmp/extra
fi
export PYTHONPATH=/tmp/lib:/tmp/src MSWEA_SILENT_STARTUP=1
python -m minikwe.evaluate "$2" "$3" "$4" "/out/$5/$2/$3/$4"
"""


def upload() -> str:
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("cloud/plan.json"), Path("cloud/plan.json").read_bytes())
        for asset in (Path("src/minikwe/ranker.json"), Path("src/minikwe/observe.js")):
            z.writestr(zipfile.ZipInfo(str(asset)), asset.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
        z.writestr(
            zipfile.ZipInfo("mini.json"),
            json.dumps(yaml.safe_load(Path("src/minisweagent/config/mini.yaml").read_text())),
        )
        for directory in ["src/minikwe", "src/minisweagent", "tests/kwe", "tests/minikwe", "tests/browser", "cloud"]:
            for path in sorted(Path(directory).rglob("*.py")):
                z.writestr(zipfile.ZipInfo(str(path)), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    rev = hashlib.sha256(content.getvalue()).hexdigest()
    hf.batch_bucket_files(BUCKET, add=[(content.getvalue(), f"src/{rev}.zip")])
    return rev


def launch(
    batch: str, suite: str, policies: str, indices: str, *, revision: str | None = None, office_split: str = "easy"
) -> None:
    manifest = Path("results") / f"{batch}.jsonl"
    manifest.parent.mkdir(exist_ok=True)
    if office_split not in {"easy", "main"} or (office_split != "easy" and suite != "office"):
        raise ValueError("Invalid JobBench split")
    if suite not in RECOMMENDED:
        raise ValueError("Unknown suite")
    arms = [RECOMMENDED[suite] if p == "recommended" else p for p in policies.split(",")]
    jobs = [(p, int(i)) for i in indices.split(",") if i for p in arms]
    if not jobs or any(not p.isalnum() or i < 0 for p, i in jobs):
        raise ValueError("Invalid trial configuration")
    if not batch.isalnum() or len(set(jobs)) != len(jobs) or manifest.exists():
        raise ValueError("Use a fresh alphanumeric batch ID and distinct trials")

    if not hf.bucket_info(BUCKET).private:
        raise ValueError("Use a private bucket for benchmarks")
    if next(iter(hf.list_bucket_tree(BUCKET, prefix=batch + "/", recursive=True)), None) is not None:
        raise ValueError(f"Existing private results for {batch}. Choose a fresh batch ID.")
    rev = revision or upload()

    def submit(pair: tuple[str, int]) -> dict:
        policy, index = pair
        with SUBMISSIONS:
            job = hf.run_job(
                image="python:3.13-slim",
                command=[
                    "bash",
                    "-ec",
                    COMMAND,
                    "_",
                    "base" if suite in ("web", "replay") else suite,
                    suite,
                    policy,
                    str(index),
                    batch,
                ],
                env={"KWE_REV": rev, **({"KWE_JOBBENCH_SPLIT": office_split} if suite == "office" else {})},
                secrets={"HF_TOKEN": hf.get_token()},
                flavor="cpu-basic",
                timeout="30m",
                name=f"kwe-{batch}-{suite}-{policy}-{index}",
                volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
            )
        row = dict(batch=batch, suite=suite, policy=policy, index=index, job=job.id, revision=rev)
        if suite == "office":
            row["split"] = office_split
        return row

    with manifest.open("x") as f, ThreadPoolExecutor(4) as pool:
        for start in range(0, len(jobs), 40):
            futures = [pool.submit(submit, pair) for pair in jobs[start : start + 40]]
            for future in futures:
                if not future.exception():
                    row = future.result()
                    print(json.dumps(row), file=f, flush=True)
                    print(row["job"], row["policy"], row["index"], flush=True)
            for future in futures:
                future.result()
            if start + 40 < len(jobs):
                hf.wait_for_job([f.result()["job"] for f in futures], poll_interval=10)


if __name__ == "__main__":
    launch(*sys.argv[1:])
