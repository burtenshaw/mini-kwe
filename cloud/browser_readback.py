"""Measure which saved records actually appeared in an agent prompt. Runs only after scoring."""

import gzip
import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

from browser_cases import Case, Desk
from browser_metrics import ROOT, digest
from sync_desk import NOTICE
from todo_site import Checklist

from minikwe.interaction import control


def visible(body: str, area: str, key: str, wanted: dict | None, initial: dict) -> bool:
    if NOTICE in body:
        return False
    lines = body.splitlines()
    listing = any(line.startswith("Reference\t") for line in lines)
    if wanted is None:
        return f"Deleted {key}." in lines or (
            listing
            and f"Search {area}" in lines
            and "Clear search" not in body
            and not any(line.startswith(key + "\t") for line in lines)
        )

    def eligible(ref: str) -> bool:
        if key == "new":
            return ref not in initial and bool(re.fullmatch(area[0].upper() + r"-\d+", ref))
        return ref == key

    if listing:
        return any(
            eligible(row[0]) and row[1:] == list(wanted.values())
            for line in lines
            if "\t" in line
            for row in [line.split("\t") + [""] * (len(wanted) - line.count("\t"))]
        )
    title = area[:-1].capitalize() + " "
    if not any(line.startswith(title) and eligible(line.removeprefix(title)) for line in lines):
        return False
    expected = "\n".join(f"{field}\n{value or '—'}" for field, value in wanted.items())
    return f"\n{expected}\nEdit {area[:-1]}\n" in body


def coverage(task: Desk, pages: list[str]) -> dict:
    targets = [
        (area, key, task._wanted[area].get(key), initial)
        for area, initial in task._initial.items()
        for key in initial.keys() | task._wanted[area].keys()
        if initial.get(key) != task._wanted[area].get(key)
    ]
    assert targets and pages
    matches = [{i for i, body in enumerate(pages) if visible(body, *target)} for target in targets]
    fresh = {i for i, body in enumerate(pages) if not re.search(r"^(Saved|Deleted) [A-Z]-\d+\.$", body, re.M)}
    return dict(
        targets=len(targets),
        observed=all(matches),
        revisited=all(seen & fresh for seen in matches),
        last_page=all(len(pages) - 1 in seen for seen in matches),
    )


def shell_observed(trial: dict, page: str, start: int = 0) -> bool:
    messages = trial["shell"]["messages"]
    if start:
        call = trial["steps"][start - 1]["call"]
        allowed = trial["usage"][call - 1 :]
        first = next(
            (i for i, m in enumerate(messages) if m["role"] == "assistant" and m["extra"]["usage"] in allowed),
            len(messages),
        )
        messages = messages[first:]
    return any(
        m["role"] == "tool"
        and any(json.dumps(page, ensure_ascii=ascii_only)[1:-1] in m["content"] for ascii_only in (True, False))
        and any(reply["role"] == "assistant" for reply in messages[j + 1 :])
        for j, m in enumerate(messages)
    )


def checklist_visible(task: Checklist, trial: dict, start: int = 0) -> bool:
    """Require the final titles AND the checked states in a subsequent input to the model."""
    screen = trial["final"]
    titles = {r["title"] for r in task.wanted}
    boxes = [i for i in screen["items"] if i["type"] == "checkbox" and i["context"] in titles]
    if [(i["context"], i["checked"]) for i in boxes] != [
        (r["title"], str(r["completed"]).lower()) for r in task.wanted
    ]:
        return False
    if "shell" in trial:
        page = screen["body"] + "\nControls\n" + "\n".join(map(control, screen["items"]))
        return shell_observed(trial, page, start)
    return any(
        step["before"] == screen and all(control(i) in step["decision"]["messages"][1]["content"] for i in boxes)
        for step in trial["steps"][start:]
    )


def inspect(row: dict, start: int = 0) -> dict:
    archive = (ROOT / row["batch"] / row["policy"] / row["key"] / "trajectory.json.gz").read_bytes()
    assert hashlib.sha256(archive).hexdigest() == row["sha256"]
    trial = json.loads(gzip.decompress(archive))
    task = Case(**trial["case"]).make()
    assert row["passed"] and trial["verdict"]["passed"] and task.goal == trial["goal"]
    assert 0 <= start <= len(trial["steps"])
    if isinstance(task, Checklist):
        visible = checklist_visible(task, trial, start)
        return dict(
            targets=len(task.wanted),
            observed=visible,
            revisited=False,
            last_page=visible,
            done=trial["status"] == "done",
            sha256=row["sha256"],
        )
    assert isinstance(task, Desk)
    assert task.goal == trial["goal"] and task.state_digest() == trial["initial_backend"]
    if "shell" in trial:
        screens = [step["before"] for step in trial["steps"][start:]] + [trial["final"]]
        pages = [s["body"] for s in screens if shell_observed(trial, s["body"], start)] or [""]
    else:
        pages = []
        for step in trial["steps"][start:]:
            body = step["before"]["body"]
            assert body in step["decision"]["messages"][1]["content"]
            pages.append(body)
    return dict(**coverage(task, pages or [""]), done=trial["status"] == "done", sha256=row["sha256"])


def report(batches: str, changes: str = "") -> dict:
    rows = [
        r
        for batch in batches.split(",")
        for r in json.loads((ROOT / "reports" / f"{batch}.json").read_bytes())
        if r["suite"] not in ("wob", "draft") and r["passed"]
    ]
    starts = [0] * len(rows)
    if changes:
        audit = json.loads((ROOT / "reports" / f"{changes}.json").read_bytes())
        assert audit["batches"] == batches.split(",")
        starts = [audit["last_change"][row["sha256"]] for row in rows]
        assert all(i > 0 for i in starts)
    groups = {}
    with ThreadPoolExecutor(12) as pool:
        for row, item in zip(rows, pool.map(inspect, rows, starts), strict=True):
            groups.setdefault(row["policy"], {}).setdefault(row["suite"], []).append(item)
    return dict(
        batches=batches.split(","),
        changes=changes,
        digest=digest(groups),
        counts={
            policy: {
                suite: dict(
                    verified=len(items),
                    observed=sum(i["observed"] for i in items),
                    observed_and_done=sum(i["observed"] and i["done"] for i in items),
                    revisited=sum(i["revisited"] for i in items),
                    last_page=sum(i["last_page"] for i in items),
                    missing=[i["sha256"] for i in items if not i["observed"]],
                    unrevisited=[i["sha256"] for i in items if not i["revisited"]],
                )
                for suite, items in suites.items()
            }
            for policy, suites in groups.items()
        },
    )


if __name__ == "__main__":
    (ROOT / "reports" / f"{sys.argv[1]}.json").write_text(json.dumps(report(*sys.argv[2:]), indent=2) + "\n")
