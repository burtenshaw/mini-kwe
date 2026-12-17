"""Recompute the browser reports from redacted exports without the private browser trajectories."""

import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

from browser_metrics import check_cohort, compare, confirmation, diagnosis, digest, select, stratified, summarize
from browser_profile import CONTROLLERS, overlay

if __name__ == "__main__" and sys.argv[1] != "--worker":
    import huggingface_hub as hf
    from browser_jobs import private, volume, wait
    from launch import BUCKET

ROOT = Path("results")
REGISTERED = ("fresh_test", "scope_test", "target_test", "linked_test", "filtered_test")


def load(name: str) -> dict | list:
    return json.loads((ROOT / f"{name}.json").read_bytes())


def sensitivity(prefix: str, protocol: dict, groups: list[list[dict]], retried: set[str]) -> dict:
    rows = {r["sha256"]: r for group in groups for r in group}
    assert len(rows) == sum(map(len, groups))
    stricter = set()
    for tag, families, condition in (
        ("forms", {"form-sequence-2"}, "matches"),
        ("suggestions", {"use-autocomplete", "use-autocomplete-nodelay"}, "listed"),
        ("calendar", {"daily-calendar"}, "matches"),
    ):
        subset = {sha for sha, r in rows.items() if r["family"] in families}
        if not subset:
            continue
        name = "browsersuggestions" if tag == "suggestions" and prefix in ("b5", "b7") else prefix + tag
        if tag == "calendar" and not any(rows[sha]["passed"] for sha in subset):
            continue
        report = load(name)
        assert set(protocol["batches"]) <= set(report["batches"])
        checked = [x for x in report[tag] if x["sha256"] in rows]
        assert len(checked) == len(subset) and {x["sha256"] for x in checked} == subset
        for item in checked:
            sha = item["sha256"]
            assert all(item[k] == rows[sha][k] for k in ("passed", "policy"))
            if item["passed"] and not item[condition]:
                stricter.add(sha)

    results = {}
    for policy in protocol["policies"]:
        sample = {sha for sha, r in rows.items() if r["policy"] == policy}
        passed = {sha for sha in sample if rows[sha]["passed"]}
        results[policy] = dict(
            trials=len(sample),
            original_verified=len(passed - retried),
            original_missing=len(sample & retried),
            strict_completed=len(passed - stricter),
            strict_exclusions=sorted(passed & stricter),
        )
    candidate = results[protocol["policies"][1]]
    for arm in results.values():
        delta = candidate["original_verified"] - arm["original_verified"]
        arm["pooled_delta_bounds"] = (
            [
                (delta - arm["original_missing"]) / arm["trials"],
                (delta + candidate["original_missing"]) / arm["trials"],
            ]
            if arm is not candidate
            else [0.0, 0.0]
        )
    return results


def verify_profile(protocol: dict, fixtures: dict) -> None:
    source = protocol["source"]
    original = load(source + "protocol")
    assert protocol["policies"] == ["upstreamkeep", *(p + "keep" for p in CONTROLLERS[source])]
    for k in ("catalog", "split", "tasks", "runtime", "model", "reasoning_effort", "endpoints", "application"):
        assert protocol[k] == original[k]
    assert protocol["original"] == original["revision"] and protocol["catalog_digest"] == digest(fixtures)
    assert protocol["limits"] == dict(original["limits"], tokens=16384)
    assert [protocol[k] for k in ("temperature", "top_p", "top_k", "keep")] == [1, 0.95, 20, True]
    if Path("/out/src").is_dir():

        def archive(revision: str) -> bytes:
            blob = (Path("/out/src") / (revision + ".zip")).read_bytes()
            assert hashlib.sha256(blob).hexdigest() == revision
            return blob

        expected, changes = overlay(archive(protocol["original"]))
        assert changes == protocol["changed_files"]
        with (
            zipfile.ZipFile(io.BytesIO(expected)) as a,
            zipfile.ZipFile(io.BytesIO(archive(protocol["revision"]))) as b,
        ):
            assert a.namelist() == b.namelist()
            assert all(a.read(k) == b.read(k) for k in a.namelist())


def check_readback(report: dict, groups: list[list[dict]]) -> None:
    saved = [r for g in groups for r in g if r["passed"] and r["suite"] not in ("wob", "draft")]
    assert set(report["counts"]) == {r["policy"] for r in saved}
    for policy, suites in report["counts"].items():
        assert set(suites) == {r["suite"] for r in saved if r["policy"] == policy}
        for suite, summary in suites.items():
            rows = [r for r in saved if r["policy"] == policy and r["suite"] == suite]
            missing = set(summary["missing"])
            assert missing <= {r["sha256"] for r in rows}
            assert len(rows) == summary["verified"] == summary["observed"] + len(missing)
            assert 0 <= summary["revisited"] <= summary["observed"]
            if "unrevisited" in summary:
                unseen = set(summary["unrevisited"])
                assert missing <= unseen <= {r["sha256"] for r in rows}
                assert summary["revisited"] + len(unseen) == len(rows)
            assert 0 <= summary["last_page"] <= summary["observed"]
            assert summary["observed_and_done"] == sum(
                r["status"] == "done" and r["sha256"] not in missing for r in rows
            )


def strict_comparison(groups: list[list[dict]], stats: dict, candidate: str) -> dict:
    indexed = {
        p: {
            (r["batch"], r["key"]): dict(r, passed=r["passed"] and r["sha256"] not in s["strict_exclusions"])
            for g in groups
            for r in g
            if r["policy"] == p
        }
        for p, s in stats.items()
    }
    return {
        p: stratified([(r, indexed[candidate][k]) for k, r in sorted(rows.items())])
        for p, rows in indexed.items()
        if p != candidate
    }


def verify(prefix: str) -> dict:
    protocol = load(prefix + "protocol")
    retest = prefix.startswith("bk")
    fixtures = load(protocol["catalog"])
    job_ids, hashes, trials = set(), set(), []
    retried = set()
    if retest:
        assert protocol["source"] == "b" + prefix[2:]
        verify_profile(protocol, fixtures)
    else:
        choice = load(prefix + "selection")
        assert choice["catalog"] == digest(fixtures)
        assert protocol["revision"] == choice["revision"] and protocol["runtime"] == fixtures["runtime"]
        assert protocol["policies"][:2] == [choice["baseline"], choice["challenger"]]
        assert confirmation(choice) == (protocol["split"], protocol["policies"])
    assert protocol["trials_per_task_per_policy"] == len(protocol["batches"])
    assert fixtures["runtime"] == load("browser_runtime")["runtime"]
    expected = {k: v for k, v in fixtures["entries"].items() if v["split"] == protocol["split"]}
    assert {s: sum(r["suite"] == s for r in expected.values()) for s in protocol["tasks"]} == protocol["tasks"]
    assert sum(protocol["tasks"].values()) == len(expected)
    if not retest:
        dev = [load(name) for name in choice["batches"]]
        if protocol["split"] in REGISTERED:
            assert load(prefix + "design") | {"policies": protocol["policies"]} == protocol
            assert protocol["development"] == choice["batches"]
            assert set(choice["scores"]) == {protocol["baseline"], *protocol["candidates"]}
            assert protocol["catalog_digest"] == choice["catalog"]
        candidates = ",".join(p for p in choice["scores"] if p != choice["baseline"])
        rebuilt = select(dev, choice["baseline"], candidates, fixtures)
        for k in ("batches", "catalog", "runtime", "revision", "baseline", "challenger", "best"):
            assert rebuilt[k] == choice[k]
        for policy, scores in choice["scores"].items():
            assert all(rebuilt["scores"][policy][k] == v for k, v in scores.items())
    groups = [load(name) for name in protocol["batches"]]
    check_cohort(groups, protocol["policies"], fixtures, protocol["split"])
    assert groups[0][0]["revision"] == protocol["revision"]
    baseline, candidate, *others = protocol["policies"]
    report = compare(groups, baseline, candidate)
    if retest:
        report["alternatives"] = {p: compare(groups, baseline, p) for p in others}
        if others:
            report["controllers"] = compare(groups, others[0], candidate)
        prior = load(protocol["source"] + "protocol")
        combined = [load(name) + group for name, group in zip(prior["batches"], groups, strict=True)]
        report["settings_effect"] = {p: compare(combined, p.removesuffix("keep"), p) for p in protocol["policies"]}
    else:
        if "guide" in protocol["policies"][2:]:
            report["original"] = compare(groups, "guide", choice["challenger"])
        if "journal" in protocol["policies"][2:]:
            report["previous"] = compare(groups, "journal", choice["challenger"])
        if protocol["split"] == "sync_test":
            report["reasoning"] = compare(groups, "dialog", "retain")
            report["alternatives"] = {p: compare(groups, "operator", p) for p in protocol["policies"][2:]}
        if protocol["split"] == "widgets_test":
            report["reasoning"] = compare(groups, "conversation", "continuity")
            report["operator"] = compare(groups, "operator", choice["challenger"])
            report["alternatives"] = {
                p: compare(groups, choice["baseline"], p) for p in protocol["policies"][2:] if p != "operator"
            }
        if protocol["split"] == "intent_test":
            report["alternatives"] = {p: compare(groups, choice["baseline"], p) for p in protocol["policies"][2:]}
        if protocol["split"] == "cross_test":
            report["upstream"] = compare(groups, "upstream", choice["challenger"])
            assert protocol["application"] == load("todo_runtime")
        if protocol["split"] == "fresh_test":
            assert protocol["application"] == load("todo_runtime")
            assert protocol["limits"] == fixtures["limits"]
            assert [protocol[k] for k in ("temperature", "top_p", "top_k", "keep")] == [1, 0.95, 20, True]
            report["upstream"] = compare(groups, "upstreamkeep", candidate)
            report["incumbent"] = compare(groups, "upstreamkeep", baseline)
            report["visual"] = compare(groups, "layoutkeep", "reviewkeep")
        if protocol["split"] in ("scope_test", "filtered_test"):
            assert protocol["application"] == load("todo_runtime")
            assert protocol["limits"] == fixtures["limits"]
            assert [protocol[k] for k in ("temperature", "top_p", "top_k", "keep")] == [1, 0.95, 20, True]
            report["upstream"] = compare(groups, "upstreamkeep", candidate)
            if protocol["split"] == "scope_test":
                report["preview"] = compare(groups, "tabularkeep", "scopekeep")
            else:
                report["table"] = compare(groups, "tabularkeep", candidate)
        if protocol["split"] == "target_test":
            assert protocol["limits"] == fixtures["limits"]
            assert [protocol[k] for k in ("temperature", "top_p", "top_k", "keep")] == [1, 0.95, 20, True]
            report["upstream"] = compare(groups, "upstreamkeep", candidate)
            report["observation"] = compare(groups, "stablekeep", "geometrykeep")
        if protocol["split"] == "linked_test":
            assert protocol["limits"] == fixtures["limits"]
            assert [protocol[k] for k in ("temperature", "top_p", "top_k", "keep")] == [1, 0.95, 20, True]
            report["upstream"] = compare(groups, "upstreamkeep", candidate)
            report["checks"] = compare(groups, "inspectkeep", "crosscheckkeep")
        if protocol["split"] == "pointer_test":
            report["memory"] = compare(groups, "point", "pointmemory")
        if protocol["split"] == "layout_test":
            report["instructions"] = compare(groups, "layout", "spatial")
        if protocol["split"] == "records_test":
            report["guard"] = compare(groups, "rows", "guarded")
            report["upstream"] = compare(groups, "upstream", choice["challenger"])
            assert protocol["application"] == load("todo_runtime")
        if protocol["split"] == "todo_test":
            report["operator"] = compare(groups, "operator", choice["challenger"])
            report["upstream"] = compare(groups, "upstream", choice["challenger"])
            assert protocol["application"] == load("todo_runtime")
    report.update(batches=protocol["batches"], revision=protocol["revision"], catalog=digest(fixtures))
    assert report == load(prefix + "comparison")
    if protocol["split"] in REGISTERED:
        assert digest(diagnosis(groups, baseline)) == digest(load(prefix + "diagnosis"))

    for plan_path in sorted(ROOT.glob(f"{prefix}*_plan.json")):
        name = plan_path.stem.removesuffix("_plan")
        manifest = [json.loads(line) for line in (ROOT / f"{name}.jsonl").read_text().splitlines()]
        plan = load(name + "_plan")
        rows = load(name)
        assert len(rows) == len(manifest) == len(plan)
        assert sorted(digest(x) for x in plan) == sorted(digest({k: job[k] for k in plan[0]}) for job in manifest)
        lookup = {(r["key"], r["policy"]): r for r in rows}
        missing = {j["job"] for j in manifest if j.get("failure_reason") == "completed_without_artifact"}
        if missing:
            earlier = load(name + "_incomplete")
            assert len(earlier) + len(missing) == len(rows)
            assert all(lookup[r["key"], r["policy"]] == r for r in earlier)
            assert {r["sha256"] for r in earlier} == {
                lookup[f"{j['case']['suite']}-{j['case']['family']}-{j['case']['seed']}", j["policy"]]["sha256"]
                for j in manifest
                if j["job"] not in missing
            }
        assert len(lookup) == len(rows)
        for job in manifest:
            case = job["case"]
            key = f"{case['suite']}-{case['family']}-{case['seed']}"
            row = lookup.pop((key, job["policy"]))
            assert row["batch"] == name == job["batch"]
            assert all(row[k] == job[k] for k in ("split", "revision", "runtime"))
            assert all(row[k] == v for k, v in case.items())
            if row["split"] != "demo":
                assert all(row[k] == v for k, v in fixtures["entries"][key].items())
            assert row["sha256"] not in hashes and re.fullmatch("[a-f0-9]{64}", row["sha256"])
            hashes.add(row["sha256"])
            assert 0 < row["calls"] <= fixtures["limits"]["calls"] and len(row["operations"]) <= 24
            assert row["operations"] or row["policy"].removesuffix("keep") == "upstream"
            if retest or protocol["split"] in REGISTERED:
                if retest or name in protocol["batches"]:
                    assert row["revision"] == protocol["revision"]
                assert row["counts"]["profile_calls"] == row["calls"]
                assert 0 <= row["counts"]["with_reasoning"] < row["calls"]
            if row["suite"] == "wob":
                assert row["passed"] == (row["terminal"] and row["raw_reward"] == 1)
            else:
                assert row["passed"] == all(row["checks"].values())
                if row["passed"]:
                    assert not row["collateral"]
                    assert (row["changed"] == 0) == (row["suite"] == "draft")
                    assert row["suite"] != "draft" or "post" not in row["events"]
            if job.get("failed_jobs"):
                assert len(job["failed_jobs"]) == 1
                retried.add(row["sha256"])
            for job_id in [job["job"], *job.get("failed_jobs", [])]:
                assert re.fullmatch("[a-f0-9]{24}", job_id) and job_id not in job_ids
                job_ids.add(job_id)
            trials.append(row)
        assert not lookup
    checks = load(prefix + "checked")
    assert checks["batches"] == protocol["batches"] and checks["checked"] == sum(map(len, groups))
    paced = None
    if checks["divergent"]:
        drift = load(prefix + "drift")
        assert drift["audit"] == prefix + "checked"
        assert {r["sha256"] for r in checks["divergent"]} == {r["sha256"] for r in drift["rows"]}
        assert len(checks["divergent"]) == len(drift["rows"])
        paced = dict(
            identical=sum(not row["paced"]["differences"] for row in drift["rows"]),
            same_verdict=sum(row["paced"]["same_verdict"] for row in drift["rows"]),
        )
    readback = after = None
    if set(protocol["tasks"]) - {"wob"}:
        readback = load(prefix + "readback")
        assert readback["batches"] == protocol["batches"]
        check_readback(readback, groups)
    if protocol["split"] in ("fresh_test", "scope_test", "linked_test", "filtered_test") or prefix == "bk14":
        after = load(prefix + "after")
        timeline = load(after["changes"])
        assert after["batches"] == timeline["batches"] == protocol["batches"]
        check_readback(after, groups)
        for r in (r for g in groups for r in g if r["passed"] and r["suite"] not in ("wob", "draft")):
            assert 0 < timeline["last_change"][r["sha256"]] <= len(r["operations"])
        for p, suites in after["counts"].items():
            for s, summary in suites.items():
                assert set(readback["counts"][p][s]["missing"]) <= set(summary["missing"])
    fresh, early_done = {}, {}
    if protocol["split"] == "linked_test":
        unseen = {sha for arm in after["counts"].values() for suite in arm.values() for sha in suite["unrevisited"]}
        observed = [[dict(r, passed=r["passed"] and r["sha256"] not in unseen) for r in g] for g in groups]
        for arm in protocol["policies"]:
            if arm != candidate:
                fresh[arm] = compare(observed, arm, candidate)["mean"]
        # Post hoc ceiling on the effect of closing the browser before making an edit.
        early = {
            r["sha256"]
            for group in groups
            for r in group
            if r["policy"] == "upstreamkeep"
            and not r["passed"]
            and not r["changed"]
            and 1 <= len(r["operations"]) <= 2
            and r["operations"][-1] == "DONE/"
        }
        credited = [[dict(r, passed=r["passed"] or r["sha256"] in early) for r in g] for g in groups]
        early_done = dict(
            traces=sorted(early),
            hypothetical_shell_ceiling=compare(credited, "upstreamkeep", candidate)["mean"],
        )
    stats = sensitivity(prefix, protocol, groups, retried)
    conservative = {}
    if "stratified" in report and after:
        rejected = {sha for suites in after["counts"].values() for suite in suites.values() for sha in suite["missing"]}
        if checks["divergent"]:
            rejected.update(r["sha256"] for r in drift["rows"] if r["passed"] and not r["paced"]["passed"])
        cautious = {p: {"strict_exclusions": rejected.union(s["strict_exclusions"])} for p, s in stats.items()}
        conservative = strict_comparison(groups, cautious, candidate)
    return dict(
        selection=candidate,
        comparison_sha256=digest(report),
        trial_jobs=len(job_ids),
        traces=len(hashes),
        calls=sum(r["calls"] for r in trials),
        tokens=sum(r["tokens"] for r in trials),
        inference=sum(r["cost"] for r in trials),
        rechecked=checks["checked"],
        divergent=len(checks["divergent"]),
        paced=paced,
        sensitivity=stats,
        strict_weighted=strict_comparison(groups, stats, candidate) if "stratified" in report else None,
        conservative_weighted=conservative,
        readback_sha256=digest(readback) if readback else None,
        after_sha256=digest(after) if after else None,
        fresh_readback=fresh,
        early_done=early_done,
        confirmation={p: summarize([r for g in groups for r in g if r["policy"] == p]) for p in protocol["policies"]},
    )


def verify_all(prefixes: list[str]) -> dict:
    seen, jobs, reports = set(), set(), {}
    for prefix in prefixes:
        protocol = load(prefix + "protocol")
        catalog = load(protocol["catalog"])["entries"]
        keys = set()
        for case in catalog.values():
            fixture = case["fixture"]
            if case["suite"] in ("dropped", "reverted", "imported"):
                partner = {"dropped": "accepted", "reverted": "synced", "imported": "steady"}[case["suite"]]
                other = catalog[f"{partner}-{case['family']}-{case['seed']}"]
                assert other["fixture"] == fixture and other["split"] == case["split"]
            else:
                assert fixture not in keys
                keys.add(fixture)
        if prefix.startswith("bk"):
            assert protocol["source"] in reports and keys <= seen
        else:
            assert seen.isdisjoint(keys)
            seen.update(keys)
        reports[prefix] = verify(prefix)
        reports[prefix]["distinct_fixtures"] = 0 if prefix.startswith("bk") else len(keys)
        for plan in ROOT.glob(f"{prefix}*_plan.json"):
            manifest = ROOT / (plan.name.removesuffix("_plan.json") + ".jsonl")
            for entry in map(json.loads, manifest.read_text().splitlines()):
                for job in [entry["job"], *entry.get("failed_jobs", [])]:
                    assert job not in jobs
                    jobs.add(job)
    if (ROOT / "browserhours.json").exists():
        usage = load("browserhours")
        for prefix, report in reports.items():
            batches = [usage["batches"][p.stem.removesuffix("_plan")] for p in ROOT.glob(f"{prefix}*_plan.json")]
            assert report["trial_jobs"] == sum(b["jobs"] for b in batches)
            assert report["traces"] == sum(b["jobs"] - b["replacements"] for b in batches)
            report["running_seconds"] = sum(b["running_seconds"] for b in batches)
        for field, total in usage["total"].items():
            assert total == sum(b[field] for b in usage["batches"].values())
    return reports


def submit(name: str, prefixes: list[str]) -> None:
    if not name.isalnum() or not all(p.isalnum() for p in prefixes):
        raise ValueError("Choose alphanumeric names")
    private()
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for path in sorted(
            {
                *Path("cloud").glob("*.py"),
                *(ROOT / (load(prefix + "protocol")["catalog"] + ".json") for prefix in prefixes),
                ROOT / "browser_runtime.json",
                *ROOT.glob("browserhours.json"),
                *ROOT.glob("browsersuggestions.json"),
                *ROOT.glob("todo_runtime.json"),
                *(p for prefix in prefixes for p in ROOT.glob(f"{prefix}*.json*") if p.suffix in (".json", ".jsonl")),
            }
        ):
            archive.writestr(zipfile.ZipInfo(str(path)), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    revision = hashlib.sha256(data.getvalue()).hexdigest()
    hf.batch_bucket_files(BUCKET, add=[(data.getvalue(), f"validation/{revision}.zip")])
    command = """cd /tmp
echo "$KWE_REV  /out/validation/$KWE_REV.zip" | sha256sum -c -
python -m zipfile -e "/out/validation/$KWE_REV.zip" .
python cloud/verify_browser.py --worker "$@" > "/out/validation/$KWE_REV.json"
"""
    job = hf.run_job(
        image="python:3.13-slim",
        command=["bash", "-ec", command, "_", *prefixes],
        env={"KWE_REV": revision},
        name="kwe-verify-" + name,
        flavor="cpu-basic",
        timeout="15m",
        volumes=[volume(True)],
    )
    wait(job.id)
    path = ROOT / f"{name}.json"
    hf.download_bucket_files(BUCKET, [(f"validation/{revision}.json", path)], raise_on_missing_files=True)
    (ROOT / f"{name}_run.json").write_text(json.dumps(dict(job=job.id, revision=revision), indent=2) + "\n")


if __name__ == "__main__":
    if sys.argv[1] == "--worker":
        print(json.dumps(verify_all(sys.argv[2:]), indent=2))
    else:
        submit(sys.argv[1], sys.argv[2:])
