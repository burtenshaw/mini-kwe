"""mini-SWE-agent's trajectory and limits with scoped knowledge-work tools."""

import json
import os
import time
from collections.abc import Callable
from pathlib import Path

import requests
from pydantic import ConfigDict

from minikwe.config import ARMS, CARD, CARD_OFF, CUT, EMPTY, REMIND, SAVE, SYSTEM
from minisweagent.agents.default import AgentConfig, DefaultAgent

MODEL = "Qwen/Qwen4-35B-A3B:deepinfra"
ROUTER = "https://router.huggingface.co/v1/chat/completions"


def tool(name: str, description: str, /, **fields: str) -> dict:
    parameters = {
        "type": "object",
        "properties": {key: {"type": kind} for key, kind in fields.items()},
        "required": list(fields),
        "additionalProperties": False,
    }
    return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}


class Router:
    def __init__(self) -> None:
        self.usage: list[dict] = []
        self.effort = "none"
        self.card = self.keep = False
        self.session = requests.Session()

    def payload(self, messages: list[dict], tools: list[dict], limit: int, role: str) -> dict:
        effort = self.effort if role == "agent" else "none"
        sampling = (CARD if effort != "none" else CARD_OFF) if self.card and role == "agent" else dict(temperature=0)
        payload = dict(model=MODEL, messages=messages, reasoning_effort=effort, max_tokens=limit, **sampling)
        return payload | ({"tools": tools} if tools else {})

    def post(self, payload: dict) -> tuple[dict, int]:
        headers = {"Authorization": "Bearer " + os.environ["HF_TOKEN"]}
        for attempt in range(1, 5):
            response = self.session.post(
                ROUTER, headers=headers, json=payload, timeout=(15, 150), allow_redirects=False
            )
            if response.status_code not in (429, 500, 502, 503, 504, 520) or attempt == 4:
                break
            time.sleep(2 ** (attempt - 1))
        response.raise_for_status()
        return response.json(), attempt

    def complete(self, messages: list[dict], tools: list[dict], limit: int, role: str) -> dict:
        payload, start = self.payload(messages, tools, limit, role), time.monotonic()
        data, attempts = self.post(payload)
        choice = data["choices"][0]
        record = dict(role=role, effort=payload["reasoning_effort"], limit=limit, model=data["model"])
        record |= dict(seconds=time.monotonic() - start, finish=choice["finish_reason"], attempts=attempts)
        self.usage.append(data["usage"] | record)
        keep = ("content", "role", "tool_calls") + (("reasoning",) if self.keep and role == "agent" else ())
        return {k: v for k, v in choice["message"].items() if k in keep and v is not None}

    def judge(self, prompt: str) -> str:
        return self.complete([{"role": "user", "content": prompt}], [], 4096, "judge").get("content", "")


class ToolModel:
    def __init__(self, router: Router, tools: list[dict], limit: int, policy: str = "", draft: int = 0):
        self.router, self.tools, self.limit, self.policy, self.draft = router, tools, limit, policy, draft
        self.effort = router.effort

    def query(self, messages: list[dict]) -> dict:
        wire = [{k: v for k, v in m.items() if k != "extra"} for m in messages]
        tools, self.router.effort = self.tools, self.effort
        if self.draft and "write" in {t["function"]["name"] for t in tools}:
            saved = any(m["role"] == "tool" and m["content"].startswith("Saved ") for m in wire)
            cut = bool(self.router.usage) and self.router.usage[-1]["finish"] == "length"
            if cut or (sum(m["role"] == "assistant" for m in wire) >= self.draft and not saved):
                self.router.effort = "none"
                wire.append({"role": "user", "content": SAVE})
                tools = [t for t in tools if t["function"]["name"] in ("write", "export", "append")]
        message = self.router.complete(wire, tools, self.limit, "agent")
        usage = self.router.usage[-1]
        usage["reasoning_characters"] = sum(len(m.get("reasoning") or "") for m in wire)
        message["extra"] = {"cost": usage.get("cost", 0), "usage": usage}
        return message

    def format_message(self, **kwargs) -> dict:
        return kwargs

    def get_template_vars(self) -> dict:
        return {}

    def serialize(self) -> dict:
        info = dict(model=MODEL, policy=self.policy, effort=self.effort, limit=self.limit)
        return {"info": info | dict(card=self.router.card, keep=self.router.keep)}


class ScopedTools:
    def __init__(self, tools: list[dict], execute: Callable[[str, dict], str], guard: bool = False):
        self.guard, self.call = guard, execute
        self.names = {t["function"]["name"] for t in tools}
        self.seen: set[str] = set()

    def execute(self, action: dict) -> str:
        name = action["name"]
        if name not in self.names:
            return "Unknown tool. Choose one of the listed tools."
        try:
            args = json.loads(action["arguments"])
        except json.JSONDecodeError:
            return "Invalid JSON. Supply a complete object, splitting large writes."
        if not isinstance(args, dict):
            return "Arguments must be an object."
        key = json.dumps([name, args], sort_keys=True)
        if self.guard and name in ("query", "find", "search") and key in self.seen:
            return "Already tried. Change the search, inspect sample rows or proceed with available evidence."
        self.seen.add(key)
        result = str(self.call(name, args))
        if self.guard and name == "query" and '"rows": []' in result:
            result += " No rows. Check DISTINCT values and CAST numeric text AS REAL."
        return result if len(result) <= 24000 else result[:24000] + "\n[truncated; narrow the request]"

    def get_template_vars(self) -> dict:
        return {"names": sorted(self.names)}

    def serialize(self) -> dict:
        return {"info": {"tools": sorted(self.names)}}


class KnowledgeConfig(AgentConfig):
    """card: model-card sampling. keep: send earlier reasoning back. retry: continue after a cut-off reply.
    guard: office safeguards. draft: turns without a saved file before an office run may only save."""

    model_config = ConfigDict(extra="forbid")
    system_template: str = SYSTEM
    instance_template: str = "{{ task }}"
    cost_limit: float = 0.25
    wall_time_limit_seconds: int = 1200
    effort: str = "low"
    card: bool = True
    keep: bool = True
    limit: int = 16384
    retry: bool = True
    guard: bool = True
    draft: int = 14
    extra: str = ""


class KnowledgeAgent(DefaultAgent):
    def __init__(self, *args, config_class=KnowledgeConfig, **kwargs):
        super().__init__(*args, config_class=config_class, **kwargs)
        self.reminded = False

    def delivers(self) -> bool:
        """Office safeguards. Off at effort none, which includes the step right after a save-only step."""
        return self.config.guard and "write" in self.env.names and self.model.router.effort != "none"

    def query(self) -> dict:
        if self.delivers() and self.n_calls in (10, 20, 27):
            self.add_messages({"role": "user", "content": REMIND.format(self.config.step_limit - self.n_calls)})
        return super().query()

    def execute_actions(self, message: dict) -> list[dict]:
        calls = message.get("tool_calls", [])
        cut = message["extra"]["usage"]["finish"] == "length"
        if cut:
            message.pop("reasoning", None)
        if calls:
            batch = "Truncated batch. Nothing executed. Split into smaller calls."
            outputs = [batch if cut else self.env.execute(c["function"]) for c in calls]
            return self.add_messages(
                *[dict(role="tool", tool_call_id=c["id"], content=o) for c, o in zip(calls, outputs)]
            )
        if cut and self.config.retry and self.n_calls < self.config.step_limit:
            return self.add_messages({"role": "user", "content": self._render_template(CUT)})
        if self.delivers() and not self.reminded:
            if '"outputs": {}' in self.env.execute({"name": "inventory", "arguments": "{}"}):
                self.reminded = True
                return self.add_messages({"role": "user", "content": EMPTY})
        answer = message.get("content", "")
        status = "Truncated" if cut else "Submitted" if answer.strip() else "Empty"
        return self.add_messages({"role": "exit", "extra": {"exit_status": status, "submission": answer}})


def solve(
    prompt: str,
    tools: list[dict],
    execute: Callable,
    *,
    router: Router,
    trace: Path,
    policy: str = "",
    steps: int = 40,
    **options,
) -> str:
    """Run one episode with the options of the named arm, updated by any explicit options."""
    options = ARMS[policy] | options if policy else options
    config = KnowledgeConfig(**options, step_limit=steps, output_path=trace)
    router.effort, router.card, router.keep = config.effort, config.card, config.keep
    agent = KnowledgeAgent(
        ToolModel(router, tools, config.limit, policy, config.draft),
        ScopedTools(tools, execute, config.guard),
        **config.model_dump(),
    )
    return agent.run(prompt)["submission"]
