"""Audit settings-matched shell comparisons on the same JobBench and AutomationBench tasks."""

import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from analysis import fixture, paired
from tool_metrics import read

ROOT = Path("/out")
BATCHES = {
    "workflow": ("hk1auto", "hk2auto", "hk6auto", "hk6autox0", "hk7auto"),
    "office32": ("hk1office", "hk2office", "hk3office", "hk6office", "hk12office", "hk12officex0"),
    "office31": ("hk4office", "hk5office", "hk8office", "hk9office", "hk10office", "hk11office"),
    "discussion": ("wepilot01", "wepilot02", *(f"weremaining{i}{r}" for i in range(4) for r in (1, 2))),
}


def check(row: dict) -> dict:
    path = ROOT / row["batch"] / row["suite"] / row["policy"] / str(row["index"])
    result = json.loads((path / "result.json").read_bytes())
    for key in ("suite", "policy", "index", "revision", "task_id", "score", "passed", "status"):
        assert row[key] == result[key]
    usage = [u for u in json.loads((path / "usage.json").read_bytes()) if u["role"] == "agent"]
    keep = row["policy"].endswith("keep") or row["policy"] in {"adaptive", "facts"}
    assert usage and all(u["limit"] == (16384 if keep else 4096) for u in usage), (
        row["batch"],
        row["policy"],
        row["index"],
        {u["limit"] for u in usage},
    )
    assert all(u["model"].lower() == "qwen/qwen4-35b-a3b" for u in usage)
    if row["suite"] == "automation" or row["policy"].startswith("upstream"):
        assert all(u["effort"] == "low" for u in usage)
    if row["suite"] == "office":
        assert row["details"]["split"] == "easy"
        assert abs(row["score"] - result["details"]["total_score"] / result["details"]["max_score"]) <= 0.000051
    identity = [row["task_id"], *fixture(row["suite"], row["details"])]
    return dict(
        batch=row["batch"],
        arm=row["policy"],
        index=row["index"],
        revision=row["revision"],
        fixture=hashlib.sha256(json.dumps(identity).encode()).hexdigest(),
        score=row["score"],
        passed=row["passed"],
        limit=usage[0]["limit"],
        calls=len(usage),
    )


def contrast(a: list[dict], b: list[dict], tasks: int, repeats: tuple[int, int | dict[int, int]]) -> dict:
    indices = sorted({r["index"] for r in a + b})
    assert len(indices) == tasks
    assert len({r["fixture"] for r in a + b}) == tasks
    averages = []
    summaries = []
    for arm, n in zip((a, b), repeats, strict=True):
        assert Counter(r["index"] for r in arm) == (dict.fromkeys(indices, n) if isinstance(n, int) else n)
        assert len({(r["batch"], r["index"]) for r in arm}) == len(arm)
        scores = []
        for i in indices:
            assert len({r["fixture"] for r in a + b if r["index"] == i}) == 1
            scores.append({key: mean(r[key] for r in arm if r["index"] == i) for key in ("passed", "score")})
        averages.append(scores)
        summaries.append(
            dict(
                arms=sorted({r["arm"] for r in arm}),
                trials=len(arm),
                completed=sum(r["passed"] for r in arm),
                score=mean(r["score"] for r in scores),
                rate=mean(r["passed"] for r in scores),
            )
        )
    return dict(
        tasks=tasks,
        baseline=summaries[0],
        candidate=summaries[1],
        paired=paired(*averages, "score"),
        strict=paired(*averages, "passed"),
    )


def report(rows: list[dict]) -> dict:
    def get(group: str, arm: str) -> list[dict]:
        return [r for r in rows if r["arm"] == arm and r["batch"] in BATCHES[group]]

    shell = get("workflow", "upstreamkeep")
    left = get("office32", "upstreamkeep")
    right = get("office32", "publisherkeep")
    outside = get("office31", "upstreamkeep")
    adaptive = get("office31", "adaptive")
    initial = [r for r in adaptive if r["batch"] in ("hk4office", "hk5office")]
    assert {r["index"] for r in left + outside} == set(range(63))
    assert {r["index"] for r in shell} == set(range(30))
    return dict(
        automation_frozen=contrast(get("workflow", "upstreamlow"), get("workflow", "deliberate"), 30, (2, 2)),
        automation=contrast(shell, get("workflow", "deliberatekeep"), 30, (2, 2)),
        discussion=contrast(shell, get("discussion", "discusskeep"), 30, (2, 2)),
        office_frozen=contrast(get("office32", "upstream"), get("office32", "publisher"), 32, (1, 2)),
        office32=contrast(left, right, 32, (2, 2)),
        office31=contrast(outside, adaptive, 31, (2, 4)),
        office=contrast(left + outside, right + initial, 63, (2, 2)),
        office_all=contrast(
            left + outside,
            right + get("office32", "adaptive") + adaptive,
            63,
            (2, {r["index"]: 3 for r in left} | {r["index"]: 4 for r in outside}),
        ),
        facts=contrast(adaptive, get("office31", "facts"), 31, (4, 4)),
    )


def collect() -> list[dict]:
    cohorts = {b for names in BATCHES.values() for b in names}
    arms = {
        "upstream",
        "upstreamlow",
        "upstreamkeep",
        "deliberate",
        "deliberatekeep",
        "publisher",
        "publisherkeep",
        "adaptive",
        "facts",
        "discusskeep",
    }
    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(check, [r for name in sorted(cohorts) for r in read(ROOT, name) if r["policy"] in arms]))


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    rows = collect()
    (ROOT / config["output"]).write_text(json.dumps(dict(comparisons=report(rows), trials=rows), indent=2) + "\n")
