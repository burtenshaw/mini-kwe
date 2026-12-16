"""Verify fresh submissions, inspect private artifacts and apply the frozen staging rule."""

import hashlib
import json
import subprocess
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from analysis import compare, fixture, paired
from inspect_runs import summarize
from office_keep_report import REFERENCE, ROOT, digest, inspect
from office_tables_report import transitions
from tool_metrics import read


def runtime(revision: str) -> None:
    bundle = ROOT / "src" / f"{revision}.zip"
    if hashlib.sha256(bundle.read_bytes()).hexdigest() != revision:
        raise ValueError("Unexpected trial archive")
    with zipfile.ZipFile(bundle) as archive:
        archive.extractall("trial", members=[n for n in archive.namelist() if n.startswith("src/")])
    subprocess.run(["tar", "xzf", "/out/office-v2.tgz"], check=True)
    sys.path[:0] = ["lib", "trial/src"]


def artifacts(folder: Path, expected: dict) -> Counter:
    from minikwe.office import artifact_text, invalid_package

    counts = Counter()
    texts = {}
    for path in (folder / "files").glob("*"):
        text = artifact_text(path)
        texts[path.name] = len(text)
        counts["opened"] += 1
        counts["empty_files"] += not text.strip()
        counts["invalid_packages"] += invalid_package(path)
        counts["text_characters"] += len(text)
        counts["spreadsheets"] += path.suffix.lower() in (".xlsx", ".csv")
    if texts != expected:
        raise ValueError(f"Different file names or extracted lengths in {folder}")
    return counts


def audit(row: dict) -> tuple[str, Counter, list[dict]]:
    prompt, counts = inspect(row)
    folder = ROOT / row["batch"] / "office" / row["policy"] / str(row["index"])
    details = json.loads((folder / "result.json").read_bytes())["details"]
    counts.update(artifacts(folder, details["artifact_chars"]))
    trajectory = json.loads((folder / "trace.json").read_bytes())
    plus = row["policy"] == "tablespluskeep"
    if ("schema" in trajectory["info"]["tools"]) != plus:
        raise ValueError(f"Wrong tool set in {folder}")
    commands = {}
    turn = blocked = 0
    for msg in trajectory["messages"]:
        if msg["role"] == "assistant":
            turn += 1
            commands.update({c["id"]: c["function"] for c in msg.get("tool_calls", [])})
        if msg["role"] != "tool":
            continue
        command, text = commands[msg["tool_call_id"]], msg["content"]
        name = command["name"]
        if name == "schema" and text.startswith("{"):
            meta = json.loads(text.partition("\n")[0])
            requested = json.loads(command["arguments"])["table"]
            counts["schema_success"] += 1
            counts["schema_alias"] += "table" in meta and requested != meta["table"]
        if name == "inventory":
            counts["inventory_truncations"] += "[truncated;" in text
        if name in ("query", "export"):
            counts["missing_table"] += text.startswith("Tool error: no such table")
            counts["queries_with_rows"] += (
                name == "query" and text.startswith('{"columns":') and '"rows": []' not in text
            )
            if text.startswith("Tool error: no such column"):
                if ("Check schema for the correct table." in text) != plus:
                    raise ValueError(f"Unexpected column guidance in {folder}")
                counts["column_errors"] += 1
                counts["similar_names"] += "Verify the meaning" in text
            if name == "export" and text.startswith("Result too large."):
                if ("Nothing saved." in text) != plus:
                    raise ValueError(f"Unexpected export guidance in {folder}")
                counts["oversized"] += 1
                blocked = turn
            if name == "export" and text.startswith("Saved ") and blocked and turn > blocked:
                counts["later_export_success"] += 1
                blocked = 0
    return prompt, counts, details["rubrics"]


def report(config: dict) -> dict:
    plan, phase = config["plan"], config["phase"]
    if json.loads((ROOT / (config["prefix"] + "plan.json")).read_bytes()) != plan:
        raise ValueError("Different plan on HF")
    reference = {r["index"]: r for r in read(ROOT, REFERENCE)}
    if sorted(plan["pilot"] + plan["remaining"]) != sorted(reference) or len(reference) != 32:
        raise ValueError("Unexpected task partition")
    if phase == "remaining" and not json.loads((ROOT / (config["prefix"] + "pilot.json")).read_bytes())["expand"]:
        raise ValueError("The pilot did not meet the expansion rule")
    runtime(plan["trial_revision"])
    ids = sorted(plan[phase])
    base, candidate = plan["arms"]
    rows = []
    for n, (batch, expected) in enumerate(config["exports"].items()):
        sample = read(ROOT, batch)
        if digest(sample) != expected or digest(summarize(ROOT, batch)) != expected:
            raise ValueError(f"Export or trace mismatch in {batch}")
        for r in sample:
            old = reference[r["index"]]
            if (
                r["revision"] != plan["trial_revision"]
                or r["task_id"] != old["task_id"]
                or fixture("office", r["details"]) != fixture("office", old["details"])
                or r["details"]["split"] != "easy"
                or r["details"]["requires_search"]
            ):
                raise ValueError(f"Wrong fixture in {batch}")
            rows.append(dict(r, replicate=n))
    prompts, grades = {}, {}
    with ThreadPoolExecutor(6) as pool:
        for r, (prompt, counts, blocks) in zip(rows, pool.map(audit, rows), strict=True):
            i = r["index"]
            if not prompt or prompts.setdefault(i, prompt) != prompt:
                raise ValueError("Unmatched task text")
            grades[i, r["replicate"], r["policy"]] = blocks
            r["trace"] = counts
    summary = compare(
        rows, {"office": dict(holdout=ids)}, {"office": dict(challenger=candidate)}, baseline=base, repeats=2
    )["office"]
    summary[candidate] = summary.pop("candidate")
    tasks = {
        i: dict(changes=sum((transitions(grades[i, n, base], grades[i, n, candidate]) for n in (0, 1)), Counter()))
        for i in ids
    }
    for p in (base, candidate):
        arm = [r for r in rows if r["policy"] == p]
        counters = Counter()
        for row in arm:
            counters.update(row["trace"])
        summary[p].update(traces=counters, tools=sum((Counter(r["tools"]) for r in arm), Counter()))
        for i in ids:
            trials = [r for r in arm if r["index"] == i]
            tasks[i][p] = {k: mean(r[k] for r in trials) for k in ("score", "cost", "tokens")}
            if phase == "pilot":
                tasks[i][p].update(
                    traces=sum((r["trace"] for r in trials), Counter()),
                    tools=sum((Counter(r["tools"]) for r in trials), Counter()),
                )
    for k in ("cost", "tokens"):
        summary[k + "_difference"] = paired(
            [t[base] for t in tasks.values()], [t[candidate] for t in tasks.values()], k
        )
    if phase == "pilot":
        summary["expand"] = (
            summary["paired"]["delta"] > 0
            and summary["paired"]["wins"] >= 2
            and summary[candidate]["empty"] <= summary[base]["empty"]
        )
    return dict(summary, phase=phase, trial_revision=plan["trial_revision"], tasks=tasks)


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    (ROOT / config["output"]).write_text(json.dumps(report(config), indent=2) + "\n")
