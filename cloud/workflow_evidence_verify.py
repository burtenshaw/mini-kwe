"""Reconcile the public discussion-tool comparison and cohort manifests on HF."""

import hashlib
import io
import json
import math
import sys
import zipfile
from collections import Counter
from pathlib import Path

from tool_metrics import read
from workflow_evidence import CANDIDATE, CONTROL, regression, report


def coverage(events: list[dict]) -> dict:
    return dict(
        chat_history=sum(bool(e.get("history_messages")) for e in events),
        chat_replies=sum(bool(e.get("chat_replies")) for e in events),
        multiple_messages=sum(bool(e.get("multi_message_threads")) for e in events),
        uninspected=sum(bool(e["unopened_channels"]) for e in events),
        helper_used=sum(bool(e.get("selected")) for e in events),
        **{k: sum(e.get(k, 0) for e in events) for k in ("selected", "listed", "rejected", "nested_gets", "errors")},
    )


def verify(root: Path, prefix: str) -> dict:
    result, jobs, rows, previous = {}, set(), [], []
    for stage in ("pilot", "remaining"):
        name = prefix + stage
        path = root / f"{name}.json"
        if stage == "remaining" and not path.exists():
            break
        data = json.loads(path.read_bytes())
        run = json.loads((root / f"{name}_run.json").read_bytes())
        assert run["output"] == path.name and run["previous"] == previous
        assert stage == "pilot" or not result["pilot"]["regression"]
        traces, cutoffs, events = (data.pop(k) for k in ("traces", "cutoffs", "exposure"))
        assert report(root, run["batches"], previous, traces=False) == data
        for batch in run["batches"]:
            manifest = [json.loads(line) for line in (root / f"{batch}.jsonl").read_text().splitlines()]
            trials = read(root, batch)

            def key(item: dict) -> tuple:
                return item["batch"], item["suite"], item["index"], item["policy"], item["revision"]

            assert sorted(map(key, manifest)) == sorted(map(key, trials))
            for row in manifest:
                assert row["job"] not in jobs
                jobs.add(row["job"])
            rows.extend(trials)
        previous = run["batches"]
        for row, event in zip(rows, events, strict=True):
            assert all(row[k] == event[k] for k in ("batch", "policy", "index"))
            assert not event["first_other_method"] or 1 <= event["first_other_method"] <= row["steps"]
            details = row["details"]
            assert math.isclose(row["score"], 1 - len(details["failed"]) / details["scored"])
            assert row["passed"] == (not details["failed"])
            assert row["efforts"] == {"low": row["steps"]}
            assert event.get("nested_gets", 0) <= 5 * row["tools"].get("read_discussion", 0)
        for policy in (CONTROL, CANDIDATE):
            group = [r for r in rows if r["policy"] == policy]
            metrics = traces[policy]
            calls = sum((Counter(r["tools"]) for r in group), Counter())
            assert sum(calls.values()) == metrics["tool_calls"]
            assert all(metrics[k + "_calls"] == n for k, n in calls.items())
            assert sum(r["steps"] for r in group) == metrics["model_calls"] == cutoffs[policy]["calls"]
            assert sum(r["length_stops"] for r in group) == cutoffs[policy]["length"]
            assert metrics["episodes"] == len(group) and metrics["episodes_with_prior_reasoning"] > 0
            assert metrics["followup_calls"] == metrics["model_calls"] - len(group)
        result[stage] = dict(
            regression=regression(data["comparison"]),
            coverage={
                p: coverage([e for e in events if e["policy"] == p and e["batch"] in run["batches"]])
                for p in (CONTROL, CANDIDATE)
            },
        )
    return dict(
        distinct_jobs=len(jobs),
        **result,
        **{k: sum(r[k] for r in rows) for k in ("steps", "tokens", "cost")},
    )


def submit(prefix: str, output: str = "") -> None:
    from huggingface_hub import batch_bucket_files, bucket_info
    from launch import BUCKET
    from tool_report import analyze

    if not prefix.isalnum() or not bucket_info(BUCKET).private:
        raise ValueError("Use a private bucket and alphanumeric prefix")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        for stage in ("pilot", "remaining"):
            for path in sorted(Path("results").glob(f"{prefix}{stage}*.json*")):
                z.writestr(zipfile.ZipInfo(path.name), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    digest = hashlib.sha256(archive.getvalue()).hexdigest()
    batch_bucket_files(BUCKET, add=[(archive.getvalue(), f"validation/{digest}.zip")])
    analyze(output or prefix + "verified", dict(prefix=prefix, digest=digest), worker="workflow_evidence_verify")


if __name__ == "__main__":
    if sys.argv[1:] and sys.argv[1].startswith("{"):
        config = json.loads(sys.argv[1])
        archive = Path(f"/out/validation/{config['digest']}.zip").read_bytes()
        assert hashlib.sha256(archive).hexdigest() == config["digest"]
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            z.extractall("results")
        result = verify(Path("results"), config["prefix"])
        (Path("/out") / config["output"]).write_text(json.dumps(result, indent=2) + "\n")
    else:
        import typer

        typer.run(submit)
