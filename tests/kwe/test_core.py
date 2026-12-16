import hashlib
import json
from pathlib import Path

import pytest
from jinja2 import StrictUndefined, Template
from pydantic import ValidationError

from minikwe.agent import KnowledgeConfig, Router, solve, tool
from minikwe.analyst import Analyst
from minikwe.config import ARMS, BASE, SYSTEM

OFFICE = ["append", "evidence", "export", "inventory", "query", "read", "search", "write"]
PLAIN = ["append", "inventory", "query", "read", "search", "write"]
API = [tool("api_search", "Find endpoints.", query="string"), tool("api_fetch", "Call an endpoint.", url="string")]


def call(i: int, function: str, **args) -> dict:
    return {"id": f"c{i}", "type": "function", "function": {"name": function, "arguments": json.dumps(args)}}


def reply(*calls: dict, content: str = "", reasoning: str = "") -> dict:
    return {"role": "assistant", "content": content, "reasoning": reasoning} | (
        {"tool_calls": list(calls)} if calls else {}
    )


@pytest.mark.parametrize(
    ("arm", "names", "digest"),
    [
        ("publisher", OFFICE, "9062097ea6f08a4b"),
        ("adaptive", OFFICE, "9062097ea6f08a4b"),
        ("guide", ["inspect", "locate"], "9b44f557942f6531"),
        ("deliberate", ["api_fetch", "api_search", "base64_encode", "get_current_time"], "2295ab959f151879"),
        ("checkpoint", PLAIN, "19b7888c2a314571"),
        ("checkpoint", ["find"], "85e82f7aa9bdba5e"),
        ("basic", PLAIN, "1a041829d5cb195b"),
    ],
)
def test_system_prompt_follows_tools_and_matches_archived_arms(arm: str, names: list[str], digest: str):
    config = KnowledgeConfig(**ARMS[arm])
    text = Template(config.system_template, undefined=StrictUndefined).render(names=names, extra=config.extra)
    assert hashlib.sha256(text.encode()).hexdigest()[:16] == digest


@pytest.mark.parametrize(
    ("names", "bare"), [(OFFICE, False), (["inspect", "locate"], False), (["api_fetch"], False), ([], True)]
)
def test_extra_instructions_append_to_the_tool_specific_prompt(names: list[str], bare: bool):
    plain, extended = (Template(SYSTEM).render(names=names, extra=extra) for extra in ("", "Use revise."))
    assert extended == plain + "\nUse revise." and plain.startswith(BASE) and (plain == BASE) == bare


def test_adaptive_office_episode_keeps_reasoning_retries_and_saves(tmp_path: Path, scripted):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "orders.csv").write_text("client,amount\nA,37\n")
    ws = Analyst(tmp_path / "in", tmp_path / "out")
    router = scripted(
        [
            (reply(call(1, "inventory"), reasoning="look"), "stop"),
            (reply(reasoning="hand arithmetic"), "length"),
            (reply(call(2, "write", name="a.md", content="Total 37"), reasoning="save"), "stop"),
            (reply(call(3, "write", name="b.md", content="partial"), reasoning="long"), "length"),
            (reply(content="Saved a.md."), "stop"),
        ]
    )
    trace = tmp_path / "trace.json"
    assert solve("Report totals.", ws.tools, ws.execute, router=router, trace=trace, policy="adaptive") == "Saved a.md."
    assert [p["reasoning_effort"] for p in router.sent] == ["low", "low", "none", "low", "none"]
    assert {p["max_tokens"] for p in router.sent} == {16384}
    assert router.sent[0]["temperature"] == 1.0 and router.sent[2]["presence_penalty"] == 1.5
    assert {t["function"]["name"] for t in router.sent[2]["tools"]} == {"write", "export", "append"}
    history = router.sent[2]["messages"]
    assert history[2]["reasoning"] == "look" and "reasoning" not in history[4]
    assert history[5]["content"].startswith("Truncated. Nothing saved") and history[-1]["content"].startswith("Save")
    assert "Nothing executed" in router.sent[4]["messages"][-2]["content"]
    assert ws.artifacts() == {"a.md": "Total 37"}
    saved = json.loads(trace.read_text())
    assert (
        saved["info"]["exit_status"] == "Submitted" and saved["info"]["policy"] == "adaptive" and saved["info"]["keep"]
    )
    assert saved["messages"][2]["reasoning"] == "look"
    assert [u["reasoning_characters"] for u in router.usage] == [0, 4, 4, 8, 8]


@pytest.mark.parametrize(
    ("arm", "status", "calls", "limit", "temperature"),
    [
        ("deliberate", "Truncated", 2, 4096, 0),
        ("deliberatecard", "Submitted", 3, 16384, 1.0),
        ("deliberatehigh", "Submitted", 3, 16384, 1.0),
        ("basic", "Truncated", 2, 4096, 0),
    ],
)
def test_cutoff_reply_ends_frozen_arms_and_retries_model_card_arms(
    tmp_path: Path, scripted, arm: str, status: str, calls: int, limit: int, temperature: float
):
    router = scripted(
        [
            (reply(call(1, "api_search", query="labels"), reasoning="find"), "stop"),
            (reply(reasoning="spin"), "length"),
            (reply(content="Done."), "stop"),
        ]
    )
    trace = tmp_path / "trace.json"
    solve("Label mail.", API, lambda name, args: "{}", router=router, trace=trace, policy=arm, steps=50)
    assert json.loads(trace.read_text())["info"]["exit_status"] == status and len(router.sent) == calls
    assert {(p["max_tokens"], p["temperature"]) for p in router.sent} == {(limit, temperature)}
    assert all(("reasoning" in json.dumps(p["messages"])) == ARMS[arm].get("keep", True) for p in router.sent[1:])
    if calls == 3:
        assert router.sent[2]["messages"][-1]["content"].startswith("Your reply was cut off")


def test_unknown_arms_and_options_fail_before_any_request(tmp_path: Path):
    with pytest.raises(KeyError):
        solve("x", API, print, router=Router(), trace=tmp_path / "t.json", policy="proof")
    with pytest.raises(ValidationError):
        solve("x", API, print, router=Router(), trace=tmp_path / "t.json", kepp=True)
    router = Router()
    router.effort, router.card = "none", True
    assert router.payload([], API, 64, "agent")["presence_penalty"] == 1.5
    judge = router.payload([], API, 4096, "judge")
    assert judge["temperature"] == 0 and judge["reasoning_effort"] == "none" and "top_p" not in judge
