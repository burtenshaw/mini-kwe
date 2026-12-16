"""Freeze an Easy development set by input type, then compare fresh matched repeats on HF."""

import json
import random
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from analysis import compare, fixture, paired
from office_keep_report import digest, inspect
from office_round_fixtures import SUPPORTED
from tool_metrics import read

ROOT = Path("/out")
ARMS = ("publisherkeep", "readerkeep")
PREVIOUS = ("o4dev1", "o4retest1", "o4retest2", "o4retest3")


def previous() -> dict[int, dict]:
    return {r["index"]: r for b in PREVIOUS for r in read(ROOT, b) if r["policy"] == "publisher"}


def select_tasks(config: dict) -> dict:
    subprocess.run(["tar", "xzf", "/out/office-v2.tgz"], check=True)
    sys.path[:0] = ["lib", "src"]
    from minikwe.jobbench import REVISION, SPLITS, _manifest, _select

    files, reference = _manifest(), previous()
    if sorted(reference) != list(range(SPLITS["easy"][1])):
        raise ValueError("Incomplete prior Easy coverage")
    eligible = []
    for i, row in sorted(reference.items()):
        folder = _select(files, "easy", i)
        if row["task_id"] != "__".join(folder.split("/")[1:]) or row["details"]["revision"] != REVISION:
            raise ValueError("Mismatched prior Easy task")
        inputs = {
            Path(p).suffix.lower()
            for p in files
            if p.startswith(folder + "/task_folder/") and not p.endswith("/TASK_INSTRUCTIONS.txt")
        }
        if inputs and inputs <= SUPPORTED - {".csv", ".xlsx"} and not row["details"]["requires_search"]:
            eligible.append(i)
    focus, seed = config["focus"], config["seed"]
    others = [i for i in eligible if i != focus]
    if focus not in eligible or len(eligible) < 8:
        raise ValueError(f"Unexpected document-only sample {eligible}")
    selected = [focus, *sorted(random.Random(seed).sample(others, min(len(others), 11)))]
    return dict(revision=REVISION, seed=seed, focus=focus, eligible=eligible, selected=selected)


def measure(row: dict) -> tuple[str, Counter]:
    prompt, counts = inspect(row)
    folder = ROOT / row["batch"] / "office" / row["policy"] / str(row["index"])
    calls = {}
    observed = False
    reader = row["policy"] == "readerkeep"
    for msg in json.loads((folder / "trace.json").read_bytes())["messages"]:
        if msg["role"] == "assistant":
            prior_empty = observed
            calls.update({c["id"]: c["function"]["name"] for c in msg.get("tool_calls", [])})
        if msg["role"] != "tool":
            continue
        name, text = calls[msg["tool_call_id"]], msg["content"]
        if name == "inventory" and text.startswith("{"):
            listing = json.loads(text)
            if listing["tables"] or ("sql_guidance" in listing) != reader:
                raise ValueError(f"Unexpected document inventory in {folder}")
            observed = True
        if name in ("query", "export"):
            if name == "query":
                counts["queries"] += 1
                counts["queries_with_results"] += text.startswith('{"columns":') and '"rows": []' not in text
            if text.startswith("Tool error: no such table"):
                if ("No SQL tables are loaded." in text) != reader:
                    raise ValueError(f"Unexpected missing-table response in {folder}")
                counts["missing_table"] += 1
                counts["missing_after_inventory"] += prior_empty
                counts["missing_on_export"] += name == "export"
    counts["empty_inventory_episodes"] = int(observed)
    counts["episodes_missing_table"] = int(counts["missing_table"] > 0)
    return prompt, counts


def summarize(rows: list[dict], ids: list[int]) -> dict:
    result = compare(
        rows, {"office": dict(holdout=ids)}, {"office": dict(challenger=ARMS[1])}, baseline=ARMS[0], repeats=2
    )["office"]
    result[ARMS[1]] = result.pop("candidate")
    keys = ("cost", "tokens", "missing_table")
    means = []
    for policy in ARMS:
        arm = [r for r in rows if r["policy"] == policy]
        totals = Counter(
            queries=0, queries_with_results=0, missing_table=0, missing_after_inventory=0, missing_on_export=0
        )
        for r in arm:
            totals.update(r["trace"])
        result[policy].update(
            tools=sum((Counter(r["tools"]) for r in arm), Counter()),
            traces=totals,
            missing_table_indices=sorted({r["index"] for r in arm if r["missing_table"]}),
        )
        means.append([{k: mean(r[k] for r in arm if r["index"] == i) for k in keys} for i in sorted(ids)])
    result["differences"] = {k: paired(*means, k) for k in keys}
    return result


def pilot(config: dict) -> dict:
    selection = config["fixtures"]
    ids, focus = selection["selected"], selection["focus"]
    if select_tasks(selection) != selection:
        raise ValueError("The fixed input-type sample changed")
    rows = []
    reference = previous()
    for n, b in enumerate(config["batches"]):
        samples = read(ROOT, b)
        if digest(samples) != config["exports"][b]:
            raise ValueError(f"Export mismatch for {b}")
        for row in samples:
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
    prompts, diagnostic = {}, []
    with ThreadPoolExecutor(8) as pool:
        for r, (prompt, counts) in zip(rows, pool.map(measure, rows), strict=True):
            if not prompt or prompts.setdefault(r["index"], prompt) != prompt:
                raise ValueError("Unmatched task text")
            r.update(trace=counts, missing_table=counts["missing_table"])
            if r["index"] == focus:
                diagnostic.append({k: r[k] for k in ("batch", "policy", "score", "steps", "status", "tools", "trace")})
    return dict(
        trial_revision=config["trial_revision"],
        all=summarize(rows, ids),
        excluding_focus=summarize([r for r in rows if r["index"] != focus], [i for i in ids if i != focus]),
        focus=diagnostic,
    )


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    result = pilot(config) if "fixtures" in config else select_tasks(config)
    (ROOT / config["output"]).write_text(json.dumps(result, indent=2) + "\n")
