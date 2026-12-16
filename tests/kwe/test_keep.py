import json
from pathlib import Path

import pytest

from minikwe.agent import KEEP, POLICIES, KnowledgeAgent, Router, ScopedTools, ToolModel, restore_reasoning
from minikwe.office import workspace_for


def test_context_tracks_completed_turns_only():
    history = [
        {"role": "system"},
        {"role": "assistant", "tool_calls": [{"id": "a"}]},
        {"role": "tool", "tool_call_id": "a"},
        {"role": "assistant"},
        {"role": "user"},
        {"role": "assistant"},
    ]
    request = [dict(m) for m in history]
    restore_reasoning(request, ["first", "", "third"])
    assert [m.get("reasoning") for m in request] == [None, "first", None, None, None, "third"]
    assert all("reasoning" not in m for m in history)
    with pytest.raises(ValueError):
        restore_reasoning(request, ["missing turn"])


def test_recovery_keeps_call_budget_and_never_executes_partial_batch(tmp_path: Path):
    ws = workspace_for(KEEP["publisherkeep"], tmp_path, tmp_path / "out")
    router = Router()
    router.card = True
    model = ToolModel(router, ws.tools, 16384, KEEP["deliberatekeep"])
    agent = KnowledgeAgent(
        model,
        ScopedTools(ws.tools, ws.execute),
        step_limit=2,
        system_template=POLICIES[model.policy],
        instance_template="",
    )
    model.reasoning.append("transient")
    cutoff = {"role": "assistant", "extra": {"usage": {"finish": "length"}}}
    agent.n_calls = 1
    assert "smaller step" in agent.execute_actions(cutoff)[0]["content"]
    write = dict(name="write", arguments=json.dumps(dict(name="memo.txt", content="wrong")))
    partial = agent.execute_actions(dict(cutoff, tool_calls=[dict(id="a", function=write)]))
    assert partial[0]["tool_call_id"] == "a" and "Nothing executed" in partial[0]["content"]
    assert not list(ws.outputs.iterdir())
    agent.n_calls = 2
    assert agent.execute_actions(cutoff)[0]["extra"]["exit_status"] == "Truncated"
    assert "transient" not in str(agent.serialize())


def test_record_excludes_private_fields_even_when_sampling_and_retention_are_independent():
    model = ToolModel(Router(), [], 16384, "deliberate")
    model.router.keep = True
    for card, finish in [(False, "stop"), (True, "stop"), (True, "length")]:
        model.router.card = card
        model.router.usage.append(dict(finish=finish, cost=0.01))
        message = model.record(dict(role="assistant", content="answer", reasoning="private"))
        assert message["content"] == "answer" and message["extra"]["cost"] == 0.01
        assert "reasoning" not in message and "private" not in str(model.serialize())
    assert model.reasoning == ["private", ""]
    assert model.router.usage[-1]["reasoning_characters"] == 7
