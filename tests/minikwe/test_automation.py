import json
from concurrent.futures import ThreadPoolExecutor

import pytest

pytest.importorskip("automationbench")

from minikwe.automation import N_TASKS, run


def test_simulated_writes_are_isolated_and_grader_ignores_claims():
    def label_mail(prompt, tools, execute):
        assert "stakeholder" in prompt
        assert "initial_state" not in prompt and "assertions" not in prompt
        assert {tool["function"]["name"] for tool in tools} == {
            "api_search",
            "api_fetch",
            "get_current_time",
            "base64_encode",
        }
        assert all("world" not in tool["function"]["parameters"]["properties"] for tool in tools)
        assert json.loads(execute("get_current_time", {}))["date"] == "2026-03-03"
        assert json.loads(execute("api_search", {"query": "gmail labels", "top_k": 1}))["count"] == 1
        denied = execute("api_fetch", {"url": "https://example.invalid", "method": "GET"})
        assert json.loads(denied)["error"]["code"] == 404
        url = "https://gmail.googleapis.com/gmail/v1/users/me/labels"
        label = json.loads(execute("api_fetch", {"url": url, "method": "POST", "body": {"name": "KWE test"}}))
        assert label["name"] == "KWE test"
        assert label in json.loads(execute("api_fetch", {"url": url, "method": "GET"}))["labels"]
        return "I completed every step."

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcome, repeated = pool.map(run, [0, 0], [label_mail, label_mail])
    assert outcome == repeated
    assert outcome["score"] == 0 and not outcome["passed"]
    assert outcome["details"]["scored"] == len(outcome["details"]["failed"]) > 0
    assert outcome["details"]["excluded"] > 0
    assert "params" not in json.dumps(outcome)


def test_all_public_tasks_keep_canonical_ids_and_unique_fingerprints():
    results = [run(index, lambda *_: "") for index in range(N_TASKS)]
    assert {result["details"]["example_id"] for result in results} == set(range(30))
    assert len({result["details"]["contract_sha256"] for result in results}) == 30
    for offset in range(0, 30, 6):
        assert len({result["details"]["domain"] for result in results[offset : offset + 6]}) == 6
    for index in (-1, 30):
        with pytest.raises(IndexError):
            run(index, lambda *_: "")


def test_scoped_mail_and_history():
    def exercise(prompt, tools, execute):
        assert {t["function"]["name"] for t in tools} >= {"send_email", "write_cells", "recall"}
        message = {"to": "receiver@example.com", "subject": "Quarterly update", "body": "Café costs 10 EUR"}
        assert "single-line" in execute("send_email", dict(message, subject="Broken\nBcc: other@example.com"))
        assert "rectangular" in execute(
            "write_cells", dict(spreadsheet="ss", tab="Orders", start="A1", rows=[[1, 2], [3]])
        )
        assert "No matches" in execute("recall", {"term": ""})
        sent = execute("send_email", message)
        assert sent.startswith("Record 1") and "id" in json.loads(sent.split("\n", 1)[1])
        assert "already sent" in execute("send_email", message)
        assert "messages/send" in execute("recall", {"term": ""})
        assert "1 …" in execute("recall", {"term": '"id"'})
        return "Done"

    assert not run(0, exercise, policy="ledger")["passed"]


def test_failed_calls_blocked_until_state_changes():
    def exercise(prompt, tools, execute):
        bad = {"url": "https://example.invalid", "method": "GET"}
        assert "404" in execute("api_fetch", bad)
        assert "blocked" in execute("api_fetch", bad)
        assert "No changes" in execute("changes", {})
        url = "https://gmail.googleapis.com/gmail/v1/users/me/labels"
        assert "KWE" in execute("api_fetch", dict(method="POST", url=url, body={"name": "KWE"}))
        assert "KWE" in execute("changes", {})
        assert "404" in execute("api_fetch", bad)
        return "Done"

    assert not run(0, exercise, policy="steward")["passed"]


def test_repeated_lookups_resume_after_change():
    def exercise(prompt, tools, execute):
        url = "https://gmail.googleapis.com/gmail/v1/users/me/labels"
        read = dict(method="GET", url=url)
        assert "Record 1" in execute("api_fetch", read)
        assert "Record 2" in execute("api_fetch", read)
        assert "paused" in execute("api_fetch", dict(reversed(list(read.items()))))
        assert "KWE" in execute("api_fetch", dict(method="POST", url=url, body={"name": "KWE"}))
        assert "KWE" in execute("api_fetch", read)
        return "Done"

    assert not run(0, exercise, policy="dispatch")["passed"]
