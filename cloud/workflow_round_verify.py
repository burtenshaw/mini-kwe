"""Recompute the paired workflow results on HF using only the public exports."""

import hashlib
import io
import json
import math
import sys
import zipfile
from collections import Counter
from pathlib import Path

from tool_metrics import read
from tools_study import DEV
from workflow_keep import report as keep_report
from workflow_round import FROZEN, results
from workflow_round_pilot import behavior
from workflow_round_pilot import report as pilot


def stages(root: Path, prefix: str) -> tuple[str, ...]:
    if (root / f"{prefix}comparison.json").exists():
        return ("comparison",)
    if (root / f"{prefix}pilot.json").exists():
        return ("pilot",)
    return ("prior", "dev", "confirm") if (root / f"{prefix}prior.json").exists() else ("dev", "confirm")


def verify(root: Path, prefix: str) -> dict:
    def data(name: str) -> dict:
        return json.loads((root / f"{prefix}{name}.json").read_bytes())

    jobs = set()
    totals = {}
    for stage in stages(root, prefix):
        run, report = data(stage + "_run"), data(stage)
        traces = report.pop("traces")
        selected = run.get("selection")
        if stage == "confirm":
            dev = data("dev")
            assert selected == {key: dev[key] for key in FROZEN}
        assert run["output"] == f"{prefix}{stage}.json"
        if stage == "comparison":
            limits = report.pop("cutoffs")
            assert keep_report(root, run["batches"], traces=False) == report
            probe = data("probe")
            assert probe["revision"] == report["revision"]
            assert probe["batches"] == data("probe_run")["batches"] == run["batches"][:1]
            assert probe["tasks"] == report["tasks"][:10]
        elif stage == "pilot":
            pilot_details = report.pop("behavior")
            limits = report.pop("cutoffs")
            assert pilot(run["batches"], root, traces=False) == report
        else:
            assert run["stage"] == stage
            assert results(root, run["batches"], stage, selected, traces=False) == report
            if stage != "prior":
                assert data("cutoffs_run")["groups"][stage] == run["batches"]
                limits = data("cutoffs")[stage]
        rows = []
        for batch in run["batches"]:
            manifest = [json.loads(line) for line in (root / f"{batch}.jsonl").read_text().splitlines()]
            trials = read(root, batch)

            def key(row: dict) -> tuple:
                return row["batch"], row["suite"], row["policy"], row["index"], row["revision"]

            assert sorted(map(key, manifest)) == sorted(map(key, trials))
            for row in manifest:
                if stage != "prior" or row["index"] in DEV["automation"]:
                    assert row["job"] not in jobs
                    jobs.add(row["job"])
            rows.extend(r for r in trials if stage != "prior" or r["index"] in DEV["automation"])
        for row in rows:
            details = row["details"]
            assert math.isclose(row["score"], 1 - len(details["failed"]) / details["scored"])
            assert row["passed"] == (not details["failed"])
        assert traces.keys() == report["stats"].keys()
        for arm, metrics in traces.items():
            group = [r for r in rows if r["policy"] == arm]
            assert len(group) == metrics["episodes"]
            assert sum(r["steps"] for r in group) == metrics["model_calls"]
            calls = sum((Counter(r["tools"]) for r in group), Counter())
            assert sum(calls.values()) == metrics["tool_calls"]
            assert all(metrics[name + "_calls"] == n for name, n in calls.items())
            if stage == "comparison":
                assert sum(r["prompt_tokens"] for r in group) == metrics["prompt_tokens"]
                assert sum(r["generated_tokens"] for r in group) == metrics["generated_tokens"]
                assert metrics["followup_calls"] == metrics["model_calls"] - len(group)
                assert 0 < metrics["calls_with_prior_reasoning"] <= metrics["followup_calls"]
                assert 0 < metrics["episodes_with_prior_reasoning"] <= len(group)
                assert metrics["reasoning_chars_sent"] >= metrics["calls_with_prior_reasoning"]
                generated = metrics["completed_reasoning_followups"]
                assert 0 <= metrics["completed_reasoning_growth"] <= generated <= metrics["followup_calls"]
                assert 0 <= metrics.get("api_schema_resolved", 0) <= calls["api_schema"]
                assert metrics["length_reminders"] <= limits[arm]["length_no_tools"]
            if stage == "pilot":
                episodes = pilot_details[arm]["episodes"]
                assert [(e["batch"], e["index"]) for e in episodes] == [(r["batch"], r["index"]) for r in group]
                assert behavior(episodes) == pilot_details[arm]
            if stage != "prior":
                cutoffs = limits[arm]
                events = cutoffs["events"]
                assert cutoffs["calls"] == metrics["model_calls"]
                assert cutoffs["length"] == len(events) == sum(r["length_stops"] for r in group)
                assert cutoffs["affected_indices"] == sorted({r["index"] for r in group if r["length_stops"]})
                assert sum(not e["tools"] for e in events) == cutoffs["length_no_tools"] <= cutoffs["no_tools"]
                assert sum(e["reasoning"] is None for e in events) == cutoffs["length_missing_reasoning"]
                by_task = {(r["batch"], r["index"]): r for r in group}
                for e in events:
                    trial = by_task[e["batch"], e["index"]]
                    assert (e["status"], e["score"]) == (trial["status"], trial["score"])
                    assert e["final_turn"] == (trial["steps"] == e["turn"])
                blank = [e for e in events if not e["tools"] and not e["visible_chars"]]
                only = [e for e in blank if e["completion"] == e["reasoning"] and e["completion"] > 0]
                assert (cutoffs["length_blank"], cutoffs["length_reasoning_only"]) == (len(blank), len(only))
                assert cutoffs["length_reasoning_only_tokens"] == sum(e["completion"] for e in only)
        totals[stage] = dict(trials=len(rows), **{k: sum(r[k] for r in rows) for k in ("steps", "tokens", "cost")})
    return dict(distinct_jobs=len(jobs), **totals)


def submit(prefix: str, output: str = "") -> None:
    from huggingface_hub import batch_bucket_files, bucket_info
    from launch import BUCKET
    from tool_report import analyze

    if not prefix.isalnum() or not bucket_info(BUCKET).private:
        raise ValueError("Use a private bucket and alphanumeric prefix")
    files = set()
    for stage in stages(Path("results"), prefix):
        if stage in ("confirm", "comparison"):
            extra = "cutoffs" if stage == "confirm" else "probe"
            files.update(Path(f"results/{prefix}{extra}{suffix}.json") for suffix in ("", "_run"))
        report = Path(f"results/{prefix}{stage}.json")
        files.update([report, report.with_name(report.stem + "_run.json")])
        for batch in json.loads(report.read_bytes())["batches"]:
            files.update(Path(f"results/{batch}.{ext}") for ext in ("json", "jsonl"))
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        for path in sorted(files):
            z.writestr(zipfile.ZipInfo(path.name), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    digest = hashlib.sha256(archive.getvalue()).hexdigest()
    batch_bucket_files(BUCKET, add=[(archive.getvalue(), f"validation/{digest}.zip")])
    analyze(output or prefix + "verified", dict(prefix=prefix, digest=digest), worker="workflow_round_verify")


if __name__ == "__main__":
    if sys.argv[1:] and sys.argv[1].startswith("{"):
        config = json.loads(sys.argv[1])
        archive = Path(f"/out/validation/{config['digest']}.zip").read_bytes()
        assert hashlib.sha256(archive).hexdigest() == config["digest"]
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            z.extractall("results")
        report = verify(Path("results"), config["prefix"])
        (Path("/out") / config["output"]).write_text(json.dumps(report, indent=2) + "\n")
    else:
        import typer

        typer.run(submit)
