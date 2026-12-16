"""Repeat the fixed public workflow split with one archived source for all new trials."""

import json
import sys
from pathlib import Path
from statistics import mean

from analysis import paired, reduce_trials
from tool_metrics import read
from tools_study import CONFIRM, DEV
from workflow_round_traces import audit

CONTROL = "deliberate"
CANDIDATES = ("reconcile", "catalog", "runbook")
REPEATS = 3
FROZEN = ("batches", "revisions", "tasks", "challenger")


def results(root: Path, batches: list[str], stage: str, selection: dict | None = None, *, traces: bool = True) -> dict:
    if stage not in ("prior", "dev", "confirm") or len(set(batches)) != len(batches) or len(batches) != REPEATS:
        raise ValueError("Use three distinct batches for a single stage")
    ids = (CONFIRM if stage == "confirm" else DEV)["automation"]
    arms = [CONTROL]
    if stage == "dev":
        arms.extend(CANDIDATES)
    if stage == "confirm":
        if not selection or selection["challenger"] not in CANDIDATES or set(ids) & set(DEV["automation"]):
            raise ValueError("Invalid selection or overlapping partitions")
        dev = results(root, selection["batches"], "dev", traces=False)
        if any(selection[key] != dev[key] for key in FROZEN):
            raise ValueError("Development selection mismatch")
        arms.append(selection["challenger"])
    reference = {}
    rows = []
    for repeat, batch in enumerate(batches):
        group = [r for r in read(root, batch) if stage != "prior" or r["index"] in ids]
        if sorted((r["policy"], r["index"]) for r in group) != sorted((p, i) for p in arms for i in ids):
            raise ValueError(f"Missing, extra or duplicate episodes in {batch}")
        for row in group:
            key = row["index"]
            details = row["details"]
            identity = (
                row["task_id"],
                details["example_id"],
                details["version"],
                details["api_version"],
                details["contract_sha256"],
            )
            if (
                row["suite"] != "automation"
                or row["efforts"] != {"low": row["steps"]}
                or reference.setdefault(key, identity) != identity
            ):
                raise ValueError(f"Unmatched trial in {batch}")
            rows.append(dict(row, replicate=repeat))
    revisions = sorted({r["revision"] for r in rows})
    task_ids = [reference[i][0] for i in sorted(ids)]
    if len(set(task_ids)) != len(ids) or (stage != "prior" and len(revisions) != 1):
        raise ValueError("Duplicate tasks or inconsistent source revisions")
    if stage == "confirm" and (revisions != selection["revisions"] or set(selection["tasks"]) & set(task_ids)):
        raise ValueError("Confirmation needs the frozen source and disjoint tasks")
    stats, means, samples = {}, {}, {}
    for arm in arms:
        samples[arm] = sorted((r for r in rows if r["policy"] == arm), key=lambda r: (r["index"], r["replicate"]))
        stats[arm], means[arm] = reduce_trials(samples[arm], REPEATS)
    summary = dict(
        batches=batches,
        revisions=revisions,
        tasks=task_ids,
        stats=stats,
        means=means,
        contrasts={arm: {k: paired(means[CONTROL], means[arm], k) for k in ("passed", "score")} for arm in arms[1:]},
    )
    if stage == "dev":
        summary["challenger"] = max(
            CANDIDATES, key=lambda a: (stats[a]["pass_count"], stats[a]["score"], -stats[a]["tokens"])
        )
    if stage == "confirm":
        pairs = list(zip(*samples.values(), strict=True))
        summary["cutoff_pairs"] = {}
        for label, cutoff in (("neither", False), ("one_or_both", True)):
            subset = [pair for pair in pairs if any(r["length_stops"] for r in pair) == cutoff]
            if subset:
                summary["cutoff_pairs"][label] = {
                    arm: dict(
                        attempts=len(group),
                        passed=sum(r["passed"] for r in group),
                        score=mean(r["score"] for r in group),
                    )
                    for arm, group in zip(arms, zip(*subset, strict=True), strict=True)
                }
    if traces:
        summary["traces"] = audit(rows)
    return summary


def study(prefix: str, selection: Path | None = None, revision: str = "") -> None:
    """Run development, or supply the selection JSON to confirm on the other 24 public tasks."""
    from huggingface_hub import bucket_info
    from launch import BUCKET, launch, upload
    from loop import wait
    from tool_report import analyze

    if not prefix.isalnum() or not bucket_info(BUCKET).private:
        raise ValueError("Use a fresh alphanumeric prefix and private bucket")
    stage = "confirm" if selection else "dev"
    batches = [f"{prefix}{stage}{i + 1}" for i in range(REPEATS)]
    if selection:
        selected = json.loads(selection.read_bytes())
        frozen = {key: selected[key] for key in FROZEN}
        (revision,) = frozen["revisions"]
        policies = [CONTROL, frozen["challenger"]]
        ids = CONFIRM["automation"]
    else:
        frozen = None
        revision = revision or upload()
        policies = [CONTROL, *CANDIDATES]
        ids = DEV["automation"]
    for batch in batches:
        launch(batch, "automation", ",".join(policies), ",".join(map(str, ids)), revision=revision)
        wait([batch])
    analyze(prefix + stage, dict(stage=stage, batches=batches, selection=frozen), worker="workflow_round")
    if frozen:
        groups = dict(dev=frozen["batches"], confirm=batches)
        analyze(prefix + "cutoffs", dict(groups=groups), worker="workflow_round_traces")


if __name__ == "__main__":
    if sys.argv[1:] and sys.argv[1].startswith("{"):
        config = json.loads(sys.argv[1])
        root = Path("/out")
        target = root / config.pop("output")
        target.write_text(json.dumps(results(root, **config), indent=2) + "\n")
    else:
        import typer

        typer.run(study)
