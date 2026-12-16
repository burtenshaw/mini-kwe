"""Recover a failed judgment without asking the agent for a second submission."""

import json
import os
import sys
from pathlib import Path


def grade(row: dict) -> None:
    from minikwe.agent import KEEP, Router
    from minikwe.evaluate import finalize
    from minikwe.jobbench import _manifest, _prompt, _select, grade_artifacts
    from minikwe.office import artifact_text, invalid_package

    root = Path("/out") / row["batch"] / "office" / row["policy"] / str(row["index"])
    if (root / "result.json").exists():
        raise ValueError("This episode already has a score")
    usage = json.loads((root / "usage.json").read_bytes())
    paths = list((root / "files").iterdir()) if (root / "files").exists() else []
    invalid = sum(invalid_package(p) for p in paths)
    if not any(u["role"] == "judge" for u in usage) and not (invalid and (root / "trace.json").is_file() and usage):
        raise ValueError("Missing evidence of a completed agent episode")
    split = row.get("split", "easy")
    task = _select(_manifest(), split, row["index"])
    trajectory = json.loads((root / "trace.json").read_bytes())
    policy, info = row["policy"], trajectory["info"]
    if (
        info["policy"] != KEEP.get(policy, policy)
        or info.get("keep", False) != (policy in KEEP)
        or _prompt(task) not in trajectory["messages"][1]["content"]
    ):
        raise ValueError("Submission does not match the requested JobBench task")
    files = {f.name: artifact_text(f) for f in paths}
    router = Router()
    result = grade_artifacts(task, split, files, router.judge)
    result["details"]["unreadable_packages"] = invalid
    result["details"]["regrade_revision"] = os.environ["KWE_REV"]
    (root / "regrade.json").write_text(json.dumps(router.usage))
    finalize(result, "office", row["policy"], row["index"], root, usage + router.usage, row["revision"])


def submit(batch: str, policy: str, index: int, *, manifest: Path = Path("results/regrades.jsonl")) -> None:
    import huggingface_hub as hf
    from launch import BUCKET, COMMAND, upload

    rows = [json.loads(line) for line in Path(f"results/{batch}.jsonl").read_text().splitlines()]
    (row,) = [r for r in rows if r["policy"] == policy and r["index"] == index and r["suite"] == "office"]
    script = COMMAND.split("python -m minikwe.evaluate")[0] + 'python cloud/regrade.py --worker "$2"'
    revision = upload()
    job = hf.run_job(
        image="python:3.13-slim",
        command=["bash", "-ec", script, "_", "office", json.dumps(row)],
        env={"KWE_REV": revision},
        secrets={"HF_TOKEN": hf.get_token()},
        name=f"kwe-regrade-{policy}-{index}",
        flavor="cpu-basic",
        timeout="10m",
        volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
    )
    print(job.id, flush=True)
    with manifest.open("a") as out:
        print(json.dumps(dict(row, regrade_job=job.id, regrade_revision=revision)), file=out)
    if hf.wait_for_job(job.id, poll_interval=5).status.stage != "COMPLETED":
        raise RuntimeError(f"Check hf jobs logs {job.id}")


if __name__ == "__main__":
    if sys.argv[1] == "--worker":
        grade(json.loads(sys.argv[2]))
    else:
        submit(sys.argv[1], sys.argv[2], int(sys.argv[3]))
