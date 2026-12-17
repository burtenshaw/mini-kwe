"""Private WebArena-Verified services and versioned evaluator on HF Jobs."""

import hashlib
import json
import random
import secrets
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from threading import Lock

import httpx
import huggingface_hub as hf
import typer
from browser_jobs import BOOT, IMAGE, private, runtime, volume, wait
from knob_report import interval
from launch import BUCKET, upload

app = typer.Typer()
ROOT = Path("results/arena")
VERSION = "1.2.3"
BUILD = """set -eu
cd /tmp
python -m pip install --disable-pip-version-check -q -t evaluator webarena-verified==$VERSION
PYTHONPATH=/tmp/evaluator python - <<'PYBUILD'
import hashlib, json
from pathlib import Path
from webarena_verified import WebArenaVerified
wa = WebArenaVerified()
assert len(wa.get_tasks()) == 812
for name in ['webarena-verified', 'subsets/webarena-verified-hard']:
    data = (Path('evaluator/webarena_verified/assets/dataset') / (name + '.json')).read_bytes()
    print("Asset", name, hashlib.sha256(data).hexdigest())
PYBUILD
python -m pip freeze --path evaluator > wheels.txt
tar czf eval.tgz evaluator wheels.txt
digest=$(sha256sum eval.tgz | cut -d' ' -f1)
mkdir -p /out/arena/runtime
cp eval.tgz "/out/arena/runtime/$digest.tgz"
echo "Digest $digest"
"""


@app.command()
def build() -> None:
    """Pin the grader and task data separately from the inference environment."""
    private()
    job = hf.run_job(
        image=IMAGE,
        command=["bash", "-ec", BUILD],
        env={"VERSION": VERSION},
        name="kwe-arena-build",
        timeout="12m",
        flavor="cpu-basic",
        volumes=[volume(True)],
    )
    lines = wait(job.id)
    (digest,) = [line.split()[1] for line in lines if line.startswith("Digest ")]
    assets = {line.split()[1]: line.split()[2] for line in lines if line.startswith("Asset ")}
    data = dict(job=job.id, version=VERSION, evaluator=digest, assets=assets, chromium=runtime(), image=IMAGE)
    ROOT.mkdir(exist_ok=True, parents=True)
    (ROOT / "runtime.json").write_text(json.dumps(data, indent=2) + "\n")


GRADE_BOOT = """
cp "/out/arena/runtime/$EVALUATOR.tgz" eval.tgz
echo "$EVALUATOR  eval.tgz" | sha256sum -c -
tar xzf eval.tgz
"""


def environment(revision: str) -> dict:
    data = json.loads((ROOT / "runtime.json").read_bytes())
    assert data["image"] == IMAGE and data["chromium"] == runtime() and data["version"] == VERSION
    return {"RUNTIME": runtime(), "EVALUATOR": data["evaluator"], "KWE_REV": revision}


@app.command()
def catalog() -> None:
    """Reserve official Hard tasks and create fixed development splits on HF."""
    private()
    path = ROOT / "catalog.json"
    if path.exists():
        raise FileExistsError(path)
    revision = upload()
    remote = f"arena/catalog/{revision}.json"
    command = (
        BOOT
        + GRADE_BOOT
        + """
mkdir -p /out/arena/catalog
PYTHONPATH=/tmp/evaluator python cloud/arena_eval.py split "/out/$1"
"""
    )
    job = hf.run_job(
        image=IMAGE,
        command=["bash", "-ec", command, "_", remote],
        env=environment(revision),
        name="kwe-arena-catalog",
        timeout="8m",
        flavor="cpu-basic",
        volumes=[volume(True)],
    )
    wait(job.id)
    hf.download_bucket_files(BUCKET, [(remote, path)], raise_on_missing_files=True)
    (ROOT / "catalog_run.json").write_text(json.dumps(dict(job=job.id, revision=revision), indent=2) + "\n")


MEDIA = (
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json",
)


@app.command()
def services(tag: str = "latest") -> None:
    """Pin each published site image by digest with the entrypoint its application Job runs."""
    path = ROOT / "services.json"
    if path.exists():
        raise FileExistsError(path)
    pinned = {}
    with httpx.Client(follow_redirects=True, timeout=60) as client:
        for site in ("shopping_admin", "shopping", "reddit", "gitlab"):
            repo = "am1n3e/webarena-verified-" + site
            scope = dict(service="registry.docker.io", scope=f"repository:{repo}:pull")
            token = client.get("https://auth.docker.io/token", params=scope).raise_for_status().json()["token"]
            headers = {"Authorization": "Bearer " + token, "Accept": ",".join(MEDIA)}
            url = "https://registry-1.docker.io/v2/" + repo
            reply = client.get(f"{url}/manifests/{tag}", headers=headers).raise_for_status()
            if "manifests" in (manifest := reply.json()):
                amd64 = next(m["digest"] for m in manifest["manifests"] if m["platform"]["architecture"] == "amd64")
                reply = client.get(f"{url}/manifests/{amd64}", headers=headers).raise_for_status()
            blob = client.get(f"{url}/blobs/{reply.json()['config']['digest']}", headers=headers).raise_for_status()
            config = blob.json()["config"]
            ref = f"{repo}@{reply.headers['docker-content-digest']}"
            pinned[site] = dict(ref=ref, entry=config["Entrypoint"] + (config.get("Cmd") or []))
    path.write_text(json.dumps(pinned, indent=2) + "\n")


SITES = "shopping_admin,shopping,reddit"
# Magento images set their public base URL in the background. Like the official harness, wait for init.
# Postmill's init needs a base URL the HTTP API cannot pass. There it only renames the site.
READY = """
url="http://${HF_NETWORK_GROUP_PREFIX}app:8877"
for i in $(seq 1 90); do
    if curl --silent --fail --max-time 10 "$url/status" > status.json &&
       python -c 'import json,sys;sys.exit(not json.load(open("status.json"))["success"])'; then
        [ "$SITE" = reddit ] || curl --silent --show-error --fail --max-time 900 -X POST "$url/init" > init.json
        echo "Application ready"
        exec python -u cloud/arena_trial.py "$@"
    fi
    sleep 3
done
echo "Application startup timed out" >&2
exit 2
"""
LOCK = Lock()


def read(name: str) -> dict | list:
    return json.loads((ROOT / (name + ".json")).read_bytes())


def fingerprint(data: object) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def emit(name: str, data: object) -> None:
    with (ROOT / (name + ".json")).open("x") as stream:
        print(json.dumps(data, indent=2), file=stream)


def record(batch: str, item: dict) -> None:
    with LOCK, (ROOT / (batch + ".jsonl")).open("a") as out:
        print(json.dumps(item), file=out, flush=True)
        print(item["id"], item["policy"], item["phase"], item.get("worker", item.get("service")), flush=True)


def manifest(batch: str) -> list[dict]:
    path = ROOT / (batch + ".jsonl")
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def tasks(split: str, sites: str, ids: str) -> list[dict]:
    catalog = read("catalog")
    chosen = [task for site in sites.split(",") for task in catalog[site][split]]
    if ids:
        wanted = list(map(int, ids.split(",")))
        chosen = [t for t in chosen if t["id"] in wanted]
        if len(chosen) != len(wanted):
            raise ValueError("Each requested task must occur once in the chosen split")
    if len({t["id"] for t in chosen}) != len(chosen) or not chosen:
        raise ValueError("Select distinct, nonempty sites")
    return chosen


def pair(batch: str, plan: dict, meta: dict) -> None:
    site = plan["services"][meta["site"]]
    group = "kwe-wa-" + secrets.token_hex(10)
    labels = {"kwe_arena": batch, "site": meta["site"], "arm": meta["policy"], "task": str(meta["id"])}
    server = hf.run_job(
        image=site["ref"],
        command=["/bin/sh", "-ec", 'exec "$@"', "_", *site["entry"]],
        network_group=group,
        network_aliases=["app"],
        name=f"kwe-host-{batch}-{meta['id']}",
        flavor="cpu-basic",
        labels=labels,
        timeout="36m",
    )
    job = dict(**meta, network=group, service=server.id)
    record(batch, dict(**job, phase="created"))
    try:
        until = time.monotonic() + 1200
        while time.monotonic() < until:
            state = hf.inspect_job(job_id=server.id).status.stage
            if state == "RUNNING":
                break
            if state in ("CANCELED", "COMPLETED", "ERROR", "DELETED"):
                record(batch, dict(**job, phase="host_error", state=state))
                return
            time.sleep(8)
        else:
            record(batch, dict(**job, phase="host_timeout"))
            return
        worker = hf.run_job(
            image=IMAGE,
            command=["bash", "-ec", BOOT + GRADE_BOOT + READY, "_", batch, meta["policy"], str(meta["id"])],
            env=dict(plan["environment"], SITE=meta["site"]),
            secrets={"HF_TOKEN": hf.get_token()},
            name=f"kwe-solve-{batch}-{meta['id']}",
            labels=labels,
            flavor="cpu-basic",
            network_group=group,
            timeout="30m",
            volumes=[volume(True)],
        )
        job["worker"] = worker.id
        record(batch, dict(**job, phase="started"))
        result = hf.wait_for_job(worker.id, poll_interval=9)
        record(batch, dict(**job, phase="finished", state=result.status.stage))
    finally:
        if hf.inspect_job(job_id=server.id).status.stage in ("RUNNING", "SCHEDULING", "PENDING"):
            hf.cancel_job(job_id=server.id)


def execute(batch: str, plan: dict, parallel: int, trials: list[dict]) -> None:
    if parallel not in range(1, 65):
        raise ValueError("Choose 1 to 64 concurrent app/browser pairs")

    def attempt(row: dict) -> None:
        try:
            pair(batch, plan, row)
        except Exception as error:  # Keep the other pairs running. Resume replaces only unrecorded episodes.
            record(batch, dict(**row, phase="launch_error", error=repr(error)[:300]))

    with ThreadPoolExecutor(parallel) as pool:
        list(pool.map(attempt, trials))
    collect(batch)


def valid_name(batch: str) -> None:
    if not batch.isalnum() or len(batch) > 30:
        raise ValueError("Choose a short alphanumeric batch name")


@app.command()
def run(
    batch: str,
    split: str,
    policies: str = "reviewkeep",
    sites: str = SITES,
    ids: str = "",
    parallel: int = 12,
    revision: str = "",
    dry_run: bool = False,
) -> None:
    """Pair each trial with its own disposable private application."""
    valid_name(batch)
    arms = policies.split(",")
    if not all(p.isalnum() and p.endswith("keep") for p in arms) or len(arms) != len(set(arms)):
        raise ValueError("Use distinct 16K profiles")
    examples = tasks(split, sites, ids)
    rng = random.Random(batch)
    rng.shuffle(examples)
    trials = [dict(id=t["id"], site=t["site"], policy=p) for t in examples for p in rng.sample(arms, len(arms))]
    print(f"{len(examples)} tasks x {len(arms)} policies = {len(trials)} private application pairs", flush=True)
    if dry_run:
        return
    private()
    if manifest(batch) or next(iter(hf.list_bucket_tree(BUCKET, prefix=f"arena/trials/{batch}/")), None):
        raise FileExistsError(batch)
    plan = dict(
        batch=batch,
        split=split,
        profiles=arms,
        trials=trials,
        catalog=fingerprint(read("catalog")),
        services={s: read("services")[s] for s in sites.split(",")},
        environment=environment(revision or upload()),
    )
    emit(batch + "_plan", plan)
    execute(batch, plan, parallel, trials)


@app.command()
def resume(batch: str, parallel: int = 12) -> None:
    """Replace pairs without a recorded episode once. A saved trace is never rerun."""
    valid_name(batch)
    private()
    plan = read(batch + "_plan")
    rows = manifest(batch)
    done = {(r["id"], r["policy"]) for r in rows if r["phase"] == "finished" and r["state"] == "COMPLETED"}
    todo = [t for t in plan["trials"] if (t["id"], t["policy"]) not in done]
    files = {f.path for f in hf.list_bucket_tree(BUCKET, prefix=f"arena/trials/{batch}/", recursive=True)}
    if saved := [t for t in todo if f"arena/trials/{batch}/{t['policy']}/{t['id']}/trace.json.gz" in files]:
        raise RuntimeError(f"Recorded episodes without a completed worker: {saved}")
    created = [(r["id"], r["policy"]) for r in rows if r["phase"] == "created"]
    if repeated := [t for t in todo if created.count((t["id"], t["policy"])) > 1]:
        raise RuntimeError(f"Already replaced once: {repeated}")
    print(len(todo), "of", len(plan["trials"]), "pairs to replace", flush=True)
    execute(batch, plan, parallel, todo)


@app.command()
def collect(batch: str) -> None:
    """Download only score summaries and require every planned arm/task pair."""
    valid_name(batch)
    private()
    plan = read(batch + "_plan")
    keyed = {(r["id"], r["policy"]): r for r in manifest(batch)}
    ok = [r for r in keyed.values() if r["phase"] == "finished" and r["state"] == "COMPLETED"]
    if len(ok) != len(plan["trials"]):
        raise RuntimeError(f"{len(ok)}/{len(plan['trials'])} workers completed. Inspect manifest for failed jobs.")
    with TemporaryDirectory() as work:
        paths = [
            (f"arena/trials/{batch}/{r['policy']}/{r['id']}/summary.json", Path(work) / f"{i}.json")
            for i, r in enumerate(ok)
        ]
        hf.download_bucket_files(BUCKET, paths, raise_on_missing_files=True)
        scores = [json.loads(p.read_bytes()) for _, p in paths]
    for row, job in zip(scores, ok, strict=True):
        assert all(row[k] == job[k] for k in ("id", "policy", "site"))
        assert row["batch"] == batch and row["revision"] == plan["environment"]["KWE_REV"]
        assert row["evaluator"] == plan["environment"]["EVALUATOR"]
    assert {(t["id"], t["policy"]) for t in plan["trials"]} == set(keyed)
    emit(batch, sorted(scores, key=lambda x: (x["policy"], x["id"])))
    for p in plan["profiles"]:
        rows = [r for r in scores if r["policy"] == p]
        print(p, sum(r["verdict"]["passed"] for r in rows), "of", len(rows), "cost", sum(r["cost"] for r in rows))


@app.command()
def compare(
    name: str, batches: str, baseline: str = "reviewkeep", policies: str = "", exclude: str = "", only: str = ""
) -> None:
    """Pair arms by task, average repeats within a task, then bootstrap tasks against the baseline arm."""
    plans = [read(b + "_plan") for b in batches.split(",")]
    if len({p["environment"]["EVALUATOR"] for p in plans}) != 1 or len({p["catalog"] for p in plans}) != 1:
        raise ValueError("Compare batches with one evaluator and catalog")
    skip = {int(i) for i in exclude.split(",") if i}
    keep = {int(i) for i in only.split(",") if i}
    rows = [
        r
        for b in batches.split(",")
        for r in read(b)
        if (not policies or r["policy"] in policies.split(","))
        and r["id"] not in skip
        and (not keep or r["id"] in keep)
    ]
    by = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by[r["policy"]][r["id"]].append(r)
    tasks = sorted(set.intersection(*(set(t) for t in by.values())))
    site = {r["id"]: r["site"] for r in rows}
    score = {p: {t: mean(r["verdict"]["passed"] for r in runs[t]) for t in tasks} for p, runs in by.items()}
    report = dict(batches=batches.split(","), revisions=sorted({p["environment"]["KWE_REV"] for p in plans}))
    report.update(excluded=sorted(skip), only=sorted(keep))
    report.update(tasks=len(tasks), baseline=baseline, policies={})
    for policy, runs in sorted(by.items()):
        trials = [r for t in tasks for r in runs[t]]
        diffs = [score[policy][t] - score[baseline][t] for t in tasks]
        report["policies"][policy] = dict(
            passed=sum(r["verdict"]["passed"] for r in trials),
            trials=len(trials),
            rate=mean(score[policy].values()),
            sites={s: sum(score[policy][t] for t in tasks if site[t] == s) for s in sorted(set(site.values()))},
            unfinished=sum(r["status"] != "done" for r in trials),
            scorer_errors=sum(r["verdict"]["status"] == "error" for r in trials),
            failed_checks=Counter(
                a for r in trials for c in r["verdict"]["checks"] for a, state in c["assertions"] if state != "success"
            ),
            actions=mean(r["actions"] for r in trials),
            cost=sum(r["cost"] for r in trials),
            difference=mean(diffs),
            interval=interval(diffs),
            wins=[t for t in tasks if score[policy][t] > score[baseline][t]],
            losses=[t for t in tasks if score[policy][t] < score[baseline][t]],
        )
    report["sites"] = {s: sum(site[t] == s for t in tasks) for s in sorted(set(site.values()))}
    emit(name, report)
    for policy, row in report["policies"].items():
        print(policy, f"{row['passed']}/{row['trials']}", f"{row['difference']:+.3f}", row["interval"], row["sites"])


@app.command()
def exposure(name: str, batches: str, baseline: str = "upstreamkeep") -> None:
    """Post hoc: compare separately on tasks whose intent template appeared in the baseline or develop splits."""
    catalog = read("catalog")
    template = {t["id"]: t["template"] for site in catalog.values() for split in site.values() for t in split}
    seen = {t["template"] for site in catalog.values() for split in ("baseline", "develop") for t in site[split]}
    ids = sorted({r["id"] for b in batches.split(",") for r in read(b)})
    for label, group in (
        ("seen", [i for i in ids if template[i] in seen]),
        ("unseen", [i for i in ids if template[i] not in seen]),
    ):
        print(label, len(group), "tasks")
        compare(name + label, batches, baseline, only=",".join(map(str, group)))


if __name__ == "__main__":
    app()
