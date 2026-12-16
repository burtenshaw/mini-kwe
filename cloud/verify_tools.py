"""Recompute the tool study from de-identified rows, without access to the private traces."""

import json
from pathlib import Path
from statistics import mean

from tool_metrics import development, read, report
from web_study import ARMS as WEB_ARMS
from web_study import results as web_results
from workflow_study import ARMS, MATCHED, results

ROOT = Path("results")


def data(name: str) -> dict:
    return json.loads((ROOT / f"{name}.json").read_bytes())


def manifest(name: str) -> list[dict]:
    return [json.loads(line) for line in (ROOT / f"{name}.jsonl").read_text().splitlines()]


def office_contribution(baseline: str) -> dict:
    def by_id(arm: str) -> dict:
        return {r["task_id"]: r for r in read(ROOT, "f1boffice" + arm)}

    left, right = by_id(baseline), by_id("publisher")
    assert left.keys() == right.keys()
    both = [i for i in left if left[i]["details"]["files"] and right[i]["details"]["files"]]
    return dict(
        both_saved=len(both),
        baseline=mean(left[i]["score"] for i in both),
        publisher=mean(right[i]["score"] for i in both),
        missing_contribution=sum(right[i]["score"] - left[i]["score"] for i in left if i not in both) / len(left),
    )


def verify() -> dict:
    run = data("toolscomparison_run")
    selection = data("toolsselection")
    assert selection == run["selection"] == development(ROOT, run["development"])
    assert report(ROOT, run) == data("toolscomparison")
    assert data("toolsselection_run")["revision"] == run["trial_revision"]
    workflow = data("workflowfollowup_run")
    assert results(ROOT, workflow["prefixes"], workflow["dispatch"], workflow["matched"]) == data("workflowfollowup")
    replay = data("webfollowup_run")["prefix"]
    web = data("webfollowup")
    trace_check = web.pop("traces")
    assert web_results(ROOT, replay) == web
    groups = {
        "exploration": sorted(p.stem for p in ROOT.glob("d1*.jsonl")),
        "selection": [b for batches in run["development"].values() for b in batches],
        "confirmation": [
            prefix + suite + policy
            for suite, item in selection.items()
            for prefix in run["prefixes"][suite]
            for policy in (item["control"], item["challenger"], "upstream")
        ],
        "workflow_followup": [p + a for p in workflow["prefixes"] for a in ARMS]
        + [workflow["dispatch"] + "dispatch"]
        + [workflow["matched"] + a for a in MATCHED],
        "web_followup": [replay + arm for arm in WEB_ARMS],
    }
    summary = {}
    jobs = []
    for group, names in groups.items():
        rows = []
        for name in names:
            trials = read(ROOT, name)
            scheduled = manifest(name)

            def key(r: dict) -> tuple:
                return r["batch"], r["suite"], r["policy"], r["index"], r["revision"]

            assert sorted(map(key, scheduled)) == sorted(map(key, trials))
            rows.extend(trials)
            jobs.extend(r["job"] for r in scheduled)
        summary[group] = dict(
            trials=len(rows),
            calls=sum(r["steps"] + r["judge_calls"] for r in rows),
            tokens=sum(r["tokens"] for r in rows),
            cost=sum(r["cost"] for r in rows),
        )
    assert [s["trials"] for s in summary.values()] == [144, 238, 618, 360, 500]
    assert trace_check["trials"] == 500 and trace_check["model_calls"] == summary["web_followup"]["calls"]
    assert trace_check["prompts_per_arm"] == web["arms"]["guide"]["decisions"]
    before = {
        r["task_id"] for group in ("selection", "confirmation") for batch in groups[group] for r in read(ROOT, batch)
    }
    assert not before.intersection(r["task_id"] for r in read(ROOT, replay + "guide"))
    audit_rows = []
    for name in groups["confirmation"]:
        if "office" not in name:
            continue
        audit = data(name + "audit")["rows"]
        assert sorted((r["policy"], r["index"], r["original"]) for r in audit) == sorted(
            (r["policy"], r["index"], r["score"]) for r in read(ROOT, name)
        )
        jobs.extend(r["job"] for r in manifest(name + "audit"))
        audit_rows.extend(audit)
    assert len(audit_rows) == 96
    summary["audit"] = dict(
        trials=len(audit_rows), **{k: sum(r[k] for r in audit_rows) for k in ("cost", "tokens", "calls")}
    )
    traces = data("toolstraces")
    assert (
        traces["trials"] == summary["confirmation"]["trials"]
        and traces["model_calls"] == summary["confirmation"]["calls"]
    )
    assert len(jobs) == len(set(jobs)) == 1956
    summary["office_diagnostics"] = {p: office_contribution(p) for p in ("checkpoint", "upstream")}
    return summary


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
