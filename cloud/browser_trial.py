"""One private job, one clean browser context, one task. Only the evaluator sees backend state."""

import gzip
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import browser_upstream
from browser_cases import Case, MiniWoB, launch, sandbox
from playwright.sync_api import Page, sync_playwright

from minikwe.agent import MODEL
from minikwe.browser import interact


def episode(tab: Page, case: Case, policy: str, scratch: Path) -> dict:
    task = case.make()
    task.start(tab)
    initial_backend = task.state_digest()
    terminal = task.terminal if isinstance(task, MiniWoB) else None
    if policy in ("upstream", "upstreamkeep"):
        trajectory = browser_upstream.run(tab, task.goal, scratch, policy=policy, terminal=terminal)
    else:
        trajectory = interact(tab, task.goal, policy, scratch, terminal=terminal)
    return dict(
        **trajectory,
        case=asdict(case),
        key=case.key,
        model=MODEL,
        initial_backend=initial_backend,
        backend=None if isinstance(task, MiniWoB) else task.state_digest(),
        events=task.events,
        verdict=task.verify(),
    )


def main(batch: str, split: str, policy: str, spec: str) -> None:
    case = Case(**json.loads(spec))
    folder = Path("/out/browser") / batch / policy / case.key
    folder.mkdir(parents=True, exist_ok=True)
    artifact = folder / "trajectory.json.gz"
    if artifact.exists():
        raise FileExistsError("A completed trajectory is immutable")
    with TemporaryDirectory() as work, sync_playwright() as pw, launch(pw) as browser, sandbox(browser) as tab:
        trial = episode(tab, case, policy, Path(work))
        trial.update(
            batch=batch,
            split=split,
            revision=os.environ["KWE_REV"],
            runtime=os.environ["RUNTIME"],
            chromium=browser.version,
        )
        artifact.write_bytes(gzip.compress(json.dumps(trial).encode(), mtime=0))
        print("Closed-loop decisions", len(trial["steps"]), "calls", len(trial["usage"]))


if __name__ == "__main__":
    main(*sys.argv[1:])
