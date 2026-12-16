import json

import pytest

pytest.importorskip("automationbench")

from minikwe.agent import POLICIES
from minikwe.automation import run
from minikwe.workflow_round import workflow_checkpoint


@pytest.mark.parametrize(("policy", "count"), [("catalog", 8), ("runbook", 6)])
def test_catalog_preserves_search_order_and_full_endpoint_details(policy: str, count: int) -> None:
    request = {"query": "list messages", "top_k": count}
    endpoints = []

    def native(prompt, tools, execute):
        assert "api_schema" not in {t["function"]["name"] for t in tools}
        endpoints.extend(json.loads(execute("api_search", request))["results"])
        return ""

    def explore(prompt, tools, execute):
        assert "api_schema" in {t["function"]["name"] for t in tools}
        assert "api_search" in execute("api_schema", {"id": endpoints[-1]["id"]})
        results = json.loads(execute("api_search", request))["results"]
        assert len(results) == len(endpoints) > 2
        assert results[:2] == endpoints[:2]
        for short, full in zip(results[2:], endpoints[2:], strict=True):
            assert short == {k: full[k] for k in ("id", "method", "url", "description")}
            assert json.loads(execute("api_schema", {"id": short["id"]})) == full
        assert "404" in execute("api_fetch", {"url": "https://example.invalid", "method": "GET"})
        return ""

    assert POLICIES[policy].startswith(POLICIES["deliberate"])
    assert run(0, native, policy="reconcile") == run(0, explore, policy=policy)


def test_progress_checkpoint_counts_batched_reads_and_resets_after_a_decision() -> None:
    def request(method: str) -> dict:
        return {"function": {"name": "api_fetch", "arguments": json.dumps({"method": method})}}

    read = {"role": "assistant", "tool_calls": [request("GET")]}
    batch = {"role": "assistant", "tool_calls": [request("GET"), request("HEAD"), request("GET")]}
    write = {"role": "assistant", "tool_calls": [request("GET"), request("POST")]}
    history = [read] * 9 + [batch]
    assert POLICIES["progress"] == POLICIES["reconcile"]
    assert workflow_checkpoint([batch] * 9, 41) is None
    assert workflow_checkpoint([read] * 11, 39) is None
    assert workflow_checkpoint([write, *history], 39) is None
    assert workflow_checkpoint(history, 0) is None
    reminder = workflow_checkpoint(history, 40)
    assert reminder and "12 read requests" in reminder["content"] and reminder["extra"]["workflow_checkpoint"]
    assert workflow_checkpoint([*history, reminder, read], 39) is None
    assert workflow_checkpoint([*history, reminder, *history], 30)
