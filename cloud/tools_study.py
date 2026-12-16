"""Frozen partitions for the second development and evaluation round."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FIRST = json.loads((Path(__file__).parent / "plan.json").read_text())
CONTROLS = {"web": "checkpoint", "replay": "checkpoint", "office": "checkpoint", "automation": "verify"}
DEV = {
    "web": list(range(30)),
    "replay": list(range(9000, 9016)),
    "office": FIRST["office"]["dev"] + [51, 53, 60, 14, 46, 45, 43, 9],
    "automation": FIRST["automation"]["dev"],
}
CONFIRM = {
    "web": list(range(10000, 10100)),
    "replay": list(range(10000, 10050)),
    "office": sorted(set(range(63)) - set(FIRST["office"]["dev"] + FIRST["office"]["holdout"])),
    "automation": FIRST["automation"]["holdout"],
}


def run(prefix: str, suite: str, policies: str, confirm: bool = False, revision: str = "") -> None:
    """Submit one batch per policy, matching each arm on tasks and code revision."""
    from launch import launch, upload
    from loop import wait

    ids = (CONFIRM if confirm else DEV)[suite]
    if set(DEV[suite]) & set(CONFIRM[suite]):
        raise ValueError("Overlapping samples")
    arms = policies.split(",")
    if len(set(arms)) != len(arms) or (
        confirm and (len(arms) != 3 or arms[0] != CONTROLS[suite] or arms[-1] != "upstream")
    ):
        raise ValueError("Confirmation needs incumbent, frozen challenger and upstream")
    rev = revision or upload()

    def submit(policy: str) -> None:
        batch = f"{prefix}{suite}{policy}"
        launch(batch, suite, policy, ",".join(map(str, ids)), revision=rev)
        wait([batch])

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(submit, arms))


if __name__ == "__main__":
    import typer

    typer.run(run)
