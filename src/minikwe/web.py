"""Offline Mind2Web first-action evaluation. Never sends a request to the recorded site."""

import gzip
import json
import re
from pathlib import Path
from statistics import mean

from lxml import html

from minikwe.agent import tool
from minikwe.navigation import Page


def candidates(row: dict) -> dict[str, str]:
    ids = {str(c["backend_node_id"]) for key in ["pos_candidates", "neg_candidates"] for c in row[key]}
    elements = {}
    for node in html.fromstring(row["cleaned_html"]).xpath("//*[@backend_node_id]"):
        key = node.get("backend_node_id")
        if key in ids:
            attrs = " ".join(f"{k}={v}" for k, v in node.attrib.items() if k != "backend_node_id")
            text = " ".join(node.text_content().split())
            elements[key] = f"{node.tag} {attrs[:200]} {text[:160]}"
    return elements


def prediction_from(answer: str) -> dict:
    match = re.search(r"\{.*\}", answer, re.S)
    try:
        prediction = json.loads(match[0]) if match else {}
    except json.JSONDecodeError:
        prediction = {}
    return prediction if isinstance(prediction, dict) else {}


def grade(row: dict, answer: str) -> dict:
    prediction = prediction_from(answer)
    targets = {str(c["backend_node_id"]) for c in row["pos_candidates"]}
    hit = str(prediction.get("id")) in targets
    op = row["operation"]
    action = prediction.get("op") == op["op"]
    value = op["op"] == "CLICK" or prediction.get("value") == op["value"]
    return dict(
        task_id=row["annotation_id"],
        score=float(hit and action and value),
        passed=hit and action and value,
        details=dict(
            element=hit,
            operation=action,
            value=value,
            available=bool(targets),
            website=row["website"],
            expected_op=op["op"],
        ),
    )


def run(index: int, solve, *, policy: str = "") -> dict:
    return predict(json.loads(Path(f"/out/web/{index}.json").read_bytes()), solve, policy=policy)


def predict(row: dict, solve, history: list[str] | None = None, *, policy: str = "") -> dict:
    if policy in ("navigator", "atlas", "guide", "scout"):
        ids = {str(c["backend_node_id"]) for key in ("pos_candidates", "neg_candidates") for c in row[key]}
        page = Page(row["cleaned_html"], ids)
        prompt = page.prompt(
            row["confirmed_task"],
            row["website"],
            history or [],
            wide=policy == "atlas",
            learned=policy if policy in ("guide", "scout") else "",
        )
        result = grade(row, solve(prompt, page.tools, page.execute))
        result["details"]["rendered"] = any(str(c["backend_node_id"]) in page.nodes for c in row["pos_candidates"])
        return result
    elements = candidates(row)
    lines = [f"{key} {desc}" for key, desc in elements.items()]

    def execute(name: str, args: dict) -> str:
        term = str(args.get("term", "")).casefold()
        start = args.get("offset", 0)
        hits = [line for line in lines if term in line.casefold()]
        if not isinstance(start, int) or start < 0:
            return "Use a nonnegative integer offset."
        return f"{len(hits)} matches\n" + "\n".join(hits[start : start + 80])

    prompt = f"""Predict just the first browser action for this task on {row["website"]}: {row["confirmed_task"]}
Return only JSON {{"id":"element number","op":"CLICK or TYPE or SELECT","value":"exact input or empty for click"}}.
Choose one element from the snapshot. No actions are executed. Search for more elements as needed.
Page has {len(lines)} elements. First 100 shown below in page order, each begins with its id.
""" + "\n".join(lines[:100])
    if history:
        prompt = (
            "The following interactions have already been performed. Predict the first NEW action from the current state.\n"
            + "\n".join(history)
            + "\n"
            + prompt
        )
    answer = solve(
        prompt,
        [
            tool(
                "find",
                "Case-insensitive substring search across all elements. Empty term lists all. Zero-based offset, 80 per page.",
                term="string",
                offset="integer",
            )
        ],
        execute,
    )
    result = grade(row, answer)
    result["details"]["rendered"] = any(str(c["backend_node_id"]) in elements for c in row["pos_candidates"])
    return result


def replay(index: int, solve, *, policy: str = "") -> dict:
    """Teacher-forced actions. Each prediction sees the gold past, never the future."""
    task = json.loads(gzip.decompress(Path(f"/out/replay/{index}.json.gz").read_bytes()))
    steps = []
    for i, step in enumerate(task["actions"]):
        row = {k: task[k] for k in ("website", "confirmed_task", "annotation_id")}
        outcome = predict(row | step, solve, task["action_reprs"][:i], policy=policy)
        steps.append(dict(outcome["details"], correct=outcome["passed"]))
    return dict(
        task_id=task["annotation_id"],
        score=mean(s["correct"] for s in steps),
        passed=all(s["correct"] for s in steps),
        details=dict(website=task["website"], actions=steps),
    )
