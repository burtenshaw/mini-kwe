"""Zapier AutomationBench 1.5 public workflows, using its simulated API toolset."""

import asyncio
import json
import os
from collections.abc import Callable
from importlib.metadata import version

from automationbench.domains import PUBLIC_DOMAINS, get_combined_dataset
from automationbench.rubric import create_rubric, partial_credit, task_completed_correctly
from automationbench.runner import AutomationBenchEnv
from automationbench.tools.api import API_INTERFACE_VERSION
from verifiers.types import AssistantMessage, State, ToolCall

from minikwe.workflow import Catalog, Discussions, Roster, Workflow

TASKS_PER_DOMAIN = 5
N_TASKS = TASKS_PER_DOMAIN * len(PUBLIC_DOMAINS)
Solver = Callable[[str, list[dict], Callable[[str, dict], str]], str]


class _ApiEnv(AutomationBenchEnv):
    def __post_init__(self) -> None:
        """Skip the standalone verifiers rollout hooks, which install process-wide signal handlers."""


def run(index: int, solve: Solver, *, policy: str = "") -> dict:
    """Interleave the six domains while preserving Zapier's canonical example IDs."""
    if not 0 <= index < N_TASKS:
        raise IndexError(f"AutomationBench public task index must be in [0, {N_TASKS})")
    row, domain = divmod(index, len(PUBLIC_DOMAINS))
    dataset = get_combined_dataset(PUBLIC_DOMAINS)
    if len(dataset) != N_TASKS:
        raise ValueError("Unexpected public task count. Install the pinned AutomationBench release.")
    env = _ApiEnv(dataset=dataset, rubric=create_rubric(), toolset="api", max_turns=50)
    state = asyncio.run(env.setup_state(State(dataset[domain * TASKS_PER_DOMAIN + row])))

    def execute(name: str, arguments: dict) -> str:
        # This one simulated service forwards requests to a live provider when a key is present.
        if (
            name == "api_fetch"
            and os.getenv("OPENAI_API_KEY")
            and "api.openai.com" in str(arguments.get("url")).lower()
        ):
            return json.dumps({"error": {"code": 403, "message": "External model calls are disabled."}})
        call = ToolCall(id="call", name=name, arguments=json.dumps(arguments))
        messages = [AssistantMessage(tool_calls=[call])]
        return asyncio.run(env.env_response(messages, state))[0].content

    prompt = "\n\n".join(message["content"] for message in state["prompt"])
    if policy == "discuss":
        discussions = Discussions(env._all_oai_tools, execute)
        solve(prompt, discussions.tools, discussions.execute)
    elif policy == "roster":
        roster = Roster(env._all_oai_tools, execute)
        solve(prompt, roster.tools, roster.execute)
    elif policy in ("catalog", "runbook"):
        catalog = Catalog(env._all_oai_tools, execute)
        solve(prompt, catalog.tools, catalog.execute)
    elif policy in ("clerk", "ledger", "steward", "coordinator", "dispatch", "specialist"):
        workflow = Workflow(
            env._all_oai_tools,
            execute,
            ledger=policy not in ("clerk", "specialist"),
            guard=policy == "steward",
            watch=policy == "dispatch",
        )
        solve(prompt, workflow.tools, workflow.execute)
    else:
        solve(prompt, env._all_oai_tools, execute)
    score = partial_credit(state)
    checks = state["_assertion_results"]
    return {
        "task_id": state["info"]["task_name"],
        "score": score,
        "passed": bool(task_completed_correctly(state)),
        "details": {
            "version": version("automation-bench"),
            "api_version": API_INTERFACE_VERSION,
            "domain": PUBLIC_DOMAINS[domain],
            "example_id": state["example_id"],
            "contract_sha256": state["_task_contract_sha256"],
            "scored": sum(not check["excluded"] for check in checks),
            "excluded": sum(check["excluded"] for check in checks),
            "failed": [check["type"] for check in checks if not check["excluded"] and not check["passed"]],
        },
    }
