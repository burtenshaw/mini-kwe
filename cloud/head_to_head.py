"""Audit matched traces on HF and reproduce the scores from de-identified exports."""

import json
import random
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from analysis import compare

MODEL = "Qwen/Qwen4-35B-A3B:deepinfra"
LIMITS = {"automation": 50, "office": 32, "web": 32, "replay": 8}


def read(root: Path, batch: str) -> list[dict]:
    return json.loads((root / f"{batch}.json").read_bytes())


def inspect_pair(root: Path, pair: tuple[dict, dict]) -> dict:
    upstream, candidate = pair
    messages = []
    calls = {}
    for row in pair:
        suite, policy = row["suite"], row["policy"]
        folder = root / row["batch"] / suite / policy / str(row["index"])
        trace = json.loads((folder / "trace.json").read_bytes())
        info = trace["info"]
        agent = info["config"]["agent"]
        expected = (
            "minisweagent.agents.default.DefaultAgent" if policy == "upstream" else "minikwe.agent.KnowledgeAgent"
        )
        if (
            info["model"] != MODEL
            or info["effort"] != ("none" if suite == "automation" else "low")
            or info["policy"] != policy
            or info["mini_version"] != "2.4.6"
            or (policy == "upstream" and set(row["tools"]) - {"bash"})
            or (policy != "upstream" and "bash" in row["tools"])
            or info["config"]["agent_type"] != expected
            or agent["step_limit"] != LIMITS[suite]
            or agent["cost_limit"] != 0.25
            or agent["wall_time_limit_seconds"] != 1200
        ):
            raise ValueError(f"Unmatched agent or settings at {folder}")
        usage = json.loads((folder / "usage.json").read_bytes())
        if row["details"].get("regrade_revision"):
            usage += json.loads((folder / "regrade.json").read_bytes())
        if not usage or any(u["model"].lower() != MODEL.lower().split(":")[0] for u in usage):
            raise ValueError(f"Unmatched provider model at {folder}")
        if sum(u["total_tokens"] for u in usage) != row["tokens"]:
            raise ValueError(f"Usage mismatch at {folder}")
        calls[policy] = len(usage)
        messages.append(trace["messages"])
    prompts = [[b["content"] for a, b in zip(m, m[1:]) if a["role"] == "system"] for m in messages]
    if len(prompts[0]) != len(upstream["details"].get("actions", [None])) or any(
        y not in x for x, y in zip(*prompts, strict=True)
    ):
        raise ValueError(f"Unmatched task text for {upstream['task_id']}")
    shell = [m["extra"] for m in messages[0] if m["role"] == "tool"]
    return dict(
        prompts=len(prompts[0]),
        upstream_calls=calls["upstream"],
        candidate_calls=calls[candidate["policy"]],
        shell_results=len(shell),
        nonzero=sum(m["returncode"] != 0 for m in shell),
        **{
            s: sum(s in m.get("raw_output", "") for m in shell)
            for s in (
                "Bad file descriptor",
                "error while loading shared libraries",
                "command not found",
                "ModuleNotFoundError",
            )
        },
    )


def site_interval(rows: list[dict]) -> list[float]:
    """Resample websites as clusters, retaining equal weight per task within a draw."""
    sites = defaultdict(list)
    for row in rows:
        sites[row["details"]["website"]].append(row["score"] * (-1 if row["policy"] == "upstream" else 1))
    groups = [(sum(values), len(values) // 2) for values in sites.values()]
    rng = random.Random(20261216)
    samples = []
    for _ in range(10_000):
        totals, sizes = zip(*rng.choices(groups, k=len(groups)), strict=True)
        samples.append(sum(totals) / sum(sizes))
    samples.sort()
    return [samples[249], samples[9749]]


def judge_audit(root: Path, rows: list[dict], batches: list[str]) -> dict:
    originals = sorted((r["batch"], r["policy"], r["index"], r["score"]) for r in rows if r["suite"] == "office")
    checks = [(batch, r) for batch in batches for r in json.loads((root / f"{batch}audit.json").read_bytes())["rows"]]
    if originals != sorted((batch, r["policy"], r["index"], r["original"]) for batch, r in checks):
        raise ValueError("Rejudged files do not match the primary office runs")
    result = {}
    for policy in sorted({r["policy"] for _, r in checks}):
        cohort = [r for _, r in checks if r["policy"] == policy]
        result[policy] = dict(
            submissions=len(cohort),
            original=mean(r["original"] for r in cohort),
            reversed=mean(r["reversed"] for r in cohort),
            **{k: sum(r[k] for r in cohort) for k in ("changed", "blocks", "calls", "cost", "tokens")},
        )
    return result


def evaluate(root: Path, config: dict, *, audit: bool = False) -> dict:
    groups = [config, *config.get("replications", [])]
    rows = [
        dict(r, replicate=i) for i, group in enumerate(groups) for batch in group["batches"] for r in read(root, batch)
    ]
    extra = [dict(r, replicate=i) for i, group in enumerate(groups) for r in read(root, group["development"])]
    if {r["revision"] for r in rows + extra} != {config["trial_revision"]}:
        raise ValueError("Mixed source archives")
    plan, selection = config["plan"], config["selection"]
    report = compare(rows, plan, selection, baseline="upstream", repeats=len(groups))
    full = sorted(plan["automation"]["holdout"] + plan["automation"]["dev"])
    report["public_including_dev"] = compare(
        [r for r in rows if r["suite"] == "automation"] + extra,
        {"automation": {"holdout": full}},
        selection,
        baseline="upstream",
        repeats=len(groups),
    )["automation"]
    for suite in ("web", "replay"):
        report[suite]["site_interval"] = site_interval([r for r in rows if r["suite"] == suite])
    for suite in [*plan, "public_including_dev"]:
        shell = report[suite]["upstream"]
        for key in ("reopened", "errors", "truncated_tools"):
            shell.pop(key, None)
    report["accounting"] = {}
    for arm in ("upstream", "candidate"):
        cohort = [r for r in rows if (r["policy"] == "upstream") == (arm == "upstream")]
        report["accounting"][arm] = {
            key: sum(r[key] for r in cohort) for key in ("cost", "tokens", "steps", "judge_calls", "seconds")
        }
    if config.get("audits"):
        report["judge_audit"] = judge_audit(root, rows, config["audits"])
    if audit:
        with ThreadPoolExecutor(12) as pool:
            for suite in plan:
                ordered = sorted((r for r in rows if r["suite"] == suite), key=lambda r: (r["index"], r["replicate"]))
                a = [r for r in ordered if r["policy"] == "upstream"]
                b = [r for r in ordered if r["policy"] != "upstream"]
                checks = pool.map(lambda pair: inspect_pair(root, pair), zip(a, b, strict=True))
                totals = Counter()
                for check in checks:
                    totals.update(check)
                report[suite]["traces"] = totals
    return report


if __name__ == "__main__":
    if len(sys.argv) > 1:
        config = json.loads(sys.argv[1])
        root = Path("/out")
        report = evaluate(root, config, audit=True)
        (root / config["output"]).write_text(json.dumps(report, indent=2) + "\n")
    else:
        root = Path("results")
        for path in [root / "upstream_run.json", root / "preflight_run.json"]:
            config = json.loads(path.read_bytes())
            saved = json.loads((root / config["output"]).read_bytes())
            for suite in config["plan"]:
                saved[suite].pop("traces")
            groups = [config, *config.get("replications", [])]
            for batch in [b for group in groups for b in [*group["batches"], group["development"]]]:
                manifest = [json.loads(line) for line in (root / f"{batch}.jsonl").read_text().splitlines()]
                fields = ("batch", "suite", "policy", "index", "revision")
                if sorted(tuple(r[k] for k in fields) for r in read(root, batch)) != sorted(
                    tuple(r[k] for k in fields) for r in manifest
                ):
                    raise ValueError(f"Unmatched manifest for {batch}")
            if evaluate(root, config) != saved:
                raise ValueError("Published metrics differ from trial records")
        print("Verified paired scores and intervals from exported records.")
