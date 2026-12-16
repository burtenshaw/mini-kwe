import json
from collections.abc import Callable

import pytest

pytest.importorskip("automationbench")

from minikwe.agent import KEEP, POLICIES
from minikwe.automation import N_TASKS, run


def test_discussions_reuse_listed_ids_and_match_native_reads() -> None:
    exercised = set()

    def exercise(prompt: str, tools: list[dict], execute: Callable) -> str:
        assert "read_discussion" in {t["function"]["name"] for t in tools}
        assert "native" in execute("read_discussion", {"kind": "channel", "id": "not-listed"})
        assert "kind" in execute("read_discussion", {"kind": "other", "id": ""})

        def get(url: str, **params) -> dict:
            return json.loads(execute("api_fetch", dict(method="GET", url=url, params=params)))

        chat = "https://slack.com/api"
        mail = "https://gmail.googleapis.com/gmail/v1/users/me"
        for kind, url, field, key in (
            ("channel", chat + "/conversations.list", "channels", "id"),
            ("thread", mail + "/messages", "messages", "threadId"),
        ):
            request = {"kind": kind, "id": ""}
            assert json.loads(execute("read_discussion", request)) == []
            listed = get(url)
            ids = list(dict.fromkeys(item[key] for item in listed.get(field, []) if item.get(key)))
            assert json.loads(execute("read_discussion", request)) == ids
            if not ids:
                continue
            opened = json.loads(execute("read_discussion", dict(kind=kind, id=ids[0])))
            assert json.loads(execute("read_discussion", request)) == ids[1:]
            if kind == "thread":
                assert opened["reads"] == 1
                assert opened["history"] == get(f"{mail}/threads/{ids[0]}")
            else:
                history = get(chat + "/conversations.history", channel=ids[0], limit=40)
                assert opened["history"] == history
                roots = [m["ts"] for m in history["messages"] if m.get("reply_count")]
                assert opened["reads"] == 1 + min(len(roots), 4)
                assert opened["remaining_roots"] == roots[4:]
                assert opened["replies"] == [
                    get(chat + "/conversations.replies", channel=ids[0], ts=ts, limit=20) for ts in roots[:4]
                ]
                if roots:
                    exercised.add("replies")
            exercised.add(kind)
        return "Done"

    assert KEEP["discusskeep"] == "discuss"
    assert POLICIES["discuss"].startswith(POLICIES["deliberate"])
    for index in range(N_TASKS):
        run(index, exercise, policy="discuss")
        if exercised == {"channel", "thread", "replies"}:
            break
    assert exercised == {"channel", "thread", "replies"}
