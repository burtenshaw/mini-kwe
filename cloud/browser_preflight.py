"""Check split independence on real starting screens without releasing tasks to the policy."""

import json
import os
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path

from browser_cases import Case, cases, launch, sandbox
from playwright.sync_api import sync_playwright

from minikwe.browser import Browser, Limits, digest


def inventory() -> dict:
    entries, families = {}, {}
    previous = os.environ.get("PREVIOUS", "").split(",")
    seen = {
        row["fixture"]
        for name in previous
        if name
        for row in json.loads(Path(f"/out/browser/reports/{name}.json").read_bytes())["entries"].values()
    }
    splits = ("recovery_dev", "recovery_test") if os.environ.get("RECOVERY") == "1" else ("dev", "test")
    if os.environ.get("MIXED") == "1":
        splits = ("mixed_dev", "mixed_test")
    if os.environ.get("SYNC") == "1":
        splits = ("sync_dev", "sync_test")
    if os.environ.get("CONTROLS") == "1":
        splits = ("controls_dev", "controls_test")
    if os.environ.get("WIDGETS") == "1":
        splits = ("widgets_dev", "widgets_test")
    if os.environ.get("INTENT") == "1":
        splits = ("intent_dev", "intent_test")
    if os.environ.get("TODO") == "1":
        splits = ("todo_dev", "todo_test")
    if os.environ.get("POINTER") == "1":
        splits = ("pointer_dev", "pointer_test")
    if os.environ.get("CROSS") == "1":
        splits = ("cross_dev", "cross_test")
    if os.environ.get("LAYOUT") == "1":
        splits = ("layout_dev", "layout_test")
    if os.environ.get("RECORDS") == "1":
        splits = ("records_dev", "records_test")
    if os.environ.get("FRESH") == "1":
        splits = ("fresh_dev", "fresh_test")
    if os.environ.get("SCOPE") == "1":
        splits = ("scope_dev", "scope_test")
    if os.environ.get("TARGET") == "1":
        splits = ("target_dev", "target_test")
    if os.environ.get("LINKED") == "1":
        splits = ("linked_dev", "linked_test")
    if os.environ.get("FILTERED") == "1":
        splits = ("filtered_dev", "filtered_test")
    partners = {"dropped": "accepted", "reverted": "synced", "imported": "steady"}
    with sync_playwright() as pw, launch(pw) as engine:
        if splits[0] in ("fresh_dev", "target_dev"):
            # Include the manually inspected development screens in duplicate detection.
            for family, seeds in (
                ("number-checkboxes", (641032, 641034, 641051, 641052, 641053)),
                ("count-shape", (641032, 641034, 641051)),
                ("click-shape", (641032, 641034)),
                ("ascending-numbers", (641051,)),
            ):
                for seed in seeds:
                    with sandbox(engine) as tab:
                        task = Case("wob", family, seed, False).make()
                        task.start(tab)
                        seen.add(digest([task.goal, Browser(tab).observe().fingerprint, task.state_digest()]))
        for split in splits:
            count = Counter()
            families[split] = set()
            skip = set()
            drafts = {}
            for original in cases(split):
                case = original
                while case.key in entries or case.key in skip:
                    case = replace(case, seed=case.seed + 1)
                while True:
                    task = case.make()
                    if split.startswith("filtered_"):
                        assert task.filter in ("active", "completed")
                    with sandbox(engine) as tab:
                        task.start(tab)
                        state = Browser(tab).observe()
                        assert not task.verify()["passed"] and task.goal and (state.items or state.body), case.key
                        if not state.items:
                            print("No initially indexed controls", case.key, flush=True)
                        initial = task.state_digest()
                        if case.suite == "draft":
                            drafts[case.family, case.seed] = digest([state.fingerprint, task._initial, task._wanted])
                        if case.suite == "commit":
                            assert drafts[case.family, case.seed] == digest(
                                [state.fingerprint, task._initial, task._wanted]
                            )
                        key = digest([task.goal, state.fingerprint, initial])
                    if key not in seen or case.suite in partners:
                        break
                    assert case.suite == "wob" and case.seed < original.seed + 48
                    print("Replaced duplicate fixture", case.key, flush=True)
                    skip.add(case.key)
                    case = replace(case, seed=case.seed + 1)
                if case.suite in partners:
                    assert entries[replace(case, suite=partners[case.suite]).key]["fixture"] == key
                else:
                    assert key not in seen
                assert case.key not in entries
                seen.add(key)
                entries[case.key] = dict(split=split, fixture=key, **asdict(case))
                families[split].add(case.family)
                count[case.suite] += 1
            print(split, count, flush=True)
        dev, test = splits
        assert families[test] - families[dev] == {case.family for case in cases(test) if case.transfer}
        return dict(
            revision=os.environ["KWE_REV"],
            runtime=os.environ["RUNTIME"],
            chromium=engine.version,
            limits=asdict(
                Limits(tokens=16384)
                if dev in ("fresh_dev", "scope_dev", "target_dev", "linked_dev", "filtered_dev")
                else Limits()
            ),
            entries=entries,
        )


if __name__ == "__main__":
    (Path("/out/browser/reports") / os.environ["REPORT"]).write_text(json.dumps(inventory(), indent=2) + "\n")
