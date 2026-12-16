"""Audit matched inputs, model accounting and tool behavior inside the private HF volume."""

import gzip
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from head_to_head import LIMITS, MODEL
from tool_metrics import read
from tools_study import CONFIRM, CONTROLS

ROOT = Path("/out")


def audit(trials: tuple[dict, ...]) -> dict:
    upstream, reference, candidate, *others = trials
    suite, index = candidate["suite"], candidate["index"]
    prompts = {}
    counts = Counter()
    for row in trials:
        policy = row["policy"]
        folder = ROOT / row["batch"] / suite / policy / str(index)
        tr = json.loads((folder / "trace.json").read_bytes())
        info = tr["info"]
        agent = info["config"]["agent"]
        expected = (
            "minisweagent.agents.default.DefaultAgent" if policy == "upstream" else "minikwe.agent.KnowledgeAgent"
        )
        if (
            info["model"] != MODEL
            or info["policy"] != policy
            or info["config"]["agent_type"] != expected
            or agent["step_limit"] != LIMITS[suite]
            or agent["wall_time_limit_seconds"] != 1200
            or agent["cost_limit"] != 0.25
        ):
            raise ValueError(f"Trial settings differ at {folder}")
        usage = json.loads((folder / "usage.json").read_bytes())
        if row["details"].get("regrade_revision"):
            usage += json.loads((folder / "regrade.json").read_bytes())
        if (
            not usage
            or any(u["model"].lower() != MODEL.lower().split(":")[0] or u["limit"] != 4096 for u in usage)
            or sum(u["total_tokens"] for u in usage) != row["tokens"]
            or sum(u["role"] == "agent" for u in usage) != row["steps"]
        ):
            raise ValueError(f"Usage mismatch at {folder}")
        for u in usage:
            expected_effort = "none" if suite == "automation" or u["role"] == "judge" else "low"
            if u["effort"] != expected_effort:
                if policy != "publisher" or u["effort"] != "none":
                    raise ValueError(f"Unexpected reasoning setting at {folder}")
                counts["draft_calls"] += 1
        counts["trials"] += 1
        counts["model_calls"] += len(usage)
        messages = tr["messages"]
        prompts[policy] = [b["content"] for a, b in zip(messages, messages[1:]) if a["role"] == "system"]
        if policy == candidate["policy"]:
            obs = [m["content"] for m in messages if m["role"] == "tool"]
            for name in ("write_cells", "send_email", "export", "evidence", "recall", "locate", "inspect"):
                counts[name + "_episodes"] += int(name in row["tools"])
            counts["saved_by_export"] += sum(o.startswith("Saved ") and " Data rows " in o for o in obs)
            counts["duplicate_mail_blocks"] += sum(o.startswith("This message was already sent.") for o in obs)
    a, b, c = (prompts[t["policy"]] for t in (upstream, reference, candidate))
    if len(a) != len(candidate["details"].get("actions", [None])) or any(y not in x for x, y in zip(a, b, strict=True)):
        raise ValueError(f"Reference input mismatch at {folder}")
    counts["prompts_per_arm"] += len(a)
    if suite in ("web", "replay"):
        if suite == "web":
            task = json.loads((ROOT / "web" / f"{index}.json").read_bytes())
        else:
            task = json.loads(gzip.decompress((ROOT / "replay" / f"{index}.json.gz").read_bytes()))
        if task["annotation_id"] != candidate["task_id"]:
            raise ValueError("Wrong snapshot")
        variants = [prompts[t["policy"]] for t in others]
        for i, messages in enumerate(zip(b, c, *variants, strict=True)):
            history = "\n".join(task.get("action_reprs", [])[:i])
            if any(t not in m for m in messages for t in (task["confirmed_task"], task["website"], history)):
                raise ValueError(f"Goal or past actions mismatch at {folder}")
    elif b != c:
        raise ValueError(f"Task prompt mismatch at {folder}")
    if suite == "office":
        counts["rescued_empty"] += int(not reference["details"]["files"] and candidate["details"]["files"] > 0)
        counts["new_empty"] += int(reference["details"]["files"] > 0 and not candidate["details"]["files"])
    return counts


def run(config: dict) -> dict:
    rows = []
    for suite, item in config["selection"].items():
        for prefix in config["prefixes"][suite]:
            cohorts = []
            for arm in ("upstream", CONTROLS[suite], item["challenger"]):
                items = sorted(read(ROOT, prefix + suite + arm), key=lambda r: r["index"])
                if [r["index"] for r in items] != sorted(CONFIRM[suite]) or {r["revision"] for r in items} != {
                    config["trial_revision"]
                }:
                    raise ValueError("Unmatched cohort")
                cohorts.append(items)
            rows.extend(zip(*cohorts, strict=True))
    with ThreadPoolExecutor(14) as pool:
        return dict(sum(pool.map(audit, rows), Counter()))


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    (ROOT / config["output"]).write_text(json.dumps(run(config), indent=2) + "\n")
