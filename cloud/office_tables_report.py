"""Audit the two Easy table-tool repeats and compare individual criterion decisions inside HF."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from statistics import mean

from analysis import compare, fixture, paired
from inspect_runs import summarize
from office_keep_report import REFERENCE, ROOT, digest, inspect
from tool_metrics import read

ARMS = ("publisherkeep", "tableskeep")


def trace(row: dict) -> tuple[str, Counter, list[dict]]:
    prompt, counts = inspect(row)
    folder = ROOT / row["batch"] / "office" / row["policy"] / str(row["index"])
    trajectory = json.loads((folder / "trace.json").read_bytes())
    candidate = row["policy"] == ARMS[1]
    if ("schema" in trajectory["info"]["tools"]) != candidate:
        raise ValueError(f"Incorrect tools in {folder}")
    actions = {}
    for message in trajectory["messages"]:
        actions.update({c["id"]: c["function"]["name"] for c in message.get("tool_calls", [])})
        if message["role"] != "tool":
            continue
        name, text = actions[message["tool_call_id"]], message["content"]
        if name == "inventory":
            counts["inventory_calls"] += 1
            counts["inventory_characters"] += len(text)
            counts["inventory_truncated"] += "[truncated;" in text
            if candidate and text.startswith("{"):
                listing = json.loads(text)
                entries = listing.get("tables", {}).values()
                counts["compact_inventory"] += "more" in listing
                counts["saw_text_table"] = max(counts["saw_text_table"], int(any("header" in t for t in entries)))
                counts["saw_headerless"] = max(
                    counts["saw_headerless"], int(any(t.get("header") is False for t in entries))
                )
        if name == "schema" and text.startswith("{"):
            meta = json.loads(text.partition("\n")[0])
            counts["schema_pages"] += 1
            counts["schema_continuations"] += meta["offset"] > 0
            counts["schema_more"] += meta["next_offset"] is not None
        if name in ("query", "export"):
            counts["missing_table"] += text.startswith("Tool error: no such table")
            counts["missing_column"] += text.startswith("Tool error: no such column")
            counts["query_with_rows"] += name == "query" and text.startswith('{"columns":') and '"rows": []' not in text
    if counts["cutoffs"] + counts["judge_cutoffs"] != row["length_stops"] or (
        candidate and counts["inventory_truncated"]
    ):
        raise ValueError(f"Incomplete usage or inventory in {folder}")
    counts["schema_episodes"] = int(bool(counts["schema_pages"]))
    counts["episodes_missing_table"] = int(bool(counts["missing_table"]))
    counts["episodes_missing_column"] = int(bool(counts["missing_column"]))
    return prompt, counts, json.loads((folder / "result.json").read_bytes())["details"]["rubrics"]


def transitions(a: list[dict], b: list[dict]) -> Counter:
    outcomes = Counter()
    for old, new in zip(a, b, strict=True):
        if old["weight"] != new["weight"] or old["checks"].keys() != new["checks"].keys():
            raise ValueError("Unmatched rubric criteria")
        if old["passed"] != new["passed"]:
            outcomes["blocks_gained" if new["passed"] else "blocks_lost"] += 1
        for key, verdict in old["checks"].items():
            before, after = verdict[0], new["checks"][key][0]
            if before != after:
                outcomes["criteria_gained" if after else "criteria_lost"] += 1
            elif not before:
                outcomes["criteria_missed_by_both"] += 1
    return outcomes


def aggregate(rows: list[dict], ids: list[int]) -> dict:
    sample = [r for r in rows if r["index"] in ids]
    result = compare(
        sample, {"office": dict(holdout=ids)}, {"office": dict(challenger=ARMS[1])}, baseline=ARMS[0], repeats=2
    )["office"]
    result[ARMS[1]] = result.pop("candidate")
    result["judgments"] = sum((r["changes"] for r in sample if r["policy"] == ARMS[1]), Counter())
    averages = []
    for arm in ARMS:
        trials = [r for r in sample if r["policy"] == arm]
        counts = Counter()
        for row in trials:
            counts.update(row["trace"])
        result[arm].update(
            tools=sum((Counter(r["tools"]) for r in trials), Counter()),
            traces=counts,
            zero_scores=sum(r["score"] == 0 for r in trials),
            regrades=sum("regrade_revision" in r["details"] for r in trials),
            cutoff_indices=sorted({r["index"] for r in trials if r["trace"]["cutoffs"]}),
        )
        averages.append([{k: mean(r[k] for r in trials if r["index"] == i) for k in ("cost", "tokens")} for i in ids])
    result["cost_difference"] = paired(*averages, "cost")
    result["token_difference"] = paired(*averages, "tokens")
    return result


def report(config: dict) -> dict:
    reference = {r["index"]: r for r in read(ROOT, REFERENCE)}
    if sorted(reference) != config["indices"] or len(reference) != 32:
        raise ValueError("Unexpected Easy sample")
    rows = []
    for n, b in enumerate(config["batches"]):
        trials = read(ROOT, b)
        if digest(trials) != config["exports"][b] or digest(summarize(ROOT, b)) != config["exports"][b]:
            raise ValueError(f"Export or raw trace mismatch in {b}")
        for row in trials:
            old = reference[row["index"]]
            if (
                row["revision"] != config["trial_revision"]
                or row["task_id"] != old["task_id"]
                or fixture("office", row["details"]) != fixture("office", old["details"])
                or row["details"]["split"] != "easy"
                or row["details"]["requires_search"]
            ):
                raise ValueError(f"Unmatched fixture in {b}")
            rows.append(dict(row, replicate=n))
    prompts, grades = {}, {}
    with ThreadPoolExecutor(10) as pool:
        for row, (prompt, counts, blocks) in zip(rows, pool.map(trace, rows), strict=True):
            i = row["index"]
            if not prompt or prompts.setdefault(i, prompt) != prompt:
                raise ValueError("Mismatched task text")
            grades[row["batch"], i, row["policy"]] = blocks
            row["trace"] = counts
    for r in rows:
        if r["policy"] == ARMS[1]:
            r["changes"] = transitions(*(grades[r["batch"], r["index"], p] for p in ARMS))
    tasks = []
    for i in sorted(reference):
        sample = [r for r in rows if r["index"] == i]
        item = dict(index=i, judgments=sum((r["changes"] for r in sample if r["policy"] == ARMS[1]), Counter()))
        for p in ARMS:
            trials = [r for r in sample if r["policy"] == p]
            item[p] = dict(
                score=mean(r["score"] for r in trials),
                criteria_passed=sum(r["details"]["criteria_passed"] for r in trials),
                criteria=sum(r["details"]["criteria"] for r in trials),
            )
            if i in config["focus"]:
                item[p].update(
                    tools=sum((Counter(r["tools"]) for r in trials), Counter()),
                    traces=sum((r["trace"] for r in trials), Counter()),
                )
        tasks.append(item)
    return dict(
        trial_revision=config["trial_revision"],
        all=aggregate(rows, sorted(reference)),
        focus=aggregate(rows, config["focus"]),
        others=aggregate(rows, sorted(set(reference) - set(config["focus"]))),
        tasks=tasks,
    )


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    (ROOT / config["output"]).write_text(json.dumps(report(config), indent=2) + "\n")
