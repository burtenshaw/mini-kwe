"""Describe tool outcomes and matched judge changes without exporting prompts, files or verdict text."""

import json
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from office_keep_report import ROOT, digest
from office_round_traces import PATTERNS
from office_tables_report import ARMS
from tool_metrics import read

FAILURES = {
    "Tool error: no such column": "missing_column",
    "Tool error: no such table": "missing_table",
    "Tool error: Choose a table ID": "unknown_id",
    "Tool error: 'offset'": "missing_offset",
    "Tool error:": "other_tool_error",
    "Set text to empty": "nonempty_text",
    "Use an object": "invalid_queries",
    "CSV takes one": "multiple_csv_queries",
    "Result too large": "size_limit",
    "Invalid JSON": "invalid_json",
    "Include a [[title]]": "missing_marker",
    "Truncated batch": "truncated",
}


def examine(row: dict) -> tuple[Counter, dict]:
    folder = ROOT / row["batch"] / "office" / row["policy"] / str(row["index"])
    messages = json.loads((folder / "trace.json").read_bytes())["messages"]
    blocks = json.loads((folder / "result.json").read_bytes())["details"]["rubrics"]
    verdicts = {k: v for block in blocks for k, v in block["checks"].items()}
    counts = Counter()
    saved, tables, columns = set(), set(), set()
    calls = {}
    for m in messages:
        calls.update({c["id"]: c["function"] for c in m.get("tool_calls", [])})
        if m["role"] != "tool":
            continue
        action, text = calls[m["tool_call_id"]], m["content"]
        name = action["name"]
        if name == "inventory" and text.startswith("{") and "[truncated;" not in text:
            for entry in json.loads(text).get("tables", {}).values():
                if len(entry.get("columns", [])) >= 49:
                    columns.add(entry["columns"][48].casefold())
        if name in ("schema", "export"):
            outcome = next((v for k, v in FAILURES.items() if text.startswith(k)), "other")
            if text.startswith("Saved ") or name == "schema" and text.startswith("{"):
                outcome = "success"
            counts[name + "_" + outcome] += 1
        if name in ("query", "export") and not text.startswith(("Invalid JSON", "Truncated batch")):
            sql = action["arguments"].casefold()
            tables.update(re.findall(r"\bt\d+\b", sql))
            counts["references_column_49"] += any(c in sql for c in columns)
        if name in ("write", "export") and text.startswith("Saved "):
            key = json.loads(action["arguments"])["name"]
            counts["replaced_output"] += key in saved
            saved.add(key)
        if name == "evidence" and text.startswith("No matches"):
            counts["empty_evidence"] += 1
    counts["table_ids_mentioned"] = len(tables)
    return counts, verdicts


def report(config: dict) -> dict:
    traces = {p: Counter() for p in ARMS}
    grades, cases = {}, {}
    for batch, expected in config["exports"].items():
        rows = read(ROOT, batch)
        if digest(rows) != expected:
            raise ValueError(f"Unmatched export {batch}")
        with ThreadPoolExecutor(10) as pool:
            for r, (counts, verdicts) in zip(rows, pool.map(examine, rows), strict=True):
                i, p = r["index"], r["policy"]
                traces[p].update(counts)
                grades[batch, i, p] = verdicts
                if i in config["focus"]:
                    cases.setdefault(i, {})[batch + "_" + p] = counts
    outcomes = {}
    for i in sorted({i for _, i, _ in grades}):
        totals = Counter()
        for change in ("gained", "lost"):
            keys, mentions = Counter(), Counter()
            negative, positive = ARMS if change == "gained" else reversed(ARMS)
            for batch in config["exports"]:
                for key, (passed, reason) in grades[batch, i, negative].items():
                    if not passed and grades[batch, i, positive][key][0]:
                        keys[key] += 1
                        mentions.update(k for k, pattern in PATTERNS.items() if re.search(pattern, reason, re.I))
            totals[change] = sum(keys.values())
            totals[change + "_twice"] = sum(n == 2 for n in keys.values())
            if i in cases:
                cases[i][change + "_mentions"] = mentions
        outcomes[i] = totals
    return dict(tools=traces, changes=outcomes, totals=sum(outcomes.values(), Counter()), focus=cases)


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    (ROOT / config["output"]).write_text(json.dumps(report(config), indent=2) + "\n")
