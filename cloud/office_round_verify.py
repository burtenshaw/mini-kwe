"""Reproduce the office study from public exports without reading private trajectories."""

import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path
from statistics import mean

from analysis import paired
from office_round_report import report
from tool_metrics import read
from tools_study import DEV


def verify(root: Path, prefix: str) -> dict:
    def data(name: str) -> dict:
        return json.loads((root / f"{prefix}{name}.json").read_bytes())

    def manifest(name: str) -> list[dict]:
        rows = [json.loads(line) for line in (root / f"{name}.jsonl").read_text().splitlines()]
        jobs.extend(r["job"] for r in rows)
        return rows

    fixtures = data("fixtures")
    development = data("development")
    assert fixtures["development"] == sorted(DEV["office"])
    assert sorted(fixtures["retest"] + fixtures["development"]) == list(range(63))
    assert fixtures["auxiliary"] == [r["index"] for r in fixtures["compatible_main"] if r["overlap"] < 0.6]
    assert sum(fixtures["excluded_main"].values()) + len(fixtures["compatible_main"]) == 65
    jobs, audit_archives = [], set()
    regrades_path = root / f"{prefix}regrades.jsonl"
    regrades = [json.loads(line) for line in regrades_path.read_text().splitlines()] if regrades_path.exists() else []
    recovered = set()
    result = {}
    seen = set()
    for phase in ("development", "retest", "auxiliary"):
        run = data(phase + "_run")
        saved = data(phase)
        assert run["phase"] == phase and run["fixtures"] == fixtures
        # The run receipt identifies the analysis worker. Trials carry their own immutable source hash.
        assert saved["revision"] == development["revision"] and saved["challenger"] == development["challenger"]
        traces = saved.pop("traces")
        assert saved == report(root, dict(run, revision=saved["revision"]))
        rows, audits = [], []
        for batch in run["groups"]:
            trials = read(root, batch)
            scheduled = manifest(batch)
            assert all(
                r["revision"] == saved["revision"]
                and r["batch"] == batch
                and r["suite"] == "office"
                and r["split"] == run["split"]
                for r in scheduled
            )
            assert sorted((r["policy"], r["index"]) for r in scheduled) == sorted(
                (r["policy"], r["index"]) for r in trials
            )
            for r in trials:
                if revision := r["details"].get("regrade_revision"):
                    (source,) = [s for s in scheduled if s["policy"] == r["policy"] and s["index"] == r["index"]]
                    attempts = [a for a in regrades if all(a[k] == v for k, v in source.items())]
                    assert attempts and attempts[-1]["regrade_revision"] == revision
                    recovered.update(a["regrade_job"] for a in attempts)
            rows.extend(trials)
            if phase == "development":
                continue
            checked = json.loads((root / f"{batch}audit.json").read_bytes())["rows"]
            records = manifest(batch + "audit")
            audit_archives.update(r["revision"] for r in records)
            assert all(r["batch"] == batch and r["split"] == run["split"] for r in records)
            assert sorted((r["policy"], r["index"]) for r in records) == sorted(
                (r["policy"], r["index"]) for r in trials
            )
            assert sorted(
                (r["policy"], r["index"], r["task_id"], r["split"], r["original"], r["blocks"]) for r in checked
            ) == sorted(
                (r["policy"], r["index"], r["task_id"], r["details"]["split"], r["score"], r["details"]["blocks"])
                for r in trials
            )
            audits.extend(checked)
        tasks = {(r["details"]["split"], r["task_id"]) for r in rows}
        assert len(tasks) == len(fixtures[phase]) and not tasks.intersection(seen)
        seen.update(tasks)
        summary = dict(
            trials=len(rows),
            calls=sum(r["steps"] + r["judge_calls"] for r in rows),
            tokens=sum(r["tokens"] for r in rows),
            cost=sum(r["cost"] for r in rows),
        )
        assert summary["trials"] == sum(t["trials"] for t in traces.values())
        assert summary["calls"] == sum(t["calls"] for t in traces.values())
        for arm, trace in traces.items():
            subset = [r for r in rows if r["policy"] == arm]
            assert trace["trials"] == len(subset)
            assert trace["calls"] == sum(r["steps"] + r["judge_calls"] for r in subset)
            assert trace["cutoffs_empty"] <= trace["cutoffs_no_tools"] <= trace["cutoffs"]
            assert trace["cutoffs"] <= sum(r["length_stops"] for r in subset)
            assert trace["reasoning_only_cutoffs"] <= trace["cutoffs_with_reasoning_usage"] <= trace["cutoffs"]
            assert trace["reasoning_only_tokens"] <= trace["cutoff_reasoning_tokens"] <= 4096 * trace["cutoffs"]
            for key, indices in trace["indices"].items():
                assert set(indices).issubset(fixtures[phase]) and len(indices) <= trace[key]
            if phase == "retest" and (root / f"{prefix}failures.json").exists():
                errors = data("failures")[arm]
                assert errors["episodes"] == len(subset)
                assert errors["errors"] == sum(r["errors"] for r in subset)
                large = [r["tokens"] for r in subset if r["tokens"] >= 1_000_000]
                assert errors.get("million_token_episodes", 0) == len(large)
                assert errors.get("million_token_total", 0) == sum(large)
        result[phase] = summary
        if not audits:
            continue
        arms = run["arms"]
        assert arms == ["publisher", development["challenger"]]
        summary["audit"] = dict(
            trials=len(audits),
            **{k: sum(r[k] for r in audits) for k in ("calls", "tokens", "cost", "blocks", "changed")},
        )
        left, right = [
            sorted(
                (dict(r, average=(r["original"] + r["reversed"]) / 2) for r in audits if r["policy"] == p),
                key=lambda r: r["index"],
            )
            for p in arms
        ]
        assert [r["index"] for r in left] == [r["index"] for r in right] == fixtures[phase]
        summary["audit"]["mean_absolute_change"] = {
            p: mean(abs(r["original"] - r["reversed"]) for r in group) for p, group in zip(arms, (left, right))
        }
        for key in ("reversed", "average"):
            summary[key] = dict(
                paired=paired(left, right, key),
                **{p: mean(r[key] for r in group) for p, group in zip(arms, (left, right))},
            )
        by_policy = {p: {r["index"]: r for r in rows if r["policy"] == p} for p in arms}
        both = [i for i in fixtures[phase] if all(by_policy[p][i]["details"]["files"] for p in arms)]
        if both:
            summary["both_saved"] = dict(
                tasks=len(both), **{p: mean(by_policy[p][i]["score"] for i in both) for p in arms}
            )
    assert len(set(jobs)) == len(jobs) and len(audit_archives) == 1
    assert len(recovered) == len(regrades) and recovered.isdisjoint(jobs)
    return dict(result, jobs=len(jobs), regrades=len(recovered), audit_revision=next(iter(audit_archives)))


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    payload = Path("/out/validation", config["digest"] + ".zip").read_bytes()
    if hashlib.sha256(payload).hexdigest() != config["digest"]:
        raise ValueError("Mismatched validation archive")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        archive.extractall("results")
    summary = verify(Path("results"), config["prefix"])
    Path("/out", config["output"]).write_text(json.dumps(summary, indent=2) + "\n")
