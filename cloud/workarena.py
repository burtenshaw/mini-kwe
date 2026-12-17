"""Build the public WorkArena runtime or run one gated episode on HF Jobs."""

import hashlib
import json
import re
from pathlib import Path

import huggingface_hub as hf
import typer
from browser_jobs import private, volume, wait
from launch import upload

app = typer.Typer()
IMAGE = "mcr.microsoft.com/playwright/python:v1.44.0-jammy"
POOL = "ServiceNow/WorkArena-Instances"
MANIFEST = Path("results/workarena_runtime.json")
POLICIES = ("reviewkeep", "sitekeep", "upstreamkeep")
BOOT = """set -eu
cd /tmp
echo "$KWE_REV  /out/src/$KWE_REV.zip" | sha256sum -c -
python -m zipfile -e "/out/src/$KWE_REV.zip" .
export PYTHONPATH=/tmp/lib:/tmp/src:/tmp/cloud MSWEA_SILENT_STARTUP=1
"""
CHECK = """
python -m pip install -q --disable-pip-version-check --only-binary=:all: --ignore-installed -t lib \
  browsergym-workarena==0.5.3 browsergym-core==0.14.3 playwright==1.44.0 huggingface-hub==1.6.0 \
  'filelock<4' python-dotenv platformdirs rich jinja2 pytest
printf '%s' "$TEST_SOURCE" > test_workarena.py
python -c 'from workarena_trial import TASKS; print("Tasks", *sorted(TASKS))'
python -m pytest -q test_workarena.py
python -m pip freeze --path lib > versions.txt
tar czf workarena.tgz lib versions.txt
digest=$(sha256sum workarena.tgz | cut -d' ' -f1)
mkdir -p /out/workarena/runtime
cp workarena.tgz "/out/workarena/runtime/$digest.tgz"
echo "Runtime $digest"
"""
UNPACK = """
cp "/out/workarena/runtime/$RUNTIME.tgz" workarena.tgz
echo "$RUNTIME  workarena.tgz" | sha256sum -c -
tar xzf workarena.tgz
"""
TRIAL = (
    UNPACK
    + """
python cloud/workarena_trial.py "$@" > /tmp/episode.log 2>&1
cat /tmp/summary.json
"""
)


@app.command()
def check(manifest: Path = MANIFEST) -> None:
    """Test official task registration and framed browser controls without a pool account or inference."""
    private()
    tests = Path("tests/workarena/test_workarena.py").read_text()
    revision = upload()
    job = hf.run_job(
        image=IMAGE,
        command=["bash", "-ec", BOOT + CHECK],
        env={"KWE_REV": revision, "TEST_SOURCE": tests},
        name="kwe-workarena-check",
        flavor="cpu-basic",
        timeout="15m",
        volumes=[volume(True)],
    )
    lines = wait(job.id)
    (runtime,) = [s.split()[1] for s in lines if s.startswith("Runtime ")]
    (tasks,) = [s.split()[1:] for s in lines if s.startswith("Tasks ")]
    record = dict(
        image=IMAGE,
        runtime=runtime,
        tasks=tasks,
        job=job.id,
        revision=revision,
        tests=hashlib.sha256(tests.encode()).hexdigest(),
    )
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(record, indent=2) + "\n")


@app.command()
def test() -> None:
    """Run the adapter tests in the checked runtime without rebuilding it."""
    private()
    runtime = json.loads(MANIFEST.read_bytes())["runtime"]
    job = hf.run_job(
        image=IMAGE,
        command=["bash", "-ec", BOOT + UNPACK + 'printf "%s" "$TEST_SOURCE" > test_workarena.py\npython -m pytest -q -rs test_workarena.py'],
        env={"KWE_REV": upload(), "RUNTIME": runtime, "TEST_SOURCE": Path("tests/workarena/test_workarena.py").read_text()},
        name="kwe-workarena-test",
        flavor="cpu-basic",
        timeout="15m",
        volumes=[volume()],
    )
    wait(job.id)


@app.command()
def access() -> None:
    """Check HF gate authorization without fetching instance details or starting a job."""
    hf.auth_check(repo_id=POOL, repo_type="dataset")
    print("WorkArena pool access confirmed.")


@app.command()
def run(
    task: str,
    seed: int,
    output: Path,
    policy: str = "reviewkeep",
    manifest: Path = MANIFEST,
) -> None:
    """Run a single WorkArena L1 task after checking pool access. Return only non-content metrics."""
    runtime = json.loads(manifest.read_bytes())
    if task not in runtime["tasks"] or not 0 <= seed < 2**32:
        raise ValueError("Choose a task in the manifest and a nonnegative 32-bit seed")
    if policy not in POLICIES or output.exists():
        raise ValueError(f"Choose one of {POLICIES} and a fresh output file")
    if runtime["image"] != IMAGE or not re.fullmatch("[a-f0-9]{64}", runtime["runtime"]):
        raise ValueError("Run the matching WorkArena check")
    access()
    private()
    revision = upload()
    job = hf.run_job(
        image=IMAGE,
        command=["bash", "-ec", BOOT + TRIAL, "_", task, str(seed), policy],
        env={"KWE_REV": revision, "RUNTIME": runtime["runtime"]},
        secrets={"HF_TOKEN": hf.get_token()},
        name="kwe-workarena-trial",
        flavor="cpu-basic",
        timeout="30m",
        volumes=[volume()],
    )
    summary = json.loads(wait(job.id)[-1])
    summary.update(job=job.id, revision=revision, runtime=runtime["runtime"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as stream:
        print(json.dumps(summary, indent=2), file=stream)


if __name__ == "__main__":
    app()
