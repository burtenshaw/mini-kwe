"""Inspect episodes with a response cutoff, a limit exit or zero credit on HF."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from office_keep_report import ARMS, ROOT, digest
from tool_metrics import read


def diagnose(row: dict) -> dict:
    item = {key: row[key] for key in ("batch", "policy", "index", "status", "score", "steps")}
    folder = ROOT / row["batch"] / "office" / row["policy"] / str(row["index"])
    messages = json.loads((folder / "trace.json").read_bytes())["messages"]
    details = row["details"]
    saved, cut, malformed, calls = [], [], [], {}
    errors = Counter()
    queries = Counter()
    empty_inventory = False
    turn = 0
    for m in messages:
        if m["role"] == "assistant":
            turn += 1
            if m["extra"]["usage"]["finish"] == "length":
                cut.append(turn)
            calls.update({c["id"]: c["function"]["name"] for c in m.get("tool_calls", [])})
            previous_empty = empty_inventory
        if m["role"] != "tool":
            continue
        name, text = calls[m["tool_call_id"]], m["content"]
        if name == "inventory" and '"tables": {}' in text:
            empty_inventory = True
        if name == "query":
            queries["calls"] += 1
            queries["after_empty_inventory"] += previous_empty
            if text.startswith("Tool error: no such table"):
                queries["missing_table"] += 1
                queries["missing_after_empty"] += previous_empty
        if text.startswith("Saved "):
            saved.append(turn)
        if text.startswith("Invalid JSON."):
            malformed.append([turn, name])
        if text.startswith(("No matches", "Already tried.", "Tool error:", "Unknown file.")) or '"rows": []' in text:
            errors[name] += 1
    queries["empty_inventory_episodes"] = int(empty_inventory)
    queries["episodes_missing_after_empty"] = int(queries["missing_after_empty"] > 0)
    return dict(
        item,
        queries=queries,
        cutoffs=cut,
        saved=saved,
        invalid_json=malformed,
        unsuccessful_lookups=errors,
        files=details["files"],
        criteria=details["criteria"],
        passed=details["criteria_passed"],
        blocks=details["blocks"],
        blocks_passed=details["blocks_passed"],
    )


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    rows = []
    for batch, expected in config["exports"].items():
        sample = read(ROOT, batch)
        if digest(sample) != expected:
            raise ValueError(f"Unmatched export {batch}")
        rows.extend(sample)
    zero = {r["index"] for r in rows if not r["score"]}
    selected = [r for r in rows if r["index"] in zero or r["length_stops"] or r["status"] != "Submitted"]
    with ThreadPoolExecutor(8) as pool:
        if config.get("queries"):
            result = {p: Counter() for p in ARMS}
            result["zero_score_tasks"] = []
            for record in pool.map(diagnose, rows):
                result[record["policy"]].update(record["queries"])
                if record["index"] in zero:
                    result["zero_score_tasks"].append(
                        {key: record[key] for key in ("batch", "policy", "index", "queries")}
                    )
        else:
            result = list(pool.map(diagnose, selected))
            for record in result:
                record.pop("queries")
    (ROOT / config["output"]).write_text(json.dumps(result, indent=2) + "\n")
