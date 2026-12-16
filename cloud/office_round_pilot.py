"""Audit the small-draft pilot on the original Easy development partition only."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from analysis import compare, paired
from office_round_report import audit
from office_round_traces import ROOT
from tool_metrics import read
from tools_study import DEV


def inspect(row: dict) -> tuple[str, Counter]:
    from minikwe.office_round import guide_draft

    prompt, counts = audit(ROOT, row)
    folder = ROOT / row["batch"] / "office" / row["policy"] / str(row["index"])
    messages = json.loads((folder / "trace.json").read_bytes())["messages"]
    actions = {}
    turn = 0
    saved = False
    for i, message in enumerate(messages):
        if message["role"] == "assistant":
            if row["policy"] == "scribe":
                prefix = messages[:i]
                guide_draft(prefix)
                counts["inferred_reminders"] += len(prefix) > i
            turn += 1
            actions.update({c["id"]: c["function"]["name"] for c in message.get("tool_calls", [])})
        if message["role"] == "tool":
            if not saved and message["content"].startswith("Saved "):
                counts["saved_by_turn_ten"] = int(turn <= 10)
                saved = True
            if message["content"].startswith("Invalid JSON."):
                counts["invalid_json"] += 1
                counts["invalid_write_json"] += actions[message["tool_call_id"]] == "write"
    counts["malformed_write_tasks"] = int(counts["invalid_write_json"] > 0)
    return prompt, counts


def pilot(config: dict) -> dict:
    rows = read(ROOT, config["batch"])
    if any(
        r["revision"] != config["trial_revision"] or r["details"]["split"] != "easy" or r["details"]["requires_search"]
        for r in rows
    ):
        raise ValueError("Unexpected trial archive or fixture")
    result = compare(
        rows, {"office": dict(holdout=DEV["office"])}, {"office": dict(challenger="scribe")}, baseline="surveyor"
    )["office"]
    result["scribe"] = result.pop("candidate")
    counts = {p: {} for p in ("surveyor", "scribe")}
    prompts = {}
    with ThreadPoolExecutor(8) as pool:
        for r, (prompt, info) in zip(rows, pool.map(inspect, rows), strict=True):
            if not prompt or prompts.setdefault(r["index"], prompt) != prompt:
                raise ValueError("Unmatched task text")
            counts[r["policy"]][r["index"]] = info
    for policy, trials in counts.items():
        total = Counter(invalid_json=0, invalid_write_json=0, inferred_reminders=0, saved_by_turn_ten=0)
        for trial in trials.values():
            total.update(trial)
        result[policy]["traces"] = dict(total)
        for key in ("cutoffs", "cutoffs_no_tools", "reasoning_only_cutoffs", "invalid_write_json"):
            result[policy]["traces"][key + "_indices"] = sorted(i for i, row in trials.items() if row[key])
    left, right = [[arm[i] for i in sorted(DEV["office"])] for arm in counts.values()]
    result["saved_by_turn_ten"] = paired(left, right, "saved_by_turn_ten")
    malformed = paired(left, right, "malformed_write_tasks")
    result["malformed_write_tasks"] = {key: malformed[key] for key in ("delta", "interval")}
    return result


if __name__ == "__main__":
    sys.path.insert(0, "src")
    config = json.loads(sys.argv[1])
    (ROOT / config["output"]).write_text(json.dumps(pilot(config), indent=2) + "\n")
