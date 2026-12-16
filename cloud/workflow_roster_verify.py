"""Recompute the roster pilot from de-identified rows on Hugging Face Jobs."""

import hashlib
import io
import json
import math
import sys
import zipfile
from pathlib import Path

from tool_metrics import read
from workflow_roster import CANDIDATE, CONTROL, promising, report


def verify(root: Path, prefix: str) -> dict:
    result = {}
    jobs = set()
    revisions = set()
    for stage in ("pilot", "replication"):
        name = prefix + stage
        path = root / f"{name}.json"
        if stage == "replication" and not path.exists():
            break
        data = json.loads(path.read_bytes())
        run = json.loads((root / f"{name}_run.json").read_bytes())
        assert run["output"] == path.name and run["replication"] == (stage == "replication")
        assert stage == "pilot" or result["pilot"]["promising"]
        traces, cutoffs, reviews = (data.pop(k) for k in ("traces", "cutoffs", "reviews"))
        assert report(root, run["batches"], run["replication"], traces=False) == data
        revisions.add(data["revision"])
        rows = []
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
        for row in rows:
            details = row["details"]
            assert math.isclose(row["score"], 1 - len(details["failed"]) / details["scored"])
            assert row["passed"] == (not details["failed"])
            assert row["efforts"] == {"low": row["steps"]}
        for policy in (CONTROL, CANDIDATE):
            group = [r for r in rows if r["policy"] == policy]
            metrics = traces[policy]
            assert sum(r["steps"] for r in group) == metrics["model_calls"] == cutoffs[policy]["calls"]
            assert sum(r["length_stops"] for r in group) == cutoffs[policy]["length"]
            assert metrics["episodes"] == len(group) and metrics["episodes_with_prior_reasoning"] > 0
            assert metrics["followup_calls"] == metrics["model_calls"] - len(group)
        for row, item in zip((r for r in rows if r["policy"] == CANDIDATE), reviews, strict=True):
            assert (item["batch"], item["index"]) == (row["batch"], row["index"])
            assert len(item["checks"]) <= row["tools"].get("review_roster", 0)
            assert all(1 <= c["turn"] <= row["steps"] for c in item["checks"])
        result[stage] = dict(
            trials=len(rows),
            promising=promising(data["comparison"]),
            checked=sum(bool(item["checks"]) for item in reviews),
            before_other_method=sum(
                any(c["turn"] < (item["first_other_method"] or 0) for c in item["checks"]) for item in reviews
            ),
            repeated=sum(any(c["repeated"] for c in item["checks"]) for item in reviews),
            unseen=sum(any(c["unseen"] for c in item["checks"]) for item in reviews),
            **{k: sum(r[k] for r in rows) for k in ("steps", "tokens", "cost")},
        )
    assert len(revisions) == 1
    return dict(distinct_jobs=len(jobs), **result)


def submit(prefix: str, output: str = "") -> None:
    from huggingface_hub import batch_bucket_files, bucket_info
    from launch import BUCKET
    from tool_report import analyze

    if not prefix.isalnum() or not bucket_info(BUCKET).private:
        raise ValueError("Use a private bucket and alphanumeric prefix")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        for stage in ("pilot", "replication"):
            for path in sorted(Path("results").glob(f"{prefix}{stage}*.json*")):
                z.writestr(zipfile.ZipInfo(path.name), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    digest = hashlib.sha256(archive.getvalue()).hexdigest()
    batch_bucket_files(BUCKET, add=[(archive.getvalue(), f"validation/{digest}.zip")])
    analyze(output or prefix + "verified", dict(prefix=prefix, digest=digest), worker="workflow_roster_verify")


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
