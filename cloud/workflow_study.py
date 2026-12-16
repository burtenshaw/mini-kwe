"""Cross the workflow tools and Qwen reasoning settings on all public simulated workflows."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from analysis import describe, fixture, paired
from tool_metrics import read
from tools_study import CONFIRM, DEV

ARMS = {"verify": "none", "ledger": "none", "deliberate": "low", "coordinator": "low"}
MATCHED = ["upstreamlow", "deliberate", "specialist"]


def run(prefix: str, revision: str = "", dispatch: bool = False, matched: bool = False) -> None:
    from launch import launch, upload
    from loop import wait

    rev = revision or upload()

    def submit(policy: str) -> None:
        batch = prefix + policy
        launch(batch, "automation", policy, ",".join(map(str, range(30))), revision=rev)
        wait([batch])

    arms = MATCHED if matched else [*ARMS] + (["dispatch"] if dispatch else [])
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(submit, arms))


def results(root: Path, prefixes: list[str], dispatch: str, matched: str) -> dict:
    if dispatch not in prefixes or matched in prefixes or len(set(prefixes)) != len(prefixes):
        raise ValueError("Provide unique run names and a run with adaptive reasoning")
    runs = {}
    reference = {}
    for prefix in [*prefixes, matched]:
        group = {}
        arms = MATCHED if prefix == matched else [*ARMS] + (["dispatch"] if prefix == dispatch else [])
        for arm in arms:
            ordered = sorted(read(root, prefix + arm), key=lambda r: r["index"])
            if [r["index"] for r in ordered] != list(range(30)):
                raise ValueError("Incomplete public sample")
            for r in ordered:
                key = r["index"]
                identity = (r["task_id"], fixture("automation", r["details"]))
                if r["suite"] != "automation" or r["policy"] != arm or reference.setdefault(key, identity) != identity:
                    raise ValueError("Unmatched workflow")
                if arm != "dispatch" and r["efforts"] != {ARMS.get(arm, "low"): r["steps"]}:
                    raise ValueError("Unexpected reasoning setting")
            group[arm] = ordered
        if len({r["revision"] for rows in group.values() for r in rows}) != 1:
            raise ValueError("Inconsistent source within replicate")
        runs[prefix] = group
    if len(set(reference.values())) != 30:
        raise ValueError("Reused public task")

    def summarize(ids: list[int]) -> dict:
        stats = {}
        for arm in [*ARMS, "dispatch", "specialist", "upstreamlow"]:
            subsets = [[g[arm][i] for i in ids] for g in runs.values() if arm in g]
            stats[arm] = [describe(subset) for subset in subsets]
        comparisons = {}
        for a, b in [
            ("verify", "ledger"),
            ("deliberate", "coordinator"),
            ("verify", "deliberate"),
            ("ledger", "coordinator"),
            ("verify", "coordinator"),
            ("ledger", "dispatch"),
            ("deliberate", "specialist"),
            ("upstreamlow", "deliberate"),
            ("upstreamlow", "specialist"),
        ]:
            groups = [g for g in runs.values() if a in g and b in g]

            def aggregate(arm: str) -> list[dict]:
                return [{k: mean(g[arm][i][k] for g in groups) for k in ("score", "passed")} for i in ids]

            left, right = aggregate(a), aggregate(b)
            comparisons[a + "_" + b] = dict(
                repeats=len(groups), strict=paired(left, right, "passed"), partial=paired(left, right, "score")
            )
        return dict(arms=stats, contrasts=comparisons)

    return {
        name: summarize(ids)
        for name, ids in [("prior", CONFIRM["automation"]), ("all", DEV["automation"] + CONFIRM["automation"])]
    }


def report(name: str, prefixes: str, dispatch: str, matched: str) -> None:
    from tool_report import analyze

    if not all(p.isalnum() for p in [*prefixes.split(","), matched]):
        raise ValueError("Use alphanumeric prefixes")
    analyze(name, dict(prefixes=prefixes.split(","), dispatch=dispatch, matched=matched), worker="workflow_study")


if __name__ == "__main__":
    if sys.argv[1] == "--worker":
        config = json.loads(sys.argv[2])
        root = Path("/out")
        (root / config["output"]).write_text(
            json.dumps(results(root, config["prefixes"], config["dispatch"], config["matched"]), indent=2) + "\n"
        )
    else:
        import typer

        app = typer.Typer()
        app.command()(run)
        app.command()(report)
        app()
