"""Paired, repeated public workflow retest under one fixed Qwen keep configuration."""

import json
import sys
from collections import Counter
from pathlib import Path

from analysis import paired, reduce_trials
from tool_metrics import read
from tools_study import CONFIRM, DEV
from workflow_round_traces import audit, cutoffs

ARMS = ("deliberatekeep", "reconcilekeep", "catalogkeep")
IDS = sorted(DEV["automation"] + CONFIRM["automation"])
BLOCKS = [IDS[i : i + 10] for i in range(0, len(IDS), 10)]


def report(root: Path, batches: list[str], probe: bool = False, *, traces: bool = True) -> dict:
    if len(set(batches)) != len(batches) or len(batches) != (1 if probe else 2 * len(BLOCKS)):
        raise ValueError("Provide one preflight block or two full repeats")
    rows = []
    reference = {}
    for n, batch in enumerate(batches):
        repeat, block = divmod(n, len(BLOCKS))
        group = read(root, batch)
        expected = [(p, i) for p in ARMS for i in BLOCKS[block]]
        if sorted((r["policy"], r["index"]) for r in group) != sorted(expected):
            raise ValueError(f"Unmatched block {batch}")
        for row in group:
            data = row["details"]
            identity = (
                row["task_id"],
                data["example_id"],
                data["contract_sha256"],
                data["version"],
                data["api_version"],
            )
            if (
                row["suite"] != "automation"
                or row["efforts"] != {"low": row["steps"]}
                or reference.setdefault(row["index"], identity) != identity
            ):
                raise ValueError(f"Mismatched workflow or effort in {batch}")
            rows.append(dict(row, replicate=repeat))
    (revision,) = {r["revision"] for r in rows}
    tasks = [reference[i][0] for i in sorted(reference)]
    if len(set(tasks)) != len(tasks):
        raise ValueError("Duplicate public tasks")
    result = dict(batches=batches, revision=revision, tasks=tasks)
    if traces:
        counts = audit(rows)
        if any(not counts[p]["episodes_with_prior_reasoning"] for p in ARMS):
            raise ValueError("No previous reasoning supplied for an entire policy")
        result.update(traces=counts, cutoffs=cutoffs(batches))
    if probe:
        return result
    stats, means = {}, {}
    for arm in ARMS:
        sample = sorted((r for r in rows if r["policy"] == arm), key=lambda r: (r["index"], r["replicate"]))
        stats[arm], means[arm] = reduce_trials(sample, 2)
        stats[arm].update(
            zeros=sum(r["score"] == 0 for r in sample),
            schema_episodes=sum("api_schema" in r["tools"] for r in sample),
            episodes_by_failure=Counter(f for r in sample for f in sorted(set(r["details"]["failed"]))),
        )
    contrasts = {}
    for arm in ARMS[1:]:
        contrasts[arm] = {k: paired(means[ARMS[0]], means[arm], k) for k in ("passed", "score")}
        contrasts[arm].update({k: stats[arm][k] / stats[ARMS[0]][k] - 1 for k in ("cost", "tokens")})
    return dict(result, stats=stats, means=means, contrasts=contrasts)


def study(prefix: str, resume_probe: bool = False) -> None:
    """Check the first ten matched tasks, then finish the same two-repeat study."""
    from huggingface_hub import bucket_info
    from launch import BUCKET, launch, upload
    from loop import wait
    from tool_report import analyze

    if not prefix.isalnum() or not bucket_info(BUCKET).private:
        raise ValueError("Use a fresh alphanumeric prefix and private bucket")
    batches = [prefix + str(repeat) + letter for repeat in (1, 2) for letter in "abc"]
    probe = prefix + "probe"
    if not resume_probe:
        launch(batches[0], "automation", ",".join(ARMS), ",".join(map(str, BLOCKS[0])), revision=upload())
        wait(batches[:1])
        analyze(probe, dict(batches=batches[:1], probe=True), worker="workflow_keep")
    checks = json.loads(Path(f"results/{probe}.json").read_bytes())
    if checks["batches"] != batches[:1] or any(not checks["traces"][p]["episodes_with_prior_reasoning"] for p in ARMS):
        raise ValueError("Unexpected preflight results")
    for n, batch in enumerate(batches[1:], 1):
        repeat, block = divmod(n, len(BLOCKS))
        arms = ARMS[::-1] if repeat else ARMS
        launch(batch, "automation", ",".join(arms), ",".join(map(str, BLOCKS[block])), revision=checks["revision"])
        wait([batch])
    analyze(prefix + "comparison", dict(batches=batches), worker="workflow_keep")


if __name__ == "__main__":
    if sys.argv[1:] and sys.argv[1].startswith("{"):
        config = json.loads(sys.argv[1])
        target = Path("/out") / config.pop("output")
        target.write_text(json.dumps(report(Path("/out"), **config), indent=2) + "\n")
    else:
        import typer

        typer.run(study)
