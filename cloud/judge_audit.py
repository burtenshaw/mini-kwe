"""Measure judge sensitivity to rubric ordering on fixed, untouched submissions."""

import json
import sys
from pathlib import Path

import huggingface_hub as hf


def audit(index: int, policy: str, folder: Path) -> dict:
    from minikwe.agent import Router
    from minikwe.jobbench import _download, _manifest, _select, evaluate
    from minikwe.office import extract

    router = Router()
    task = _select(_manifest(), "easy", index)
    rubrics = json.loads(_download(task + "/RUBRICS.json").read_bytes())["rubrics"]
    evidence = {p.name: extract(p) for p in (folder / "files").iterdir()} if (folder / "files").exists() else {}
    first = json.loads((folder / "result.json").read_bytes())
    second = evaluate(list(reversed(rubrics)), evidence, router.judge)
    a = first["details"]["rubrics"]
    b = second["details"]["rubrics"][::-1]
    changes = sum(x["passed"] != y["passed"] for x, y in zip(a, b, strict=True))
    return dict(
        index=index,
        policy=policy,
        original=first["score"],
        reversed=second["score"],
        changed=changes,
        blocks=len(a),
        cost=sum(u["cost"] for u in router.usage),
        calls=len(router.usage),
        tokens=sum(u["total_tokens"] for u in router.usage),
    )


def launch() -> None:
    from concurrent.futures import ThreadPoolExecutor

    from launch import BUCKET, COMMAND, upload

    revision = upload()
    indices = json.loads(Path("cloud/plan.json").read_text())["office"]["holdout"]
    script = COMMAND.split("python -m minikwe.evaluate")[0] + 'python cloud/judge_audit.py "$2" "$3"'

    def submit(pair: tuple[int, str]):
        i, p = pair
        job = hf.run_job(
            image="python:3.13-slim",
            command=["bash", "-ec", script, "_", "office", str(i), p],
            env={"KWE_REV": revision},
            secrets={"HF_TOKEN": hf.get_token()},
            name=f"kwe-audit-{i}-{p}",
            flavor="cpu-basic",
            timeout="15m",
            volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
        )
        return dict(job=job.id, index=i, policy=p, revision=revision)

    eligible = {f.path for f in hf.list_bucket_tree(BUCKET, prefix="testoffice/", recursive=True)}
    pairs = [(i, p) for i in indices for p in ["basic", "checkpoint"]]
    if not all(f"testoffice/office/{p}/{i}/result.json" in eligible for i, p in pairs):
        raise ValueError("Incomplete primary judgments")
    with Path("results/audit.jsonl").open("x") as f, ThreadPoolExecutor(4) as pool:
        for record in pool.map(submit, pairs):
            print(json.dumps(record), file=f, flush=True)
            print(record["job"], flush=True)


def collect() -> None:
    from launch import BUCKET

    records = [json.loads(line) for line in Path("results/audit.jsonl").read_text().splitlines()]
    jobs = hf.wait_for_job([r["job"] for r in records], poll_interval=10)
    failed = [j.id for j in jobs if j.status.stage != "COMPLETED"]
    if failed:
        raise RuntimeError(f"Audit failures: {failed}")
    script = """import json,statistics
from pathlib import Path
rows = [json.loads(p.read_bytes()) for p in sorted(Path('/out/audit').glob('*.json'))]
assert len(rows)==54
summary = {}
for p in ['basic','checkpoint']:
    cohort = [r for r in rows if r['policy']==p]
    assert len(cohort)==27
    summary[p] = dict(original=statistics.mean(r['original'] for r in cohort),reversed=statistics.mean(r['reversed'] for r in cohort),
        absolute_change=statistics.mean(abs(r['original']-r['reversed']) for r in cohort),changed=sum(r['changed'] for r in cohort),blocks=sum(r['blocks'] for r in cohort))
Path('/out/audit.json').write_text(json.dumps(dict(summary=summary,rows=rows,cost=sum(r['cost'] for r in rows)),indent=2))
"""
    job = hf.run_job(
        image="python:3.13-slim",
        command=["python", "-c", script],
        name="kwe-audit-summary",
        flavor="cpu-basic",
        timeout="5m",
        volumes=[hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=False)],
    )
    print(job.id, flush=True)
    if hf.wait_for_job(job.id, poll_interval=5).status.stage != "COMPLETED":
        raise RuntimeError(job.id)
    hf.download_bucket_files(BUCKET, [("audit.json", "results/audit.json")], raise_on_missing_files=True)


if __name__ == "__main__":
    if sys.argv[1] == "launch":
        launch()
    elif sys.argv[1] == "collect":
        collect()
    else:
        index, policy = int(sys.argv[1]), sys.argv[2]
        target = Path("/out/audit")
        target.mkdir(exist_ok=True)
        record = audit(index, policy, Path("/out/testoffice/office") / policy / str(index))
        (target / f"{index}-{policy}.json").write_text(json.dumps(record))
