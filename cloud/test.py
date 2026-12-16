"""Run offline adapter and protocol tests in the same runtimes used for evaluation."""

import huggingface_hub as hf
from launch import BUCKET, COMMAND, upload

rev = upload()
jobs = []
pytest = 'PYTHONPATH=/tmp/cloud:$PYTHONPATH python -m pytest -q --confcutdir="$2" "$2"'
for name, args, check in [
    ("office", ["office", "tests/kwe"], pytest),
    ("automation", ["automation", "tests/minikwe"], pytest),
    ("shell", ["office", "office", "upstream"], "python cloud/check_shell.py"),
]:
    script = COMMAND.split("python -m minikwe.evaluate")[0] + check
    job = hf.run_job(
        image="python:3.13-slim",
        command=["bash", "-ec", script, "_", *args],
        env={"KWE_REV": rev, "HF_TOKEN": "unavailable-to-shell"},
        name="kwe-tests-" + name,
        flavor="cpu-basic",
        timeout="10m",
        volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=True)],
    )
    print(job.id, flush=True)
    jobs.append(job.id)
results = hf.wait_for_job(jobs, poll_interval=5)
for j in results:
    print(j.id, j.status.stage)
    for line in hf.fetch_job_logs(job_id=j.id):
        print(line)
if not all(j.status.stage == "COMPLETED" for j in results):
    raise SystemExit(1)
