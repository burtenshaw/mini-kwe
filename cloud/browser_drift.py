"""Diagnose timing-sensitive browser transitions without adding episodes to the sample."""

import gzip
import hashlib
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from browser_cases import Case, MiniWoB, launch, sandbox
from playwright.sync_api import Browser as Engine
from playwright.sync_api import sync_playwright

from minikwe import interaction
from minikwe.browser import Browser

ROOT = Path("/out/browser")


def reproduce(engine: Engine, trial: dict, paced: bool) -> dict:
    task = Case(**trial["case"]).make()
    with sandbox(engine) as tab:
        task.start(tab)
        policy = trial["policy"].removesuffix("keep")
        driver = Browser(tab)
        driver.rich = policy in interaction.RICH
        driver.structured = policy in interaction.STRUCTURED
        driver.widgets = policy in getattr(interaction, "WIDGETS", ())
        driver.keyboard = policy in getattr(interaction, "KEYBOARD", ())
        driver.pointer = policy in getattr(interaction, "POINTER", ())
        driver.layout = policy in getattr(interaction, "LAYOUT", ())
        driver.visual = policy in getattr(interaction, "VISUAL", ())
        driver.stable = policy in getattr(interaction, "STABLE", ())
        driver.focus = policy == "geometry"
        if policy == "upstream":
            driver.rich = driver.structured = driver.widgets = driver.keyboard = True
            driver.pointer = trial.get("driver_mode") in ("pointer", "visual", "focus")
            driver.layout = driver.visual = trial.get("driver_mode") in ("visual", "focus")
            driver.stable = driver.focus = trial.get("driver_mode") == "focus"
        view = driver.observe()
        different = []
        steps = trial["steps"]
        applied = 0
        for i, step in enumerate(steps):
            identical = asdict(view) == step["before"]
            if paced:
                if policy == "upstream":
                    previous = steps[i - 1]["call"] if i else 0
                    latency = sum(u["seconds"] for u in trial["usage"][previous : step["call"]])
                else:
                    latency = sum(
                        m["extra"]["usage"]["seconds"] for m in step["decision"]["messages"] if m["role"] == "assistant"
                    )
                tab.wait_for_timeout(min(latency * 1000, 1000))
            mode = "keyboard" if policy == "upstream" and "driver_mode" not in trial else policy
            outcome = interaction.perform(driver, step["action"], mode)
            applied += 1
            after = driver.observe()
            if policy == "crosscheck":
                driver.checks.update(view, after)
            if outcome == "executed" and view.fingerprint == after.fingerprint:
                outcome = "no visible change"
            if not identical or after.fingerprint != step["after"] or outcome != step["outcome"]:
                different.append(i)
            view = after
            if isinstance(task, MiniWoB) and task.terminal() or outcome == "finished":
                break
        verdict = task.verify()
        return dict(
            applied=applied,
            total=len(steps),
            differences=different,
            same_verdict=verdict == trial["verdict"],
            passed=verdict["passed"],
        )


def run(name: str, audit: str) -> None:
    checks = json.loads((ROOT / "reports" / f"{audit}.json").read_bytes())
    rows = []
    with sync_playwright() as pw, launch(pw) as engine:
        for record in checks["divergent"]:
            blob = (ROOT / record["batch"] / record["policy"] / record["key"] / "trajectory.json.gz").read_bytes()
            assert hashlib.sha256(blob).hexdigest() == record["sha256"]
            trial = json.loads(gzip.decompress(blob))
            assert trial["revision"] == os.environ["KWE_REV"] and trial["runtime"] == os.environ["RUNTIME"]
            rows.append(
                dict(
                    sha256=record["sha256"],
                    family=trial["case"]["family"],
                    passed=trial["verdict"]["passed"],
                    fast=reproduce(engine, trial, False),
                    paced=reproduce(engine, trial, True),
                )
            )
    (ROOT / "reports" / f"{name}.json").write_text(json.dumps(dict(audit=audit, rows=rows), indent=2) + "\n")
    for mode in ("fast", "paced"):
        print(
            mode,
            len(rows),
            "same verdict",
            sum(row[mode]["same_verdict"] for row in rows),
            "identical observations",
            sum(not row[mode]["differences"] for row in rows),
        )


if __name__ == "__main__":
    run(*sys.argv[1:])
