"""Reapply the recorded model outputs in clean Chromium. This audit never creates a score."""

import gzip
import hashlib
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from browser_cases import Case, Desk, MiniWoB, launch, sandbox
from playwright.sync_api import Browser as Engine
from playwright.sync_api import sync_playwright

from minikwe import interaction
from minikwe.browser import PROTOCOL, Browser, Limits, describe
from minikwe.web import prediction_from

ROOT = Path("/out/browser")


def recheck(engine: Engine, identity: dict) -> dict:
    folder = ROOT / identity["batch"] / identity["policy"] / identity["key"]
    archive = (folder / "trajectory.json.gz").read_bytes()
    assert hashlib.sha256(archive).hexdigest() == identity["sha256"]
    row = json.loads(gzip.decompress(archive))
    assert row["runtime"] == os.environ["RUNTIME"] and row["revision"] == os.environ["KWE_REV"]
    limits = Limits(tokens=16384) if row["policy"].endswith("keep") else Limits()
    assert row["limits"] == asdict(limits) and row["chromium"] == engine.version
    task, policy = Case(**row["case"]).make(), row["policy"].removesuffix("keep")
    history, calls = [], 0
    receipts = 0
    with sandbox(engine) as tab:
        task.start(tab)
        assert not task.verify()["passed"] and task.goal == row["goal"]
        if hasattr(task, "state_digest") and task.state_digest() != row["initial_backend"]:
            if isinstance(task, MiniWoB):
                return dict(identity, diverged=0, reason="initial rendering")
            raise AssertionError(f"Different initial state for {identity['key']}")
        backend, last_change = row.get("initial_backend"), 0
        driver = Browser(tab)
        before = driver.observe()
        records = {}
        pending = {}
        rich = policy in getattr(interaction, "RICH", ())
        if "initial_screen" in row:
            assert asdict(before) == row["initial_screen"]
        if policy == "upstream":
            driver.rich = driver.structured = driver.widgets = driver.keyboard = True
            driver.pointer = row.get("driver_mode") in ("pointer", "visual", "focus")
            driver.layout = driver.visual = row.get("driver_mode") in ("visual", "focus")
            driver.stable = driver.focus = row.get("driver_mode") == "focus"
            before = driver.observe()
            if asdict(before) != row["initial_controls"]:
                return dict(identity, diverged=0, reason="initial controls")
            calls = len(row["usage"])
        if rich:
            driver.rich = True
            driver.structured = policy in getattr(interaction, "STRUCTURED", ())
            driver.widgets = policy in getattr(interaction, "WIDGETS", ())
            driver.keyboard = policy in getattr(interaction, "KEYBOARD", ())
            driver.pointer = policy in getattr(interaction, "POINTER", ())
            driver.layout = policy in getattr(interaction, "LAYOUT", ())
            driver.visual = policy in getattr(interaction, "VISUAL", ())
            driver.stable = policy in getattr(interaction, "STABLE", ())
            driver.focus = policy == "geometry"
            before = driver.observe()
        for i, step in enumerate(row["steps"]):
            if asdict(before) != step["before"]:
                return dict(identity, diverged=i, reason="observation")
            if policy == "upstream":
                action = step["action"]
            else:
                if policy == "guide":
                    prompt = before.index().prompt(task.goal, "this page", history, learned="guide", live=True)
                    prompt += f"\nVisible screen text:\n{before.body}\n{PROTOCOL}"
                else:
                    remaining = min(Limits().calls - calls, Limits().actions - i)
                    prompt = interaction.prompt(before, task.goal, history, policy, remaining)
                    if rich:
                        prompt += interaction.remember(before, task.goal, records)
                decision = step["decision"]
                assert prompt == decision["messages"][1]["content"]
                calls += sum(m["role"] == "assistant" for m in decision["messages"])
                action = prediction_from(decision["info"]["submission"])
                assert action == step["action"]
            if policy != "upstream" and isinstance(task, Desk) and tab.get_by_role("status").count():
                receipt = tab.get_by_role("status").inner_text()
                receipts += bool(receipt and receipt in prompt)
            outcome = interaction.perform(
                driver, action, "keyboard" if policy == "upstream" and "driver_mode" not in row else policy
            )
            after = driver.observe()
            if not isinstance(task, MiniWoB) and (saved := task.state_digest()) != backend:
                backend, last_change = saved, i + 1
            if outcome == "executed" and before.fingerprint == after.fingerprint:
                outcome = "no visible change"
            if step["after"] != after.fingerprint or outcome != step["outcome"]:
                return dict(identity, diverged=i, reason="transition")
            history.append(
                interaction.journal(before, action, outcome, after)
                if policy == "journal" or rich
                else interaction.feedback(before, action, outcome, after)
                if policy in interaction.WITH_EVIDENCE
                else describe(before, action, outcome)
            )
            if (
                hasattr(interaction, "visible_changes")
                and policy in interaction.VISUAL
                and action.get("op") in ("CLICK", "KEY")
            ):
                history[-1] += interaction.visible_changes(before, after)
            if policy in getattr(interaction, "READ_BACK", ("revisit",)):
                history[-1] += interaction.compare_receipt(before, after, pending)
            if policy == "crosscheck":
                history[-1] += driver.checks.update(before, after)
            if isinstance(task, MiniWoB) and task.terminal() or outcome == "finished":
                assert i + 1 == len(row["steps"])
            before = after
        assert calls == len(row["usage"]) and asdict(before) == row["final"]
        assert task.verify() == row["verdict"] and task.events == row["events"]
        if not isinstance(task, MiniWoB):
            assert task.state_digest() == row["backend"]
        return dict(identity, decisions=len(history), receipts=receipts, diverged=None, last_change=last_change)


def main(name: str, batches: str, index: int, shards: int) -> None:
    rows = [r for b in batches.split(",") for r in json.loads((ROOT / "reports" / f"{b}.json").read_bytes())]
    with sync_playwright() as pw, launch(pw) as engine:
        checked = [
            recheck(engine, {k: row[k] for k in ("batch", "policy", "key", "sha256")}) for row in rows[index::shards]
        ]
    folder = ROOT / "checks" / name
    folder.mkdir(exist_ok=True, parents=True)
    (folder / f"{index}.json").write_text(json.dumps(checked))
    print("Rechecked", len(checked), "diverged", sum(r["diverged"] is not None for r in checked))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
