"""mini-SWE-agent's trajectory and limits with scoped knowledge-work tools."""

import json
import os
import time
from collections.abc import Callable
from pathlib import Path

import requests

from minikwe import config as cfg
from minikwe.config import CARD, CARD_OFF, KEEP, POLICIES
from minisweagent.agents.default import DefaultAgent

MODEL = "Qwen/Qwen4-35B-A3B:deepinfra"
ROUTER = "https://router.huggingface.co/v1/chat/completions"

# Keep the original module exports for tools and study scripts.
BASE, CHECKPOINT, GUIDE, FOCUS = cfg.BASE, cfg.CHECKPOINT, cfg.GUIDE, cfg.FOCUS
PUBLISH, PUBLISHERS, ANALYZE = cfg.PUBLISH, cfg.PUBLISHERS, cfg.ANALYZE
WORKFLOW, NAVIGATE = cfg.WORKFLOW, cfg.NAVIGATE
WORKFLOW_POLICIES, BROWSER_PROMPTS, OFFICE_PROMPTS = cfg.WORKFLOW_POLICIES, cfg.BROWSER_PROMPTS, cfg.OFFICE_PROMPTS
guide_draft, workflow_checkpoint = cfg.guide_draft, cfg.workflow_checkpoint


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
        self.keep = False
        self.card = False
        self.card_sampling = False
        self.session = requests.Session()

    def complete(self, messages: list[dict], tools: list[dict], limit: int, role: str) -> dict:
        sampling = {"temperature": 0}
        if (self.card or self.card_sampling) and role == "agent":
            sampling = CARD_OFF if self.effort == "none" else CARD
        payload = dict(
            model=MODEL,
            messages=messages,
            **sampling,
            reasoning_effort=self.effort if role == "agent" else "none",
            max_tokens=limit,
        )
        if tools:
            payload["tools"] = tools
        start = time.monotonic()
        for attempt in range(4):
            response = self.session.post(
                ROUTER,
                headers={"Authorization": "Bearer " + os.environ["HF_TOKEN"]},
                json=payload,
                timeout=(15, 150),
                allow_redirects=False,
            )
            if response.status_code not in (429, 500, 502, 503, 504, 520) or attempt == 3:
                response.raise_for_status()
                break
            time.sleep(2**attempt)
        data = response.json()
        choice = data["choices"][0]
        self.usage.append(
            dict(
                data["usage"],
                role=role,
                effort=payload["reasoning_effort"],
                limit=payload["max_tokens"],
                model=data["model"],
                sampling={k: payload[k] for k in sampling},
                keep=(self.keep or self.card) and role == "agent",
                prior_chars=sum(len(m.get("reasoning") or "") for m in payload["messages"]),
                seconds=time.monotonic() - start,
                finish=choice["finish_reason"],
                attempts=attempt + 1,
            )
        )
        fields = {"content", "role", "tool_calls"}
        if (self.keep or self.card) and role == "agent":
            fields.add("reasoning")
        return {k: v for k, v in choice["message"].items() if k in fields and v is not None}

    def judge(self, prompt: str) -> str:
        return self.complete([{"role": "user", "content": prompt}], [], 4096, "judge").get("content", "")


class ToolModel:
    def __init__(self, router: Router, tools: list[dict], limit: int, policy: str):
        self.policy = policy
        self.router, self.tools, self.limit = router, tools, limit
        self.reasoning: list[str] = []

    @property
    def options(self) -> cfg.Options:
        return cfg.OPTIONS.get(self.policy, cfg.DEFAULT)

    def query(self, messages: list[dict]) -> dict:
        wire = [{k: v for k, v in m.items() if k != "extra"} for m in messages]
        tools = self.options.prepare(self, wire)
        if self.router.card:
            restore_reasoning(wire, self.reasoning)
        return self.record(self.router.complete(wire, tools, self.limit, "agent"))

    def record(self, message: dict) -> dict:
        reasoning = message.pop("reasoning", "")
        usage = self.router.usage[-1]
        if self.router.card:
            usage["reasoning_characters"] = sum(map(len, self.reasoning))
            self.reasoning.append("" if usage["finish"] == "length" else reasoning)
        message["extra"] = {"cost": usage.get("cost", 0), "usage": usage}
        return message

    def publishing_tools(self, wire: list[dict]) -> list[dict]:
        saved = any(m.get("content", "").startswith("Saved ") for m in wire if m["role"] == "tool")
        turns = sum(m["role"] == "assistant" for m in wire)
        cut = bool(self.router.usage) and self.router.usage[-1]["finish"] == "length"
        draft = turns >= 14 and not saved
        self.router.effort = "none" if draft or cut else "low"
        if draft or cut:
            wire.append({"role": "user", "content": cfg.SAVE})
            return [t for t in self.tools if t["function"]["name"] in ("write", "export", "append")]
        return self.tools

    def delivery_tools(self, wire: list[dict]) -> list[dict]:
        names = {t["function"]["name"] for t in self.tools}
        turns = sum(m["role"] == "assistant" for m in wire)
        if names == {"find"} and turns >= 4:
            wire.append({"role": "user", "content": "Choose the first action now using the evidence gathered."})
            return []
        if "write" not in names:
            return self.tools
        repeats = sum(m.get("content", "").startswith("Already tried.") for m in wire if m["role"] == "tool")
        saved = any(m.get("content", "").startswith("Saved ") for m in wire if m["role"] == "tool")
        if (turns >= 12 or repeats >= 2) and not saved:
            wire.append({"role": "user", "content": cfg.DELIVER})
            return [t for t in self.tools if t["function"]["name"] == "write"]
        if turns >= 18 and saved:
            return [t for t in self.tools if t["function"]["name"] not in ("search", "query")]
        return self.tools

    def format_message(self, **kwargs) -> dict:
        return kwargs

    def get_template_vars(self) -> dict:
        return {}

    def serialize(self) -> dict:
        info = dict(model=MODEL, policy=self.policy, effort=self.router.effort)
        if self.router.card:
            info.update(card=True, keep=True, limit=self.limit)
        return {"info": info}


def restore_reasoning(wire: list[dict], reasoning: list[str]) -> None:
    """Reattach prior completed turns only to the outgoing request. Never serialize them into the trace."""
    for msg, content in zip((m for m in wire if m["role"] == "assistant"), reasoning, strict=True):
        if content:
            msg["reasoning"] = content


class ScopedTools:
    def __init__(self, tools: list[dict], execute: Callable[[str, dict], str], focus: bool = False):
        self.focus = focus
        self.seen: set[str] = set()
        self.names = {t["function"]["name"] for t in tools}
        self.call = execute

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
        if self.focus and name in ("query", "find", "search") and key in self.seen:
            return "Already tried. Change the search, inspect sample rows or proceed with available evidence."
        self.seen.add(key)
        result = str(self.call(name, args))
        if self.focus and name == "query" and '"rows": []' in result:
            result += " No rows. Check DISTINCT values and CAST numeric text AS REAL."
        return result if len(result) <= 24000 else result[:24000] + "\n[truncated; narrow the request]"

    def get_template_vars(self) -> dict:
        return {"names": sorted(self.names)}

    def serialize(self) -> dict:
        return {"info": {"tools": sorted(self.names)}}


class BudgetedTools(ScopedTools):
    """Bound requests independently of model turns. Writes invalidate cached reads."""

    def __init__(self, tools: list[dict], execute: Callable, budget: int = 120):
        super().__init__(tools, execute)
        self.remaining = budget
        self.blocked = 0
        self.writes: set[str] = set()
        self.reads: set[str] = set()

    def execute(self, action: dict) -> str:
        if self.remaining <= 0:
            self.blocked += 1
            return "Tool budget exhausted."
        self.remaining -= 1
        name = action["name"]
        try:
            args = json.loads(action["arguments"])
        except json.JSONDecodeError:
            return super().execute(action)
        if not isinstance(args, dict) or name not in self.names:
            return super().execute(action)
        write = (name == "api_fetch" and str(args.get("method", "GET")).upper() not in ("GET", "HEAD")) or name in (
            "write",
            "append",
        )
        key = json.dumps([name, args], sort_keys=True)
        cache = self.writes if write else self.reads
        if key in cache:
            self.blocked += 1
            return "Duplicate blocked. Use the earlier result, change the query or move to the next deliverable."
        result = super().execute(action)
        cache.add(key)
        if write:
            self.reads.clear()
        return result

    def serialize(self) -> dict:
        info = super().serialize()
        info["info"].update(blocked=self.blocked, remaining=self.remaining)
        return info


class KnowledgeAgent(DefaultAgent):
    reminded = reviewed = False

    def nudge(self, content: str) -> list[dict]:
        return self.add_messages({"role": "user", "content": content})

    def delivers(self) -> bool:
        return self.model.router.effort == "low" and "write" in self.env.names

    def query(self) -> dict:
        if isinstance(self.env, BudgetedTools) and not self.env.remaining:
            self.model.tools = []
            self.nudge("Tool budget exhausted. Summarize completed and unresolved work.")
        remaining = self.config.step_limit - self.n_calls
        if self.delivers() and self.n_calls in (10, 20, 27):
            self.nudge(cfg.REMIND.format(remaining))
        checkpoint = self.model.options.checkpoint
        if checkpoint and (note := checkpoint(self.messages, remaining)):
            self.add_messages(note)
        return super().query()

    def execute_actions(self, message: dict) -> list[dict]:
        options = self.model.options
        calls = message.get("tool_calls", [])
        cut = message["extra"]["usage"]["finish"] == "length"
        if cut and options.expand and self.model.limit < options.expand:
            self.model.limit = options.expand
            if not calls:
                return self.nudge(cfg.RECOVER)
        if calls:
            reject = "Truncated batch. Nothing executed. Split into smaller calls."
            return self.add_messages(
                *[
                    dict(role="tool", tool_call_id=c["id"], content=reject if cut else self.env.execute(c["function"]))
                    for c in calls
                ]
            )
        if self.n_calls < self.config.step_limit:
            if cut and (options.retry or self.model.router.card):
                return self.nudge(options.retry or cfg.RETRY)
            if not cut and options.review and not self.reviewed:
                self.reviewed = True
                return self.nudge(options.review)
        if self.delivers() and not self.reminded:
            if '"outputs": {}' in self.env.execute({"name": "inventory", "arguments": "{}"}):
                self.reminded = True
                return self.nudge(cfg.EMPTY)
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
    policy: str = "verify",
    steps: int = 40,
    limit: int | None = None,
) -> str:
    router.card = policy in KEEP
    if router.card:
        policy = KEEP[policy]
    if limit is None:
        limit = 16384 if router.card else 4096
    model = ToolModel(router, tools, limit, policy)
    router.effort = model.options.effort
    agent = KnowledgeAgent(
        model,
        BudgetedTools(tools, execute, model.options.budget)
        if model.options.budget
        else ScopedTools(tools, execute, model.options.focus),
        system_template=POLICIES[policy],
        instance_template="{{ task }}",
        output_path=trace,
        step_limit=steps,
        cost_limit=0.25,
        wall_time_limit_seconds=1200,
    )
    return agent.run(prompt)["submission"]
