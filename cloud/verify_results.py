"""Reconcile the published de-identified rows, selection and aggregates without model calls."""

import json
from pathlib import Path

from analysis import compare, describe
from optimize import select


def read(name: str):
    return json.loads(Path(f"results/{name}.json").read_bytes())


def rows(batches: list[str]) -> list[dict]:
    return [r for batch in batches for r in read(batch)]


def verify() -> dict:
    run = read("analysis")
    result = read("summary")
    dev = rows(run["development"])
    test = rows(run["batches"])
    assert not {r["task_id"] for r in dev}.intersection(r["task_id"] for r in test)
    assert (
        select(
            dev, {k: v for k, v in run["plan"].items() if k != "replay"}, ["verify", "focus", "checkpoint", "deliver"]
        )
        == run["selection"]
        == read("selection")
    )
    for suite, metrics in compare(test, run["plan"], run["selection"]).items():
        assert metrics == result[suite], suite
    for p in ("basic", "verify", "bounded"):
        data = [r for r in dev + test + read("bounded") if r["suite"] == "automation" and r["policy"] == p]
        for k, v in describe(data).items():
            assert v == result["public_including_dev"][p][k]
    all_trials = dev + test + read("bounded") + read("recovery")
    assert len({(r["batch"], r["suite"], r["policy"], r["index"]) for r in all_trials}) == len(all_trials) == 545
    audit = read("audit")
    assert len(audit["rows"]) == 54
    for item in audit["rows"]:
        (trial,) = [
            r for r in test if r["suite"] == "office" and r["policy"] == item["policy"] and r["index"] == item["index"]
        ]
        assert item["original"] == trial["score"]
    return dict(
        trials=len(all_trials),
        audit=len(audit["rows"]),
        inference_usd=sum(r["cost"] for r in all_trials) + audit["cost"],
        total_tokens=sum(r["tokens"] for r in all_trials) + sum(r["tokens"] for r in audit["rows"]),
        model_calls=sum(r["steps"] + r["judge_calls"] for r in all_trials) + sum(r["calls"] for r in audit["rows"]),
    )


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
