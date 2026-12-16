"""One private benchmark trial per HF Job."""

import json
import os
import sys
from functools import partial
from pathlib import Path

from minikwe.agent import KEEP, Router, solve


def run(suite: str, policy: str, index: int, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    trace = Path("/tmp/trajectory.json")
    router = Router()
    tools_policy = KEEP.get(policy, policy)
    if policy in ("upstream", "upstreamlow", "upstreamkeep"):
        from minikwe.upstream import solve as shell_solve

        implementation = partial(shell_solve, suite=suite, policy=policy)
    else:
        implementation = partial(solve, policy=policy)
    solver = partial(implementation, router=router, trace=trace, steps=50 if suite == "automation" else 32)
    try:
        if suite == "automation":
            from minikwe.automation import run

            result = run(index, solver, policy=tools_policy)
        elif suite == "replay":
            from minikwe.web import replay

            episodes = []

            def decide(prompt, tools, execute):
                answer = solver(prompt, tools, execute, steps=8)
                episodes.append(json.loads(trace.read_bytes()))
                return answer

            result = replay(index, decide, policy=policy)
            combined = episodes[0]
            statuses = [e["info"]["exit_status"] for e in episodes]
            combined["info"]["exit_status"] = next((s for s in statuses if s != "Submitted"), "Submitted")
            combined["info"]["model_stats"] = dict(
                api_calls=len(router.usage), instance_cost=sum(u["cost"] for u in router.usage)
            )
            combined["info"]["submission"] = ""
            combined["trajectory_format"] = "mini-kwe-replay-1"
            combined["messages"] = [m for e in episodes for m in e["messages"]]
            result["details"]["statuses"] = statuses
            trace.write_text(json.dumps(combined))
        elif suite == "web":
            from minikwe.web import run

            result = run(index, solver, policy=policy)
        elif suite == "office":
            from minikwe.jobbench import run

            os.environ["KWE_ARTIFACTS"] = str(folder / "files")
            result = run(
                index, solver, router.judge, split=os.getenv("KWE_JOBBENCH_SPLIT", "easy"), policy=tools_policy
            )
        else:
            raise ValueError(suite)
    finally:
        if trace.exists():
            (folder / "trace.json").write_bytes(trace.read_bytes())
        (folder / "usage.json").write_text(json.dumps(router.usage))
    finalize(result, suite, policy, index, folder, router.usage, os.environ["KWE_REV"])


def finalize(result: dict, suite: str, policy: str, index: int, folder: Path, usage: list[dict], revision: str) -> None:
    trajectory = json.loads((folder / "trace.json").read_bytes())
    calls = [c["function"] for m in trajectory["messages"] for c in m.get("tool_calls", [])]
    result.update(
        suite=suite,
        policy=policy,
        index=index,
        status=trajectory["info"]["exit_status"],
        steps=trajectory["info"]["model_stats"]["api_calls"],
        tools=[c["name"] for c in calls],
        blocked=trajectory["info"].get("blocked", 0),
        repeats=len(calls) - len({json.dumps(c, sort_keys=True) for c in calls}),
        cost=sum(u["cost"] for u in usage),
        tokens=sum(u["total_tokens"] for u in usage),
        revision=revision,
    )
    (folder / "result.json").write_text(json.dumps(result))
    print("score", result["score"], "steps", result["steps"], "cost", result["cost"])


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], int(sys.argv[3]), Path(sys.argv[4]))
