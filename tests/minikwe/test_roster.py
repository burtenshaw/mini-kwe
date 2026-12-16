import json

import pytest

pytest.importorskip("automationbench")

from minikwe.agent import KEEP, POLICIES
from minikwe.automation import run


def test_roster_checks_distinct_records_against_reads_without_changing_state() -> None:
    def exercise(prompt: str, tools: list[dict], execute) -> str:
        assert {t["function"]["name"] for t in tools} == {
            "api_search",
            "api_fetch",
            "base64_encode",
            "get_current_time",
            "review_roster",
        }
        name = "Review candidate (A)"
        url = "https://gmail.googleapis.com/gmail/v1/users/me/labels"
        args = dict(include=[name, "unlisted-77"], exclude=[name.upper()])
        assert "two arrays" in execute("review_roster", {"include": name})
        assert "two arrays" in execute("review_roster", {"include": [], "exclude": [" "]})
        assert json.loads(execute("api_fetch", dict(method="POST", url=url, body={"name": name})))["name"] == name
        assert json.loads(execute("review_roster", args))["unseen"] == [name.lower(), "unlisted-77"]
        read = dict(method="GET", url=url)
        before = execute("api_fetch", read)
        report = json.loads(execute("review_roster", args))
        assert report["repeated"] == [name.lower()]
        assert report["unseen"] == ["unlisted-77"]
        assert report["included"] == 2 and report["excluded"] == 1
        assert name in report["evidence"][name.lower()]["excerpts"][0]
        assert execute("api_fetch", read) == before
        repeated = json.loads(execute("review_roster", dict(include=[name], exclude=[])))
        assert not repeated["repeated"] and not repeated["unseen"]
        assert repeated["evidence"][name.lower()]["matching_reads"] == 2
        assert len(repeated["evidence"][name.lower()]["excerpts"]) == 1
        return "Done"

    assert KEEP["rosterkeep"] == "roster"
    assert POLICIES["roster"].startswith(POLICIES["deliberate"])
    assert not run(0, exercise, policy="roster")["passed"]
