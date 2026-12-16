"""Reconcile private workflow traces with sanitized rows and export only counts."""

import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from head_to_head import LIMITS, MODEL
from tool_metrics import read

ROOT = Path("/out")


def inspect(row: dict) -> tuple[str, Counter]:
    folder = ROOT / row["batch"] / "automation" / row["policy"] / str(row["index"])
    trace = json.loads((folder / "trace.json").read_bytes())
    raw = json.loads((folder / "result.json").read_bytes())
    usage = json.loads((folder / "usage.json").read_bytes())
    info = trace["info"]
    config = info["config"]["agent"]
    keep = row["policy"].endswith("keep")
    if (
        any(row[key] != value for key, value in raw.items() if key != "tools")
        or info["model"] != MODEL
        or info["effort"] != "low"
        or info["model_stats"]["api_calls"] != row["steps"]
        or info["policy"] != row["policy"].removesuffix("keep")
        or info["config"]["agent_type"] != "minikwe.agent.KnowledgeAgent"
        or config["step_limit"] != LIMITS["automation"]
        or config["wall_time_limit_seconds"] != 1200
        or config["cost_limit"] != 0.25
        or not usage
        or any(
            u["role"] != "agent"
            or u["model"].lower() != MODEL.lower().split(":")[0]
            or u["limit"] != (16384 if keep else 4096)
            or u["effort"] != "low"
            for u in usage
        )
        or len(usage) != row["steps"]
        or sum(u["total_tokens"] for u in usage) != row["tokens"]
        or sum(u["cost"] for u in usage) != row["cost"]
    ):
        raise ValueError(f"Trial data or settings differ at {folder}")
    messages = trace["messages"]
    task, *followups = [i for i, m in enumerate(messages) if m["role"] == "user"]
    for i in followups:
        if row["policy"] == "progress" and messages[i].get("extra", {}).get("workflow_checkpoint"):
            continue
        previous = messages[i - 1]
        if (
            not keep
            or previous["role"] != "assistant"
            or previous.get("tool_calls")
            or previous["extra"]["usage"]["finish"] != "length"
        ):
            raise ValueError(f"Unexpected follow-up at {folder}")
    calls = [c["function"] for m in messages for c in m.get("tool_calls", [])]
    replies = [m["content"] for m in messages if m["role"] == "tool"]
    if [c["name"] for c in calls] != raw["tools"] or Counter(raw["tools"]) != row["tools"]:
        raise ValueError(f"Tool accounting differs at {folder}")
    counts = Counter(episodes=1, model_calls=len(usage), tool_calls=len(calls))
    if keep:
        counts.update(keep_counts(info, messages, usage))
    encoded = set()
    for call, reply in zip(calls, replies, strict=True):
        name = call["name"]
        counts[name + "_chars"] += len(reply)
        counts[name + "_calls"] += 1
        if keep and name == "api_schema":
            counts["api_schema_resolved"] += reply.startswith("{") and reply.endswith("}")
        if reply.startswith(("Invalid JSON.", "Truncated batch.", "Arguments must")):
            continue
        if name == "base64_encode":
            encoded.add(reply.rstrip("="))
        if name == "api_fetch":
            args = json.loads(call["arguments"])
            if keep:
                counts["reads" if args.get("method") in ("GET", "HEAD") else "other_methods"] += 1
            if args.get("method") == "POST" and str(args.get("url")).endswith("/messages/send"):
                counts["mail_requests"] += 1
                match args.get("body"):
                    case {"raw": str(raw_message)} | {"payload": {"body": {"data": str(raw_message)}}}:
                        counts["mail_matches_earlier_encoding"] += raw_message.rstrip("=") in encoded
    if keep:
        counts["read_only_episodes"] = int(not counts["other_methods"])
    return messages[task]["content"], counts


def keep_counts(info: dict, messages: list[dict], usage: list[dict]) -> Counter:
    """Verify retained context from counts alone. Reject saved reasoning fields."""
    chars = [u["reasoning_characters"] for u in usage]
    tools = {"api_search", "api_fetch", "base64_encode", "get_current_time"}
    if info["policy"] == "catalog":
        tools.add("api_schema")
    if info["policy"] == "roster":
        tools.add("review_roster")
    if info["policy"] == "discuss":
        tools.add("read_discussion")
    if (
        not info["card"]
        or not info["keep"]
        or info["limit"] != 16384
        or set(info["tools"]) != tools
        or any({"reasoning", "reasoning_content", "reasoning_details"}.intersection(m) for m in messages)
        or chars[0] != 0
        or chars != sorted(chars)
        or any(u["finish"] == "length" and a != b for u, a, b in zip(usage, chars, chars[1:]))
        or len(usage) > LIMITS["automation"]
        or sum(u["cost"] for u in usage[:-1]) >= 0.25
        or sum(u["seconds"] for u in usage[:-1]) >= 1200
    ):
        raise ValueError("Invalid keep configuration, budget, or reasoning retention")
    generated = [
        i
        for i, u in enumerate(usage[:-1])
        if u["finish"] != "length" and (u.get("completion_tokens_details") or {}).get("reasoning_tokens")
    ]
    return Counter(
        followup_calls=len(usage) - 1,
        length_reminders=sum(m["role"] == "user" for m in messages) - 1,
        calls_with_prior_reasoning=sum(n > 0 for n in chars),
        episodes_with_prior_reasoning=int(any(chars)),
        reasoning_chars_sent=sum(chars),
        completed_reasoning_followups=len(generated),
        completed_reasoning_growth=sum(chars[i + 1] > chars[i] for i in generated),
        prompt_tokens=sum(u["prompt_tokens"] for u in usage),
        generated_tokens=sum(u["completion_tokens"] for u in usage),
        reasoning_tokens=sum((u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0 for u in usage),
        cached_tokens=sum((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0 for u in usage),
        calls_with_cache_metadata=sum("cached_tokens" in (u.get("prompt_tokens_details") or {}) for u in usage),
        reached_cost_limit=int(sum(u["cost"] for u in usage) >= 0.25),
        reached_turn_limit=int(len(usage) == LIMITS["automation"]),
    )


def audit(rows: list[dict]) -> dict:
    prompts = {}
    counts = defaultdict(Counter)
    with ThreadPoolExecutor(12) as pool:
        for row, (prompt, totals) in zip(rows, pool.map(inspect, rows), strict=True):
            if prompts.setdefault(row["index"], prompt) != prompt:
                raise ValueError("Mismatched task prompts")
            counts[row["policy"]].update(totals)
    return dict(counts)


def turns(row: dict) -> tuple[int, list[dict]]:
    folder = ROOT / row["batch"] / "automation" / row["policy"] / str(row["index"])
    messages = json.loads((folder / "trace.json").read_bytes())["messages"]
    replies = [m for m in messages if m["role"] == "assistant"]
    usage_rows = json.loads((folder / "usage.json").read_bytes())
    if len(replies) != row["steps"] or [m["extra"]["usage"] for m in replies] != usage_rows:
        raise ValueError(f"Unmatched model messages at {folder}")
    stops = []
    for turn, message in enumerate(replies, 1):
        usage = message["extra"]["usage"]
        if usage["finish"] != "length":
            continue
        stops.append(
            dict(
                batch=row["batch"],
                index=row["index"],
                turn=turn,
                final_turn=turn == len(replies),
                status=row["status"],
                score=row["score"],
                tools=len(message.get("tool_calls", [])),
                visible_chars=len((message.get("content") or "").strip()),
                completion=usage["completion_tokens"],
                reasoning=(usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
            )
        )
    if len(stops) != row["length_stops"]:
        raise ValueError(f"Length stop count differs at {folder}")
    return sum(not m.get("tool_calls") for m in replies), stops


def cutoffs(batches: list[str]) -> dict:
    rows = [r for batch in batches for r in read(ROOT, batch)]
    result = {}
    with ThreadPoolExecutor(12) as pool:
        for policy in sorted({r["policy"] for r in rows}):
            group = [r for r in rows if r["policy"] == policy]
            no_tools, stops = zip(*pool.map(turns, group), strict=True)
            events = [event for trial in stops for event in trial]
            blank = [e for e in events if not e["tools"] and not e["visible_chars"]]
            only = [e for e in blank if e["completion"] == e["reasoning"] and e["completion"] > 0]
            result[policy] = dict(
                calls=sum(r["steps"] for r in group),
                no_tools=sum(no_tools),
                length=len(events),
                length_no_tools=sum(not e["tools"] for e in events),
                length_blank=len(blank),
                length_reasoning_only=len(only),
                length_reasoning_only_tokens=sum(e["completion"] for e in only),
                length_missing_reasoning=sum(e["reasoning"] is None for e in events),
                affected_indices=sorted({e["index"] for e in events}),
                events=events,
            )
    return result


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    report = {name: cutoffs(batches) for name, batches in config["groups"].items()}
    (ROOT / config["output"]).write_text(json.dumps(report, indent=2) + "\n")
