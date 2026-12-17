"""Run whole browser episodes on HF Jobs and download only audit summaries."""

import json
import random
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from threading import Lock, Semaphore

import huggingface_hub as hf
import typer
from browser_cases import Case, cases, frozen_cases
from browser_jobs import BOOT, IMAGE, private, runtime, volume, wait
from browser_metrics import confirmation, digest
from launch import BUCKET, upload
from linked_desk import LINKED, PAIRS, RELATED

from minikwe.config import OPTIONS, THINK
from minikwe.interaction import BROWSER_PROMPTS, REASONING

app = typer.Typer()
ROOT = Path("results")


def require_name(name: str) -> None:
    if not name or not name.isalnum():
        raise ValueError("Choose an alphanumeric name")


def manifest(batch: str) -> list[dict]:
    require_name(batch)
    return [json.loads(s) for s in (ROOT / f"{batch}.jsonl").read_text().splitlines()]


def job_for(row: dict) -> str:
    return hf.run_job(
        image=IMAGE,
        command=[
            "bash",
            "-ec",
            BOOT + 'python cloud/browser_trial.py "$@"',
            "_",
            row["batch"],
            row["split"],
            row["policy"],
            json.dumps(row["case"]),
        ],
        env={"KWE_REV": row["revision"], "RUNTIME": row["runtime"]},
        secrets={"HF_TOKEN": hf.get_token()},
        name=f"kwe-{row['batch']}-{row['policy']}-{row['index']}",
        labels={"kwe_browser_batch": row["batch"]},
        flavor="cpu-basic",
        timeout="30m",
        volumes=[volume(True)],
    ).id


def finish(jobs: list[str]) -> None:
    namespace = hf.whoami()["name"]

    def wait_for(job: str) -> str:
        return hf.wait_for_job(job, poll_interval=10, namespace=namespace).status.stage

    with ThreadPoolExecutor(8) as pool:
        failed = [j for j, state in zip(jobs, pool.map(wait_for, jobs), strict=True) if state != "COMPLETED"]
    if failed:
        raise RuntimeError(f"Check failed jobs {failed}")


def validate(batch: str) -> None:
    rows = manifest(batch)
    trials = json.loads((ROOT / f"{batch}_plan.json").read_bytes())
    submitted = {r["job"] for r in rows}
    assert len(submitted) == len(rows) == len(trials)
    assert sorted(json.dumps(p, sort_keys=True) for p in trials) == sorted(
        json.dumps({k: r[k] for k in trials[0]}, sort_keys=True) for r in rows
    )


def analyze(name: str, args: list[str]) -> None:
    require_name(name)
    private()
    path = ROOT / f"{name}.json"
    if path.exists():
        raise FileExistsError(path)
    rev = upload()
    command = """cd /tmp
echo "$KWE_REV  /out/src/$KWE_REV.zip" | sha256sum -c -
python -m zipfile -e "/out/src/$KWE_REV.zip" .
python cloud/browser_metrics.py "$@"
"""
    browser_runtime = args[0] in ("readback", "suggestions", "drift")
    env = {"KWE_REV": rev, **({"RUNTIME": runtime()} if browser_runtime else {})}
    if args[0] == "readback":
        command = BOOT + 'python cloud/browser_readback.py "$1" "${@:3}"'
    if args[0] == "suggestions":
        command = BOOT + 'python cloud/browser_metrics.py "$@"'
    if args[0] == "drift":
        env.update(KWE_REV=args[2], AUDIT=rev)
        command = (
            BOOT
            + """echo "$AUDIT  /out/src/$AUDIT.zip" | sha256sum -c -
python -c 'import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extract("cloud/browser_drift.py")' "/out/src/$AUDIT.zip"
python cloud/browser_drift.py "$1" "$3"
"""
        )
    job = hf.run_job(
        image=IMAGE if browser_runtime else "python:3.13-slim",
        command=["bash", "-ec", command, "_", name, *args],
        env=env,
        name="kwe-audit-" + name,
        flavor="cpu-basic",
        timeout="30m" if args[0] == "drift" else "15m",
        volumes=[volume(True)],
    )
    wait(job.id)
    hf.download_bucket_files(BUCKET, [(f"browser/reports/{name}.json", path)], raise_on_missing_files=True)
    path.with_name(name + "_run.json").write_text(
        json.dumps(dict(job=job.id, revision=rev, args=args), indent=2) + "\n"
    )


@app.command()
def run(
    batch: str, policies: str, split: str = "dev", parallel: int = 36, revision: str = "", catalog: str = ""
) -> None:
    """Freeze a manifest and submit complete matched cohorts, with at most parallel jobs active."""
    if catalog:
        require_name(catalog)
        inventory = json.loads((ROOT / f"{catalog}.json").read_bytes())
        assert inventory["runtime"] == runtime()
        cohort = frozen_cases(split, inventory)
    else:
        cohort = cases(split)
    submit_batch(batch, policies.split(","), split, cohort, parallel, revision)


@app.command()
def demo(
    batch: str,
    family: str,
    seed: int = 17011,
    policy: str = "reviewkeep",
    interruption: str = "",
    implementation: str = "",
) -> None:
    """Run a single seeded sandbox task on HF and show only a redacted action timeline."""
    suites = {
        c.family: c.suite
        for split in (
            "mixed_test",
            "controls_test",
            "widgets_test",
            "pointer_test",
            "fresh_test",
            "layout_test",
            "target_test",
        )
        for c in cases(split)
        if c.suite in ("desk", "wob")
    }
    if implementation:
        suites = {
            c.family: c.suite
            for split in ("todo_test", "records_test", "scope_test")
            for c in cases(split)
            if c.suite == implementation
        }
    if not implementation and family in PAIRS + RELATED:
        suites[family] = "steady"
    if family not in suites:
        raise ValueError("Choose a supported browser task family")
    branches = {"desk": ("accepted", "dropped", "synced", "reverted"), "steady": LINKED}
    if interruption and interruption not in branches.get(suites[family], ()):
        raise ValueError("Choose an interruption supported by the selected task")
    if not 0 <= seed < 2**31:
        raise ValueError("Seed must be between 0 and 2147483647")
    case = Case(interruption or suites[family], family, seed, False)
    submit_batch(batch, [policy], "demo", [case], 1, "")
    (row,) = json.loads((ROOT / f"{batch}.json").read_bytes())
    print(" → ".join(row["operations"]))
    print("Application events", row["events"], "verified", row["passed"])


def submit_batch(batch: str, arms: list[str], split: str, cohort: list[Case], parallel: int, revision: str) -> None:
    require_name(batch)
    if (ROOT / f"{batch}_plan.json").exists() or (ROOT / f"{batch}.jsonl").exists():
        raise FileExistsError("Use a fresh batch")
    if revision and not re.fullmatch("[a-f0-9]{64}", revision):
        raise ValueError("Invalid source revision")
    if len(arms) != len(set(arms)) or parallel not in range(1, 121):
        raise ValueError("Distinct policies and 1 to 120 concurrent jobs required")
    allowed = {"guide", "upstream", *BROWSER_PROMPTS}
    if all(p.endswith("keep") for p in arms):
        if any(OPTIONS.get(p.removesuffix("keep")) != THINK for p in arms if p != "upstreamkeep"):
            raise ValueError("Browser keep policies require the low-effort model profile")
        allowed = {p + "keep" for p in ("upstream", *REASONING)}
    if not arms or not set(arms) <= allowed:
        raise ValueError("Unknown browser policy")
    private()
    if next(iter(hf.list_bucket_tree(BUCKET, prefix="browser/" + batch + "/", recursive=True)), None):
        raise FileExistsError("Use a fresh batch")
    rev = revision or upload()
    rt = runtime()
    indexed = list(enumerate(cohort))
    random.Random(42027).shuffle(indexed)
    trials = [
        dict(batch=batch, split=split, policy=p, case=asdict(case), index=i, runtime=rt, revision=rev)
        for i, case in indexed
        for p in (arms if i % 2 else arms[::-1])
    ]
    (ROOT / f"{batch}_plan.json").write_text(json.dumps(trials, indent=2) + "\n")
    execute(batch, trials, parallel)


def execute(batch: str, trials: list[dict], parallel: int) -> None:
    namespace = hf.whoami()["name"]
    lock, submissions = Lock(), Semaphore(10)
    with (ROOT / f"{batch}.jsonl").open("a") as stream:

        def submit(row: dict) -> str | None:
            with submissions:
                job = job_for(row)
            with lock:
                print(json.dumps(dict(row, job=job)), file=stream, flush=True)
                print(job, row["index"], row["policy"], flush=True)
            result = hf.wait_for_job(job, poll_interval=25, namespace=namespace)
            return None if result.status.stage == "COMPLETED" else job

        with ThreadPoolExecutor(parallel) as pool:
            if failed := [job for job in pool.map(submit, trials) if job]:
                raise RuntimeError(f"Check failed jobs {failed}")
    validate(batch)
    analyze(batch, ["traces", batch])


@app.command()
def resume(batch: str, parallel: int = 36) -> None:
    """Resume a stopped submission using only the original plan. Adopt any jobs submitted before interruption."""
    private()
    if parallel not in range(1, 121):
        raise ValueError("Choose 1 to 120 concurrent jobs")
    rows = manifest(batch)
    plan = json.loads((ROOT / f"{batch}_plan.json").read_bytes())
    submitted = {(r["index"], r["policy"]) for r in rows}
    pending = [r for r in plan if (r["index"], r["policy"]) not in submitted]
    known = {j.labels["name"]: j for j in hf.list_jobs(labels={"kwe_browser_batch": batch})}
    with (ROOT / f"{batch}.jsonl").open("a") as stream:
        for row in pending.copy():
            job = known.get(f"kwe-{batch}-{row['policy']}-{row['index']}")
            if job:
                assert job.environment["KWE_REV"] == row["revision"]
                assert json.loads(job.command[-1]) == row["case"]
                print(json.dumps(dict(row, job=job.id)), file=stream)
                pending.remove(row)
    finish([r["job"] for r in manifest(batch)])
    execute(batch, pending, parallel)


@app.command()
def retry(batch: str, job: str) -> None:
    """Replace one failed infrastructure job with no artifact. Keep its ID in the manifest."""
    private()
    rows = manifest(batch)
    (row,) = [r for r in rows if r["job"] == job]
    stage = hf.inspect_job(job_id=job).status.stage
    if stage != "ERROR" or row.get("failed_jobs"):
        raise ValueError("Only a first infrastructure failure is eligible")
    key = Case(**row["case"]).key
    prefix = f"browser/{batch}/{row['policy']}/{key}/"
    if next(iter(hf.list_bucket_tree(BUCKET, prefix=prefix, recursive=True)), None):
        raise FileExistsError(prefix)
    row["failed_jobs"] = [job]
    row["job"] = job_for(row)
    path = ROOT / f"{batch}.jsonl"
    temp = path.with_suffix(".tmp")
    temp.write_text("".join(json.dumps(r) + "\n" for r in rows))
    temp.replace(path)
    print(row["job"])


@app.command()
def replace_missing(batch: str) -> None:
    """Recover a completed batch with missing bucket writes, retaining all original evidence."""
    private()
    validate(batch)
    path = ROOT / f"{batch}.jsonl"
    rows = manifest(batch)
    original = ROOT / f"{batch}.json"
    partial = ROOT / f"{batch}_incomplete.json"
    report = json.loads((partial if partial.exists() else original).read_bytes())
    scored = {(r["key"], r["policy"]) for r in report}
    lost = [r for r in rows if (Case(**r["case"]).key, r["policy"]) not in scored]
    assert 0 < len(lost) == len(rows) - len(report)
    assert all(r["batch"] == batch for r in report)
    artifacts = {f"browser/{batch}/{r['policy']}/{Case(**r['case']).key}/trajectory.json.gz": r for r in lost}
    if not partial.exists():
        original.rename(partial)
        (ROOT / f"{batch}_run.json").rename(ROOT / f"{batch}_incomplete_run.json")
    # A worker can exit successfully even if the bucket mount never commits its file.
    present = {f.path for f in hf.get_bucket_paths_info(BUCKET, artifacts)}
    present.update(f.path for f in hf.list_bucket_tree(BUCKET, prefix=f"browser/{batch}/", recursive=True))
    for key, row in artifacts.items():
        if key in present or row.get("failed_jobs"):
            continue
        job = hf.inspect_job(job_id=row["job"])
        assert job.status.stage == "COMPLETED" and job.environment["KWE_REV"] == row["revision"]
        assert job.command[-4:-1] == [batch, row["split"], row["policy"]]
        assert json.loads(job.command[-1]) == row["case"]
        row["failed_jobs"] = [job.id]
        row["failure_reason"] = "completed_without_artifact"
        row["job"] = job_for(row)
        temp = path.with_suffix(".tmp")
        temp.write_text("".join(json.dumps(r) + "\n" for r in rows))
        temp.replace(path)
        print("Replacing missing artifact", job.id, row["job"], flush=True)
    finish([r["job"] for r in lost])
    analyze(batch, ["traces", batch])
    final = json.loads(original.read_bytes())
    assert len(final) == len(rows) and {r["sha256"] for r in report} <= {r["sha256"] for r in final}


@app.command()
def recheck(name: str, batches: str, shards: int = 16) -> None:
    """Reconstruct the browser state in fresh jobs from the archived agent's own replies."""
    require_name(name)
    private()
    path = ROOT / f"{name}.jsonl"
    if path.exists() or shards not in range(1, 65):
        raise ValueError("Choose a fresh name and 1 to 64 shards")
    (revision,) = {r["revision"] for b in batches.split(",") for r in manifest(b)}
    audit = upload()
    command = (
        BOOT
        + """echo "$AUDIT  /out/src/$AUDIT.zip" | sha256sum -c -
python -c 'import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extract("cloud/browser_recheck.py")' "/out/src/$AUDIT.zip"
python cloud/browser_recheck.py "$@"
"""
    )

    def submit(index: int) -> str:
        return hf.run_job(
            image=IMAGE,
            command=["bash", "-ec", command, "_", name, batches, str(index), str(shards)],
            env={"KWE_REV": revision, "RUNTIME": runtime(), "AUDIT": audit},
            name=f"kwe-recheck-{name}-{index}",
            flavor="cpu-basic",
            timeout="20m",
            volumes=[volume(True)],
        ).id

    with path.open("x") as stream, ThreadPoolExecutor(6) as pool:
        for i, job in enumerate(pool.map(submit, range(shards))):
            print(json.dumps(dict(job=job, index=i, revision=revision, audit=audit)), file=stream, flush=True)
    finish([r["job"] for r in manifest(name)])
    analyze(name, ["recheck", batches, str(shards)])


@app.command()
def resume_recheck(name: str, batches: str) -> None:
    """Reconstruct only failed audit shards with the original worker and checker, without sampling new replies."""
    private()
    rows = manifest(name)
    if (ROOT / f"{name}.json").exists():
        raise FileExistsError(name)
    (revision,) = {r["revision"] for b in batches.split(",") for r in manifest(b)}
    with ThreadPoolExecutor(8) as pool:
        jobs = list(pool.map(lambda row: hf.inspect_job(job_id=row["job"]), rows))
    for row, job in zip(rows, jobs, strict=True):
        assert job.command[-4:] == [name, batches, str(row["index"]), str(len(rows))]
        assert row["revision"] == job.environment["KWE_REV"] == revision
        assert row["audit"] == job.environment["AUDIT"] and runtime() == job.environment["RUNTIME"]
        if job.status.stage not in {"ERROR", "COMPLETED"}:
            raise RuntimeError(f"Unfinished recheck {job.id}")
    path = ROOT / f"{name}.jsonl"
    for row, job in zip(rows, jobs, strict=True):
        if job.status.stage == "ERROR":
            prefix = f"browser/checks/{name}/{row['index']}.json"
            if next(iter(hf.list_bucket_tree(BUCKET, prefix=prefix, recursive=True)), None):
                raise FileExistsError(prefix)
            row.setdefault("failed_jobs", []).append(row["job"])
            row["job"] = hf.run_job(
                image=IMAGE,
                command=job.command,
                env=job.environment,
                name=f"kwe-recheck-{name}-{row['index']}",
                flavor="cpu-basic",
                timeout="20m",
                volumes=[volume(True)],
            ).id
            temp = path.with_suffix(".tmp")
            temp.write_text("".join(json.dumps(r) + "\n" for r in rows))
            temp.replace(path)
            print("Rechecking shard", row["index"], row["job"], flush=True)
    finish([r["job"] for r in rows if r.get("failed_jobs")])
    analyze(name, ["recheck", batches, str(len(rows))])


@app.command()
def drift(name: str, audit: str) -> None:
    """Reapply divergent MiniWoB++ action sequences with and without model latency, without rescoring."""
    require_name(audit)
    (revision,) = {r["revision"] for r in manifest(audit)}
    analyze(name, ["drift", audit, revision])


@app.command()
def suggestions(name: str, batches: str) -> None:
    """Compare final autocomplete inputs with the original application's list of choices."""
    for batch in batches.split(","):
        require_name(batch)
    analyze(name, ["suggestions", batches])


@app.command()
def calendar(name: str, batches: str) -> None:
    """Check that the entire displayed event interval falls inside the requested window."""
    for batch in batches.split(","):
        require_name(batch)
    analyze(name, ["calendar", batches])


@app.command()
def forms(name: str, batches: str) -> None:
    """Audit the radio choice and all text fields against the user's actual instructions."""
    for batch in batches.split(","):
        require_name(batch)
    analyze(name, ["forms", batches])


@app.command()
def readback(name: str, batches: str, changes: str = "") -> None:
    """Audit visible saved values. With a recheck name, require evidence after the last change."""
    for batch in batches.split(","):
        require_name(batch)
    if changes:
        require_name(changes)
    analyze(name, ["readback", batches, changes] if changes else ["readback", batches])


@app.command()
def diagnose(name: str, batches: str, baseline: str) -> None:
    """Locate matched regressions and recurring failures in audited trials without new inference."""
    for batch in batches.split(","):
        require_name(batch)
    analyze(name, ["diagnose", batches, baseline])


@app.command()
def collect(batch: str) -> None:
    """Audit the private traces of a completed batch."""
    validate(batch)
    finish([r["job"] for r in manifest(batch)])
    analyze(batch, ["traces", batch])


@app.command()
def select(name: str, batches: str, candidates: str, catalog: str, baseline: str = "guide") -> None:
    """Choose one challenger using matched development episodes only."""
    analyze(name, ["select", batches, baseline, candidates, catalog])


@app.command()
def develop(prefix: str, template: Path, catalog: str, parallel: int = 36) -> None:
    """Run two development repeats from an experiment design, then freeze the HF selection."""
    require_name(prefix)
    require_name(catalog)
    if parallel not in range(1, 121):
        raise ValueError("Choose 1 to 120 concurrent jobs across both repeats")
    private()
    inventory = json.loads((ROOT / f"{catalog}.json").read_bytes())
    design = json.loads(template.read_bytes())
    split = design["split"]
    if (
        split not in ("fresh_test", "scope_test", "target_test", "linked_test", "filtered_test")
        or design["limits"] != inventory["limits"]
    ):
        raise ValueError("Choose a compatible 16K browser design and preflight inventory")
    assert design["runtime"] == runtime() == inventory["runtime"]
    assert {s: sum(c.suite == s for c in frozen_cases(split, inventory)) for s in design["tasks"]} == design["tasks"]
    design.update(
        catalog=catalog,
        catalog_digest=digest(inventory),
        revision=upload(),
        selection=prefix + "selection",
        development=[prefix + "dev1", prefix + "dev2"],
        batches=[prefix + "test1", prefix + "test2"],
    )
    with (ROOT / f"{prefix}design.json").open("x") as stream:
        print(json.dumps(design, indent=2), file=stream)
    candidates = ",".join(design["candidates"])
    baseline = design["baseline"]

    def screen(batch: str) -> None:
        run(
            batch,
            f"{baseline},{candidates}",
            split.replace("_test", "_dev"),
            max(1, parallel // 2),
            design["revision"],
            catalog,
        )

    with ThreadPoolExecutor(min(parallel, 2)) as pool:
        list(pool.map(screen, design["development"]))
    select(design["selection"], ",".join(design["development"]), candidates, catalog, baseline)
    freeze(prefix)


@app.command()
def freeze(prefix: str) -> None:
    """Bind the development choice to its design before launching any confirmation episodes."""
    require_name(prefix)
    design = json.loads((ROOT / f"{prefix}design.json").read_bytes())
    chosen = json.loads((ROOT / f"{prefix}selection.json").read_bytes())
    inventory = json.loads((ROOT / f"{design['catalog']}.json").read_bytes())
    split, arms = confirmation(chosen)
    assert chosen["catalog"] == design["catalog_digest"] == digest(inventory)
    assert chosen["runtime"] == design["runtime"] == inventory["runtime"]
    assert chosen["revision"] == design["revision"] and chosen["batches"] == design["development"]
    assert chosen["baseline"] == design["baseline"] and split == design["split"]
    assert set(chosen["scores"]) == {design["baseline"], *design["candidates"]}
    assert set(arms) == {*chosen["scores"], *design["references"]}
    assert not any((ROOT / f"{name}_plan.json").exists() for name in design["batches"])
    with (ROOT / f"{prefix}protocol.json").open("x") as stream:
        print(json.dumps(dict(design, policies=arms), indent=2), file=stream)
    print(arms)


@app.command()
def confirm(batch: str, selection: str, catalog: str, parallel: int = 40) -> None:
    """Keep the policies, all tasks and the model worker frozen."""
    require_name(selection)
    require_name(catalog)
    chosen = json.loads((ROOT / f"{selection}.json").read_bytes())
    inventory = json.loads((ROOT / f"{catalog}.json").read_bytes())
    split, policies = confirmation(chosen)
    assert chosen["catalog"] == digest(inventory)
    assert chosen["runtime"] == runtime() == inventory["runtime"]
    submit_batch(batch, policies, split, frozen_cases(split, inventory), parallel, chosen["revision"])


@app.command()
def compare(name: str, batches: str, selection: str, catalog: str) -> None:
    """Compute task-paired completion rates, uncertainty, costs and failure categories on HF."""
    analyze(name, ["compare", batches, catalog, selection])


@app.command()
def evaluate(prefix: str, parallel: int = 48, shards: int = 32, dry_run: bool = False) -> None:
    """Run a frozen pair once, reconstruct its browser actions and audit the outcomes on HF."""
    require_name(prefix)
    if parallel not in range(1, 121) or shards not in range(1, 65):
        raise ValueError("Choose 1 to 120 concurrent trials and 1 to 64 reconstruction shards")

    def read(name: str) -> dict:
        require_name(name)
        return json.loads((ROOT / f"{name}.json").read_bytes())

    protocol = read(prefix + "protocol")
    selection, catalog = protocol["selection"], protocol["catalog"]
    chosen, inventory = read(selection), read(catalog)
    split, policies = confirmation(chosen)
    if (
        protocol != read(prefix + "design") | {"policies": policies}
        or split != protocol["split"]
        or chosen["revision"] != protocol["revision"]
        or chosen["batches"] != protocol["development"]
        or chosen["catalog"] != digest(inventory)
        or chosen["catalog"] != protocol["catalog_digest"]
        or chosen["baseline"] != protocol["baseline"]
        or chosen["runtime"] != protocol["runtime"]
        or protocol["batches"] != [prefix + "test1", prefix + "test2"]
    ):
        raise ValueError("The selection or inventory no longer matches the frozen design")
    names = protocol["batches"]
    cases_to_run = frozen_cases(split, inventory)
    trials = len(names) * len(policies) * len(cases_to_run)
    print(f"{trials} HF trials. {len(cases_to_run)} starts × {len(policies)} policies × {len(names)} repeats.")
    if dry_run:
        return
    if any((ROOT / f"{batch}_plan.json").exists() for batch in names):
        raise FileExistsError("This comparison already started. Use resume or collect on the individual batches.")

    def repeat(batch: str) -> None:
        confirm(batch, selection, catalog, max(1, parallel // 2))

    with ThreadPoolExecutor(min(parallel, 2)) as pool:
        list(pool.map(repeat, names))
    batches = ",".join(names)
    compare(prefix + "comparison", batches, selection, catalog)
    diagnose(prefix + "diagnosis", batches, chosen["baseline"])
    check = prefix + "checked"
    recheck(check, batches, shards)
    if read(check)["divergent"]:
        drift(prefix + "drift", check)
    if any(case.suite != "wob" for case in cases_to_run):
        readback(prefix + "readback", batches)
        readback(prefix + "after", batches, check)
    families = {case.family for case in cases_to_run}
    if "form-sequence-2" in families:
        forms(prefix + "forms", batches)
    if "daily-calendar" in families:
        calendar(prefix + "calendar", batches)
    if families & {"use-autocomplete", "use-autocomplete-nodelay"}:
        suggestions(prefix + "suggestions", batches)


if __name__ == "__main__":
    app()
