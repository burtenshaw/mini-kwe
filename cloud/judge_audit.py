"""Measure judge sensitivity to rubric ordering on fixed, untouched submissions."""

import json
import sys
from pathlib import Path

import huggingface_hub as hf


def audit(index: int, policy: str, folder: Path, split: str = "easy") -> dict:
    from minikwe.agent import Router
    from minikwe.jobbench import REVISION, _download, _manifest, _select, evaluate
    from minikwe.office import artifact_text

    router = Router()
    first = json.loads((folder / "result.json").read_bytes())
    task = _select(_manifest(), split, index)
    if (
        first["index"] != index
        or first["policy"] != policy
        or first["details"]["split"] != split
        or first["details"]["revision"] != REVISION
        or first["task_id"] != "__".join(task.split("/")[1:])
    ):
        raise ValueError("Mismatched JobBench submission")
    rubrics = json.loads(_download(task + "/RUBRICS.json").read_bytes())["rubrics"]
    evidence = {p.name: artifact_text(p) for p in (folder / "files").iterdir()} if (folder / "files").exists() else {}
    if {name: len(text) for name, text in evidence.items()} != first["details"]["artifact_chars"]:
        raise ValueError("Saved evidence differs from the original submission")
    second = evaluate(list(reversed(rubrics)), evidence, router.judge)
    a = first["details"]["rubrics"]
    b = second["details"]["rubrics"][::-1]
    changes = sum(x["passed"] != y["passed"] for x, y in zip(a, b, strict=True))
    return dict(
        index=index,
        split=split,
        task_id=first["task_id"],
        policy=policy,
        original=first["score"],
        reversed=second["score"],
        changed=changes,
        blocks=len(a),
        cost=sum(u["cost"] for u in router.usage),
        calls=len(router.usage),
        tokens=sum(u["total_tokens"] for u in router.usage),
    )


def audit_name(batch: str) -> str:
    if not batch.isalnum():
        raise ValueError("Invalid source batch")
    return "audit" if batch == "testoffice" else f"{batch}audit"


def launch(batch: str, revision: str = "") -> None:
    from concurrent.futures import ThreadPoolExecutor

    from launch import BUCKET, COMMAND, upload

    name = audit_name(batch)
    revision = revision or upload()
    source = [json.loads(line) for line in Path(f"results/{batch}.jsonl").read_text().splitlines()]
    pairs = [(r["index"], r["policy"]) for r in source]
    if (
        not source
        or len(set(pairs)) != len(source)
        or any(r["suite"] != "office" or r["batch"] != batch for r in source)
    ):
        raise ValueError("An audit requires a nonempty manifest of distinct office trials")
    (split,) = {r.get("split", "easy") for r in source}
    script = COMMAND.split("python -m minikwe.evaluate")[0] + 'python cloud/judge_audit.py "$2" "$3" "$4" "$5"'

    def submit(pair: tuple[int, str]):
        i, p = pair
        job = hf.run_job(
            image="python:3.13-slim",
            command=["bash", "-ec", script, "_", "office", batch, str(i), p, split],
            env={"KWE_REV": revision},
            secrets={"HF_TOKEN": hf.get_token()},
            name=f"kwe-{name}-{i}-{p}",
            flavor="cpu-basic",
            timeout="15m",
            volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
        )
        return dict(job=job.id, batch=batch, index=i, policy=p, revision=revision, split=split)

    eligible = {f.path for f in hf.list_bucket_tree(BUCKET, prefix=f"{batch}/", recursive=True)}
    if not all(f"{batch}/office/{p}/{i}/result.json" in eligible for i, p in pairs):
        raise ValueError("Incomplete primary judgments")
    with Path(f"results/{name}.jsonl").open("x") as f, ThreadPoolExecutor(4) as pool:
        for record in pool.map(submit, pairs):
            print(json.dumps(record), file=f, flush=True)
            print(record["job"], flush=True)


def retry(batch: str, job_id: str) -> None:
    """Repeat an unsuccessful audit without changing the saved submission or any valid verdict."""
    from launch import BUCKET

    name = audit_name(batch)
    path = Path(f"results/{name}.jsonl")
    records = [json.loads(line) for line in path.read_text().splitlines()]
    (row,) = [r for r in records if r["job"] == job_id]
    target = f"{name}/{row['index']}-{row['policy']}.json"
    if hf.inspect_job(job_id=job_id).status.stage != "ERROR" or any(hf.list_bucket_tree(BUCKET, prefix=target)):
        raise ValueError("Only failed audits without a saved judgment can be retried")
    job = hf.rerun_job(job_id=job_id)
    row.setdefault("failed_jobs", []).append(job_id)
    row["job"] = job.id
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    print(job.id, flush=True)


def collect(batch: str) -> None:
    from launch import BUCKET

    name = audit_name(batch)
    records = [json.loads(line) for line in Path(f"results/{name}.jsonl").read_text().splitlines()]
    jobs = hf.wait_for_job([r["job"] for r in records], poll_interval=10)
    failed = [j.id for j in jobs if j.status.stage != "COMPLETED"]
    if failed:
        raise RuntimeError(f"Audit failures: {failed}")
    script = """import json,statistics,sys
from pathlib import Path
name, expected = sys.argv[1:]
rows = [json.loads(p.read_bytes()) for p in sorted(Path('/out', name).glob('*.json'))]
assert sorted((r["policy"],r["index"]) for r in rows) == sorted(map(tuple,json.loads(expected)))
summary = {}
for p in sorted({r['policy'] for r in rows}):
    cohort = [r for r in rows if r['policy']==p]
    assert len(cohort)==len({r["index"] for r in rows})
    summary[p] = dict(original=statistics.mean(r['original'] for r in cohort),reversed=statistics.mean(r['reversed'] for r in cohort),
        absolute_change=statistics.mean(abs(r['original']-r['reversed']) for r in cohort),changed=sum(r['changed'] for r in cohort),blocks=sum(r['blocks'] for r in cohort))
Path('/out', name+'.json').write_text(json.dumps(dict(summary=summary,rows=rows,cost=sum(r['cost'] for r in rows)),indent=2))
"""
    job = hf.run_job(
        image="python:3.13-slim",
        command=["python", "-c", script, name, json.dumps([(r["policy"], r["index"]) for r in records])],
        name=f"kwe-{name}-summary",
        flavor="cpu-basic",
        timeout="5m",
        volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
    )
    print(job.id, flush=True)
    if hf.wait_for_job(job.id, poll_interval=5).status.stage != "COMPLETED":
        raise RuntimeError(job.id)
    hf.download_bucket_files(BUCKET, [(f"{name}.json", f"results/{name}.json")], raise_on_missing_files=True)


if __name__ == "__main__":
    if sys.argv[1] == "launch":
        launch(sys.argv[2] if len(sys.argv) > 2 else "testoffice")
    elif sys.argv[1] == "retry":
        retry(sys.argv[2], sys.argv[3])
    elif sys.argv[1] == "collect":
        collect(sys.argv[2] if len(sys.argv) > 2 else "testoffice")
    else:
        batch, index, policy = sys.argv[1], int(sys.argv[2]), sys.argv[3]
        target = Path("/out", audit_name(batch))
        target.mkdir(exist_ok=True)
        record = audit(index, policy, Path("/out", batch, "office") / policy / str(index), sys.argv[4])
        (target / f"{index}-{policy}.json").write_text(json.dumps(record))
