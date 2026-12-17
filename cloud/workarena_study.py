"""Matched WorkArena trials on the shared ServiceNow pool, with bounded concurrency and paired analysis."""

import hashlib
import json
import random
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

import huggingface_hub as hf
import typer
from browser_jobs import private, volume
from launch import upload
from workarena import BOOT, IMAGE, MANIFEST, POLICIES, TRIAL, access
from workarena_plan import paired, splits

app = typer.Typer()
ROOT = Path("results/workarena")
LOCK = Lock()
FIELDS = {"task", "seed", "policy", "model", "stage", "error", "status", "passed", "answered"}
FIELDS |= {"actions", "calls", "cost", "tokens", "outcomes", "ops", "where"}


def read(name: str) -> dict | list:
    return json.loads((ROOT / f"{name}.json").read_bytes())


def emit(name: str, data: object) -> None:
    with (ROOT / f"{name}.json").open("x") as stream:
        print(json.dumps(data, indent=2), file=stream)


def manifest(batch: str) -> list[dict]:
    path = ROOT / f"{batch}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def record(batch: str, item: dict) -> None:
    with LOCK, (ROOT / f"{batch}.jsonl").open("a") as out:
        print(json.dumps(item), file=out, flush=True)
        print(item["task"].removeprefix("workarena.servicenow."), item["seed"], item["policy"], item["phase"], flush=True)


def summary(lines: list[str]) -> dict | None:
    """The job prints its summary last. Keep only known fields, so nothing else can reach the repository."""
    if not lines or not lines[-1].startswith("{"):
        return None
    data = json.loads(lines[-1])
    return {k: v for k, v in data.items() if k in FIELDS}


def trial(batch: str, plan: dict, row: dict) -> None:
    job = hf.run_job(
        image=IMAGE,
        command=["bash", "-ec", BOOT + TRIAL, "_", row["task"], str(row["seed"]), row["policy"]],
        env=plan["environment"],
        secrets={"HF_TOKEN": hf.get_token()},
        name=f"kwe-wa-{batch}",
        flavor="cpu-basic",
        timeout="30m",
        volumes=[volume()],
    )
    record(batch, dict(**row, job=job.id, phase="started"))
    state = hf.wait_for_job(job.id, poll_interval=10).status.stage
    result = summary(list(hf.fetch_job_logs(job_id=job.id))) if state == "COMPLETED" else None
    record(batch, dict(**row, job=job.id, phase="finished", state=state, summary=result))


def execute(batch: str, plan: dict, parallel: int, trials: list[dict]) -> None:
    if parallel not in range(1, 4):
        raise ValueError("Run at most three trials at once on the shared pool")
    with ThreadPoolExecutor(parallel) as pool:
        list(pool.map(lambda row: trial(batch, plan, row), trials))
    collect(batch)


@app.command("splits")
def make_splits() -> None:
    """Write the fixed development, selection and test instances from the checked runtime's task list."""
    path = ROOT / "splits.json"
    if path.exists():
        raise FileExistsError(path)
    ROOT.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(splits(json.loads(MANIFEST.read_bytes())["tasks"]), indent=2) + "\n")


@app.command()
def run(batch: str, split: str, policies: str = "reviewkeep,upstreamkeep", parallel: int = 3, revision: str = "") -> None:
    """Run every planned task instance once per arm, in a fixed shuffled order."""
    if not batch.isalnum() or manifest(batch) or (ROOT / f"{batch}_plan.json").exists():
        raise ValueError("Choose a new alphanumeric batch name")
    arms = policies.split(",")
    if not set(arms) <= set(POLICIES) or len(arms) != len(set(arms)):
        raise ValueError(f"Choose distinct arms from {POLICIES}")
    instances = read("splits")[split]
    rng = random.Random(batch)
    rng.shuffle(instances)
    trials = [dict(**i, policy=p) for i in instances for p in rng.sample(arms, len(arms))]
    runtime = json.loads(MANIFEST.read_bytes())
    access()
    private()
    plan = dict(
        batch=batch,
        split=split,
        policies=arms,
        trials=trials,
        splits=hashlib.sha256((ROOT / "splits.json").read_bytes()).hexdigest(),
        environment=dict(KWE_REV=revision or upload(), RUNTIME=runtime["runtime"]),
    )
    emit(f"{batch}_plan", plan)
    print(len(trials), "trials", flush=True)
    execute(batch, plan, parallel, trials)


def latest(batch: str) -> dict:
    rows = [r for r in manifest(batch) if r["phase"] == "finished"]
    return {(r["task"], r["seed"], r["policy"]): r for r in rows}


@app.command()
def resume(batch: str, parallel: int = 3) -> None:
    """Replace a trial once when it failed before its episode began. Episodes are never rerun."""
    plan = read(f"{batch}_plan")
    done = latest(batch)
    starts = [(r["task"], r["seed"], r["policy"]) for r in manifest(batch) if r["phase"] == "started"]
    todo = []
    for t in plan["trials"]:
        key = (t["task"], t["seed"], t["policy"])
        result = (done.get(key) or {}).get("summary")
        if result and result["stage"] != "setup":
            continue
        if starts.count(key) > 1:
            raise RuntimeError(f"Already replaced once: {key}")
        todo.append(t)
    print(len(todo), "of", len(plan["trials"]), "trials to replace", flush=True)
    execute(batch, plan, parallel, todo)


@app.command()
def collect(batch: str) -> None:
    """Score every planned trial that began an episode. List setup failures separately."""
    plan = read(f"{batch}_plan")
    done = latest(batch)
    scored, unscored = [], []
    for t in plan["trials"]:
        result = (done.get((t["task"], t["seed"], t["policy"])) or {}).get("summary")
        if result and result["stage"] != "setup":
            scored.append(dict(result, passed=bool(result.get("passed"))))
        else:
            unscored.append(dict(t, error=(result or {}).get("error", "no summary")))
    data = dict(batch=batch, environment=plan["environment"], scored=scored, unscored=unscored)
    (ROOT / f"{batch}.json").write_text(json.dumps(data, indent=2) + "\n")
    for p in plan["policies"]:
        rows = [r for r in scored if r["policy"] == p]
        print(p, sum(r["passed"] for r in rows), "of", len(rows), "cost", round(sum(r.get("cost", 0) for r in rows), 4))
    print(len(unscored), "unscored", flush=True)


@app.command()
def choose(batch: str) -> None:
    """Apply the preregistered rule: more passed paired instances, then lower inference cost."""
    score = defaultdict(dict)
    for r in read(batch)["scored"]:
        score[r["policy"]][(r["task"], r["seed"])] = r
    keys = set.intersection(*(set(s) for s in score.values()))
    arms = {p: dict(passed=sum(s[k]["passed"] for k in keys), cost=sum(s[k].get("cost", 0) for k in keys)) for p, s in score.items()}
    selected = max(sorted(arms), key=lambda p: (arms[p]["passed"], -arms[p]["cost"]))
    emit("selection", dict(batch=batch, instances=len(keys), arms=arms, selected=selected))
    print("selected", selected, arms, flush=True)


@app.command()
def compare(name: str, batches: str, baseline: str = "upstreamkeep") -> None:
    """Paired comparison over all task types, then separately for types seen or unseen during selection."""
    rows = [r for b in batches.split(",") for r in read(b)["scored"]]
    seen = set(read("splits")["seen"])
    report = dict(batches=batches.split(","), all=paired(rows, baseline))
    report["seen"] = paired(rows, baseline, seen)
    report["unseen"] = paired(rows, baseline, {r["task"] for r in rows} - seen)
    emit(name, report)
    for part in ("all", "seen", "unseen"):
        for policy, row in report[part]["policies"].items():
            print(part, policy, row["passed"], "of", report[part]["instances"], f"{row['difference']:+.3f}", row["interval"])


if __name__ == "__main__":
    app()
