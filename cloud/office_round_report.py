"""Recompute paired office scores and audit private traces inside HF Jobs."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from analysis import compare
from head_to_head import MODEL
from tool_metrics import read


def audit(root: Path, row: dict) -> tuple[str, Counter]:
    folder = root / row["batch"] / "office" / row["policy"] / str(row["index"])
    trace = json.loads((folder / "trace.json").read_bytes())
    calls = json.loads((folder / "usage.json").read_bytes())
    if row["details"].get("regrade_revision"):
        calls.extend(json.loads((folder / "regrade.json").read_bytes()))
    info = trace["info"]
    limits = info["config"]["agent"]
    keep = row["policy"].endswith("keep")
    if (
        info["model"] != MODEL
        or info["policy"] != row["policy"].removesuffix("keep")
        or bool(info.get("keep")) != keep
        or (keep and (not info["card"] or info["limit"] != 16384))
        or (keep and ("revise" in info["tools"]) != (info["policy"] in {"auditor", "surveyor", "scribe"}))
        or info["config"]["agent_type"] != "minikwe.agent.KnowledgeAgent"
        or limits["step_limit"] != 32
        or limits["wall_time_limit_seconds"] != 1200
        or limits["cost_limit"] != 0.25
        or len(calls) != row["steps"] + row["judge_calls"]
        or sum(c["total_tokens"] for c in calls) != row["tokens"]
        or sum(c["cost"] for c in calls) != row["cost"]
        or any(
            c["model"].lower() != MODEL.lower().split(":")[0]
            or c["limit"] != (16384 if keep and c["role"] == "agent" else 4096)
            for c in calls
        )
    ):
        raise ValueError(f"Trial settings or accounting mismatch in {folder}")
    counts = Counter(
        trials=1,
        calls=len(calls),
        cutoffs=0,
        cutoffs_no_tools=0,
        cutoffs_empty=0,
        cutoffs_with_reasoning_usage=0,
        cutoff_reasoning_tokens=0,
        reasoning_only_cutoffs=0,
        reasoning_only_tokens=0,
    )
    reopened = {}
    turn = 0
    tools = {}
    invalid = set()
    observed_counts = False
    for m in trace["messages"]:
        if "reasoning" in m or "reasoning_content" in m:
            raise ValueError(f"Unexpected stored reasoning in {folder}")
        if m["role"] == "assistant":
            usage = calls[turn]
            draft = (turn >= 14 and not reopened) or (turn and calls[turn - 1]["finish"] == "length")
            if usage["role"] != "agent" or usage["effort"] != ("none" if draft else "low"):
                raise ValueError(f"Unexpected agent effort in {folder}")
            if keep:
                sent = usage["reasoning_characters"]
                previous = calls[turn - 1]["reasoning_characters"] if turn else 0
                if (
                    sent < previous
                    or ((not turn or calls[turn - 1]["finish"] == "length") and sent != previous)
                    or m["extra"]["usage"] != usage
                ):
                    raise ValueError(f"Unexpected reasoning history in {folder}")
                counts["agent_calls"] += 1
                counts["calls_with_reasoning_history"] += sent > 0
                counts["reasoning_characters_sent"] += sent
                counts["agent_cost"] += usage["cost"]
                counts["agent_tokens"] += usage["total_tokens"]
                counts["agent_prompt_tokens"] += usage["prompt_tokens"]
                counts["agent_generated_tokens"] += usage["completion_tokens"]
                counts["agent_seconds"] += usage["seconds"]
            counts["no_tool_calls"] += not m.get("tool_calls")
            if usage["finish"] == "length":
                counts["cutoffs"] += 1
                counts["cutoffs_no_tools"] += not m.get("tool_calls")
                counts["cutoffs_empty"] += not (m.get("tool_calls") or m.get("content", "").strip())
                details = usage.get("completion_tokens_details") or {}
                reasoning = details.get("reasoning_tokens", usage.get("reasoning_tokens"))
                if reasoning is not None:
                    counts["cutoffs_with_reasoning_usage"] += 1
                    counts["cutoff_reasoning_tokens"] += reasoning
                    if reasoning == usage["completion_tokens"] and reasoning:
                        counts["reasoning_only_cutoffs"] += 1
                        counts["reasoning_only_tokens"] += reasoning
            tools.update({c["id"]: c["function"] for c in m.get("tool_calls", [])})
            turn += 1
        if m["role"] == "tool":
            tool = tools[m["tool_call_id"]]
            name = tool["name"]
            if keep and m["content"].startswith("Invalid JSON."):
                counts["invalid_json"] += 1
                counts["invalid_write_json"] += name == "write"
                counts["repeated_invalid_json"] += tool["arguments"] in invalid
                invalid.add(tool["arguments"])
            observed_counts |= name == "inventory" and '"value_counts":' in m["content"]
            if name in ("query", "export") and m["content"].startswith("Tool error: no such column"):
                counts[name + "_missing_column"] += 1
            if m["content"].startswith("Saved "):
                if keep and not reopened:
                    counts["saved_by_turn_ten"] = int(turn <= 10)
                reopened[json.loads(tool["arguments"])["name"]] = False
                counts["saved_by_" + name] += 1
            elif name == "read" and " characters, offset " in m["content"][:60]:
                filename = json.loads(tool["arguments"])["name"]
                if filename in reopened:
                    reopened[filename] = True
    if turn != row["steps"] or any(u["role"] != "judge" or u["effort"] != "none" for u in calls[turn:]):
        raise ValueError(f"Unexpected judge usage in {folder}")
    if keep:
        counts["judge_cutoffs"] = sum(u["finish"] == "length" for u in calls[turn:])
        if (
            sum(u["cost"] for u in calls[: turn - 1]) >= limits["cost_limit"]
            or counts["agent_cost"] != info["model_stats"]["instance_cost"]
            or turn > limits["step_limit"]
            or any("reasoning_characters" in u for u in calls[turn:])
        ):
            raise ValueError(f"Exceeded the pre-call limits in {folder}")
        counts["agent_cost_at_limit"] = int(counts["agent_cost"] >= limits["cost_limit"])
        counts["turns_at_limit"] = int(turn == limits["step_limit"])
    counts["saw_value_counts"] = int(observed_counts)
    if len(reopened) != row["details"]["files"]:
        raise ValueError(f"File inventory mismatch in {folder}")
    counts["outputs_reopened_after_last_save"] = sum(reopened.values())
    return trace["messages"][1]["content"], counts


def report(root: Path, config: dict, *, private: bool = False) -> dict:
    phase, groups, arms = config["phase"], config["groups"], config["arms"]
    fixtures = config["fixtures"]
    indices = fixtures[phase]
    dev = phase == "development"
    if (
        (config["split"] == "main") != (phase == "auxiliary")
        or len(set(arms)) != len(arms)
        or arms[0] != "publisher"
        or sorted(fixtures["development"] + fixtures["retest"]) != list(range(63))
    ):
        raise ValueError("Invalid office configuration")
    rows = []
    for n, (batch, ids) in enumerate(groups.items()):
        trials = read(root, batch)
        expected = [(i, p) for i in ids for p in arms]
        if sorted((r["index"], r["policy"]) for r in trials) != sorted(expected):
            raise ValueError(f"Incomplete or duplicated batch {batch}")
        for r in trials:
            details = r["details"]
            if (
                r["revision"] != config["revision"]
                or details["split"] != config["split"]
                or details["revision"] != fixtures["dataset_revision"]
                or details["protocol"] != "hf-text-batched-v1"
                or details["requires_search"]
                or r["suite"] != "office"
            ):
                raise ValueError(f"Wrong trial settings in {batch}")
            rows.append(dict(r, replicate=n if dev else 0))
    stats = {}
    contrasts = {}
    for challenger in arms[1:]:
        paired = compare(
            [r for r in rows if r["policy"] in ("publisher", challenger)],
            {"office": dict(holdout=indices)},
            {"office": dict(challenger=challenger)},
            baseline="publisher",
            repeats=2 if dev else 1,
        )["office"]
        stats["publisher"] = paired["publisher"]
        stats[challenger] = paired["candidate"]
        contrasts[challenger] = dict(score=paired["paired"], perfect=paired["strict"])
    choice = max(arms[1:], key=lambda p: (stats[p]["score"], -stats[p]["tokens"]))
    result = dict(revision=config["revision"], challenger=choice, stats=stats, contrasts=contrasts)
    for arm in arms:
        sample = [r for r in rows if r["policy"] == arm]
        stats[arm]["tools"] = sum((Counter(r["tools"]) for r in sample), Counter())
        stats[arm]["criterion_fraction"] = mean(
            r["details"]["criteria_passed"] / r["details"]["criteria"] for r in sample
        )
    if private:
        prompts = {}
        traces = {arm: Counter() for arm in arms}
        keys = ("cutoffs", "cutoffs_no_tools", "cutoffs_empty", "reasoning_only_cutoffs")
        affected = {arm: {k: set() for k in keys} for arm in arms}
        with ThreadPoolExecutor(12) as pool:
            for r, (prompt, counts) in zip(rows, pool.map(lambda row: audit(root, row), rows), strict=True):
                if not prompt or prompts.setdefault(r["index"], prompt) != prompt:
                    raise ValueError("Task text mismatch")
                traces[r["policy"]].update(counts)
                for key in keys:
                    if counts[key]:
                        affected[r["policy"]][key].add(r["index"])
        result["traces"] = {
            arm: dict(traces[arm], indices={k: sorted(ids) for k, ids in affected[arm].items()}) for arm in arms
        }
    return result


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    root = Path("/out")
    (root / config["output"]).write_text(json.dumps(report(root, config, private=True), indent=2) + "\n")
