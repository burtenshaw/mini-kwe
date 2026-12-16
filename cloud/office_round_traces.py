"""Diagnose the previous JobBench development runs inside the private HF volume."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from tool_metrics import read
from tools_study import DEV

ROOT = Path("/out")
PATTERNS = {
    "numbers": r"\d|percent|number|amount|calcula|total|count|quantit",
    "evidence": r"\bcit|source|evidence|reference|support|verif|page|link|basis|justifi|rationale",
    "precision": r"explicit|exact|specifi|detail|breakdown|expla|defin|how|reason",
    "missing": r"miss|omit|absent|lack|not (include|provide|state|mention|list|contain|show|cover)|no ",
    "format": r"format|file|sheet|table|column|row|header|chart",
    "disagreement": r"wrong|incorrect|mismatch|instead|contradict|inaccura|conflict|discrep|different",
}


def figures(text: str) -> set[str]:
    return set(re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", text.replace(",", ""))) - {str(i) for i in range(10)}


def summarize(batch: str) -> dict:
    totals = Counter()
    failures = Counter()
    saved = Counter()
    for i in DEV["office"]:
        folder = ROOT / batch / "office" / batch.split("office")[1] / str(i)
        details = json.loads((folder / "result.json").read_bytes())["details"]
        messages = json.loads((folder / "trace.json").read_bytes())["messages"]
        totals["tasks"] += 1
        if not details["artifact_chars"]:
            totals["empty"] += 1
            continue
        outputs = details["artifact_chars"]
        saved.update(Path(name).suffix.lower() for name in outputs)
        calls = [c["function"] for m in messages for c in m.get("tool_calls", [])]
        reads = [c["arguments"] for c in calls if c["name"] == "read"]
        totals["outputs_never_read"] += sum(not any(name in r for r in reads) for name in outputs)
        totals["files"] += len(outputs)
        observations = [m["content"] for m in messages if m["role"] == "tool"]
        writes = [c["arguments"] for c in calls if c["name"] in ("write", "append", "export")]
        visible = figures("\n".join(observations))
        drafted = figures("\n".join(writes))
        totals["extra_saves"] += max(0, sum(t.startswith("Saved ") for t in observations) - len(outputs))
        totals["length_stops"] += sum(
            m["extra"]["usage"]["finish"] == "length" for m in messages if m["role"] == "assistant"
        )
        totals["empty_searches"] += sum(t.startswith("No matches") for t in observations)
        totals["overwrites"] += sum(
            max(0, sum(f'"{name}"' in c["arguments"] for c in calls if c["name"] in ("write", "export")) - 1)
            for name in outputs
        )
        totals["small_files"] += sum(size < 1000 for size in outputs.values())
        totals["characters"] += sum(outputs.values())
        for rubric in details["rubrics"]:
            misses = [reason for passed, reason in rubric["checks"].values() if not passed]
            totals["blocks"] += 1
            totals["lost_blocks"] += bool(misses)
            totals["single_miss_blocks"] += len(misses) == 1
            totals["lost_criteria"] += len(misses)
            for reason in misses:
                failures.update(label for label, rgx in PATTERNS.items() if re.search(rgx, reason, re.I))
                numbers = figures(reason)
                totals["failures_with_figures"] += bool(numbers)
                totals["figure_visible_but_not_drafted"] += bool(numbers & visible - drafted)
                totals["figure_never_seen_or_drafted"] += bool(numbers - visible - drafted)
    return dict(submissions=totals, formats=saved, failure_mentions=failures)


def errors(groups: dict, arms: list[str]) -> dict:
    counts = {p: Counter() for p in arms}
    for batch in groups:
        for r in read(ROOT, batch):
            folder = ROOT / batch / "office" / r["policy"] / str(r["index"])
            messages = json.loads((folder / "trace.json").read_bytes())["messages"]
            tools, invalid = {}, set()
            totals = counts[r["policy"]]
            totals["episodes"] += 1
            totals["errors"] += r["errors"]
            if r["tokens"] >= 1_000_000:
                totals["million_token_episodes"] += 1
                totals["million_token_total"] += r["tokens"]
            for m in messages:
                tools.update({c["id"]: c["function"] for c in m.get("tool_calls", [])})
                if m["role"] != "tool" or not m["content"].startswith("Invalid JSON"):
                    continue
                f = tools[m["tool_call_id"]]
                totals["invalid_json"] += 1
                totals["invalid_write_json"] += f["name"] == "write"
                totals["repeated_invalid_json"] += f["arguments"] in invalid
                totals["invalid_writes_without_submission"] += f["name"] == "write" and not r["details"]["files"]
                invalid.add(f["arguments"])
            totals["episodes_with_invalid_json"] += bool(invalid)
    return counts


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    if "groups" in config:
        summary = errors(config["groups"], config["arms"])
    else:
        summary = {batch: summarize(batch) for batch in config["batches"]}
    (ROOT / config["output"]).write_text(json.dumps(summary, indent=2) + "\n")
