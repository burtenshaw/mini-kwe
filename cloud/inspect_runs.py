"""Summarize private trajectories inside HF Jobs. Export no task text or model responses."""

import json
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def summarize(root: Path, batch: str) -> list[dict]:
    def analyze(path: Path) -> dict:
        result = json.loads(path.read_bytes())
        messages = json.loads(path.with_name("trace.json").read_bytes())["messages"]
        usage = json.loads(path.with_name("usage.json").read_bytes())
        if result["details"].get("regrade_revision"):
            usage.extend(json.loads(path.with_name("regrade.json").read_bytes()))
        tools = Counter(result.pop("tools"))
        observations = [m["content"] for m in messages if m["role"] == "tool"]
        writes = [
            i
            for i, m in enumerate(messages)
            if any(c["function"]["name"] in ("write", "append", "export") for c in m.get("tool_calls", []))
        ]
        result.update(
            batch=batch,
            tools=dict(tools),
            efforts=dict(Counter(u.get("effort", "unknown") for u in usage if u["role"] == "agent")),
            truncations=sum("[truncated;" in o for o in observations),
            errors=sum(
                bool(re.search(r'^Tool error|^Invalid JSON|"error":\s*\{|^Unknown file', o)) for o in observations
            ),
            read_after_last_write=bool(
                writes
                and any(
                    c["function"]["name"] == "read" for m in messages[writes[-1] + 1 :] for c in m.get("tool_calls", [])
                )
            ),
            length_stops=sum(u["finish"] == "length" for u in usage),
            judge_calls=sum(u["role"] == "judge" for u in usage),
            prompt_tokens=sum(u["prompt_tokens"] for u in usage),
            generated_tokens=sum(u["completion_tokens"] for u in usage),
            seconds=round(sum(u["seconds"] for u in usage), 2),
        )
        d = result["details"]
        if "rubrics" in d:
            rubrics = d.pop("rubrics")
            d["blocks"] = len(rubrics)
            d["blocks_passed"] = sum(r["passed"] for r in rubrics)
            checks = [check[0] for r in rubrics for check in r["checks"].values()]
            d["criteria"] = len(checks)
            d["criteria_passed"] = sum(checks)
            d["files"] = len(d.pop("artifact_chars"))
            d["truncated"] = len(d["truncated"])
        return result

    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(analyze, sorted((root / batch).glob("*/*/*/result.json"))))


if __name__ == "__main__":
    root = Path("/out")
    for batch in sys.argv[1:]:
        data = summarize(root, batch)
        print(batch, len(data), flush=True)
        (root / f"{batch}.json").write_text(json.dumps(data))
