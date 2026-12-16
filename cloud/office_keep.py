"""Run a fixed Easy retest with shared in-memory reasoning settings and a three-arm preflight."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import BoundedSemaphore, Lock

import huggingface_hub as hf
import typer
from launch import BUCKET, COMMAND, launch
from office_keep_report import ARMS, REFERENCE, digest
from office_round import archive, check
from tool_report import analyze
from tools_study import CONFIRM

app = typer.Typer()


def indices() -> list[int]:
    ids = sorted(json.loads(x)["index"] for x in Path(f"results/{REFERENCE}.jsonl").read_text().splitlines())
    if ids != sorted(CONFIRM["office"]) or len(set(ids)) != 32:
        raise ValueError("Unexpected Easy reference tasks")
    return ids


@app.command()
def preflight(prefix: str, revision: str = "") -> None:
    """Launch the first matched task once, then verify private traces before continuing."""
    check(prefix)
    batch = prefix + "1"
    path = Path(f"results/{batch}.jsonl")
    if not path.exists():
        launch(batch, "office", ",".join(ARMS), str(indices()[0]), revision=revision or None)
    rev = archive(path, revision)
    jobs = [json.loads(x)["job"] for x in path.read_text().splitlines()]
    if len(jobs) != len(ARMS) or any(j.status.stage != "COMPLETED" for j in hf.wait_for_job(jobs, poll_interval=10)):
        raise ValueError("Check the pilot jobs")
    analyze(
        prefix + "preflight",
        dict(preflight=True, indices=indices(), batches=[batch], trial_revision=rev),
        worker="office_keep_report",
    )


@app.command()
def run(prefix: str) -> None:
    """Keep 36 slots busy while preserving the original per-episode job, runtime and archive."""
    check(prefix)
    batches = [prefix + n for n in ("1", "2")]
    pilot = json.loads(Path(f"results/{prefix}preflight_run.json").read_bytes())
    rev = archive(Path(f"results/{batches[0]}.jsonl"), pilot["trial_revision"])
    if pilot["indices"] != indices() or pilot["batches"] != batches[:1]:
        raise ValueError("Unexpected preflight")
    if any(
        not a["calls_with_reasoning_history"]
        for a in json.loads(Path(f"results/{prefix}preflight.json").read_bytes()).values()
    ):
        raise ValueError("Check reasoning retention before submitting")
    schedule(batches, ARMS, indices(), rev, slots=36)


def schedule(batches: list[str], arms: tuple[str, ...], ids: list[int], rev: str, *, slots: int) -> None:
    existing = {}
    tasks = [(b, p, i) for b in batches for i in ids for p in arms]
    for b in batches:
        manifest = Path(f"results/{b}.jsonl")
        if not manifest.exists():
            if next(iter(hf.list_bucket_tree(BUCKET, prefix=b + "/", recursive=True)), None) is not None:
                raise ValueError("Use a fresh private batch")
            continue
        for line in manifest.read_text().splitlines():
            row = json.loads(line)
            key = row["batch"], row["policy"], row["index"]
            if key not in tasks or key in existing or key[0] != b or row["revision"] != rev or row["split"] != "easy":
                raise ValueError("Unexpected trial")
            existing[key] = row["job"]
    submissions = BoundedSemaphore(4)
    writing = Lock()

    def trial(task: tuple[str, str, int]) -> None:
        batch, policy, index = task
        job_id = existing.get(task)
        if not job_id:
            with submissions:
                job = hf.run_job(
                    image="python:3.13-slim",
                    command=["bash", "-ec", COMMAND, "_", "office", "office", policy, str(index), batch],
                    env={"KWE_REV": rev, "KWE_JOBBENCH_SPLIT": "easy"},
                    secrets={"HF_TOKEN": hf.get_token()},
                    flavor="cpu-basic",
                    timeout="30m",
                    name=f"kwe-{batch}-office-{policy}-{index}",
                    volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
                )
                job_id = job.id
                row = dict(
                    batch=batch, suite="office", policy=policy, index=index, job=job_id, revision=rev, split="easy"
                )
                with writing, Path(f"results/{batch}.jsonl").open("a") as out:
                    print(json.dumps(row), file=out)
        status = hf.wait_for_job(job_id, poll_interval=15).status.stage
        print(status, batch, policy, index, job_id, flush=True)

    with ThreadPoolExecutor(slots) as pool:
        list(pool.map(trial, sorted(tasks, key=lambda x: x not in existing)))


def checked_exports(prefix: str, arms: tuple[str, ...]) -> dict:
    check(prefix)
    batches = [prefix + n for n in ("1", "2")]
    rev = archive(Path(f"results/{batches[0]}.jsonl"), "")
    receipts = Path(f"results/{prefix}regrades.jsonl")
    regrades = [json.loads(x) for x in receipts.read_text().splitlines()] if receipts.exists() else []
    exports = {}
    jobs = set()
    recovered = set()
    for batch in batches:
        path = Path(f"results/{batch}.jsonl")
        scheduled = [json.loads(x) for x in path.read_text().splitlines()]
        trials = json.loads(path.with_suffix(".json").read_bytes())
        exports[batch] = digest(trials)
        if sorted((r["policy"], r["index"]) for r in scheduled) != sorted((p, i) for p in arms for i in indices()):
            raise ValueError(f"Incomplete manifest for {batch}")
        for r in scheduled:
            if (r["batch"], r["revision"], r["suite"], r["split"]) != (batch, rev, "office", "easy") or r[
                "job"
            ] in jobs:
                raise ValueError("Repeated job or inconsistent manifest")
            jobs.add(r["job"])
            (row,) = [t for t in trials if t["policy"] == r["policy"] and t["index"] == r["index"]]
            if revision := row["details"].get("regrade_revision"):
                attempts = [a for a in regrades if all(a[k] == v for k, v in r.items())]
                if not attempts or attempts[-1]["regrade_revision"] != revision:
                    raise ValueError("Missing or incorrect regrade receipt")
                recovered.update(a["regrade_job"] for a in attempts)
    if len(recovered) != len(regrades) or recovered.intersection(jobs):
        raise ValueError("Inconsistent regrade jobs")
    return dict(indices=indices(), batches=batches, trial_revision=rev, exports=exports)


@app.command()
def report(prefix: str) -> None:
    """Use only the two matched repeat files and the original task identities."""
    config = checked_exports(prefix, ARMS)
    exports = config["exports"]
    analyze(prefix + "comparison", config, worker="office_keep_report")
    analyze(prefix + "failures", dict(exports=exports), worker="office_keep_failures")
    analyze(prefix + "queries", dict(exports=exports, queries=True), worker="office_keep_failures")


if __name__ == "__main__":
    app()
