import json

import pytest

pytest.importorskip("huggingface_hub")
from arena_traces import features, mode, near_misses, reply  # noqa: E402

RESPONSE = {"task_type": "retrieve", "status": "SUCCESS", "retrieved_data": [9], "error_details": None}


def step(action: dict, outcome: str = "executed", body: str = "page") -> dict:
    return dict(before=dict(body=body), action=action, outcome=outcome)


@pytest.mark.parametrize(
    ("trace", "expected"),
    [
        ({"steps": [step({"op": "DONE", "value": RESPONSE}, "finished")]}, ["RETRIEVE", "SUCCESS"]),
        (
            {"steps": [step({"op": "DONE", "task_type": "NAVIGATE", "status": "NOT_FOUND_ERROR"}, "finished")]},
            ["NAVIGATE", "NOT_FOUND_ERROR"],
        ),
        ({"steps": [], "answer": json.dumps({"op": "DONE", "value": RESPONSE}) + "\n"}, ["RETRIEVE", "SUCCESS"]),
        ({"steps": [], "answer": "The bio was saved."}, ["", ""]),
        ({"steps": [step({"op": "DONE", "value": json.dumps(RESPONSE)}, "finished")]}, ["RETRIEVE", "SUCCESS"]),
        ({"steps": [step({"op": "DONE", "value": RESPONSE}, "invalid final response")], "answer": None}, ["", ""]),
    ],
)
def test_reply_reads_only_accepted_or_saved_final_responses(trace, expected):
    assert reply(trace) == expected


def test_one_label_per_trial_follows_the_first_failing_stage():
    base = dict(passed=False, ended="done", reported="SUCCESS", failed=[])
    assert mode(base | {"passed": True, "ended": "actions"}) == "passed"
    assert mode(base | {"ended": "actions", "reported": ""}) == "no final response"
    assert mode(base | {"reported": "NOT_FOUND_ERROR", "failed": ["missing_navigation_event"]}) == "reported failure"
    assert mode(base | {"failed": ["missing_navigation_event"]}) == "missing or wrong site request"
    assert mode(base | {"failed": ["retrieved_data_array_values_mismatch"]}) == "wrong final response"


def test_features_count_rejections_and_repeats_on_the_same_page_only():
    steps = [
        step({"op": "CLICK", "id": "3"}),
        step({"op": "CLICK", "id": "3"}, "no visible change"),
        step({"op": "CLICK", "id": "3"}, body="other page"),
        step({"op": "TYPE", "id": "9", "value": "x"}, "not an editable field"),
        step({"op": "DONE", "value": RESPONSE}, "finished"),
    ]
    trace = dict(steps=steps, pages=[dict(url="a"), dict(url="b"), dict(url="a")])
    row = dict(
        id=7,
        site="reddit",
        policy="sitekeep",
        status="done",
        verdict=dict(
            passed=False, checks=[dict(assertions=[["missing_navigation_event", "failure"], ["x", "success"]])]
        ),
    )
    got = features(trace, row)
    assert (got["rejected"], got["unchanged"], got["repeated"], got["pages"]) == (1, 1, 1, 2)
    assert got["failed"] == ["missing_navigation_event"]
    assert got["ops"] == {"CLICK": 3, "TYPE": 1, "DONE": 1}
    assert (got["task_type"], got["reported"]) == ("RETRIEVE", "SUCCESS")


def test_audit_flags_spelling_only_misses_but_not_parameter_or_pattern_misses():
    failed = dict(evaluator="NetworkEventEvaluator", status="failure")
    response = dict(evaluator="AgentResponseEvaluator", status="failure")
    expected = [
        dict(expected=dict(task_type="mutate")),
        dict(expected=dict(url=["__REDDIT__/f/machine learning/subscribe.json", "__REDDIT__/f/x/unsubscribe.json"])),
        dict(expected=dict(url="__SHOPPING_ADMIN__/mui/index/render/")),
        dict(expected=dict(url="^__SHOPPING_ADMIN__/catalog/product/save/id/1/back/edit$")),
        dict(expected=dict(url="__REDDIT__/f/Books/subscribe.json"), should_not_exist=True),
    ]
    urls = [
        "http://localhost:9999/f/MachineLearning/subscribe.json",
        "http://localhost:7780/admin/mui/index/render/?namespace=sales_order_grid&filters%5Bstatus%5D=closed",
        "http://localhost:7780/admin/catalog/product/save/id/1/back/edit",
        "http://localhost:9999/f/books/subscribe.json",
    ]
    checks = [response, failed, failed, failed, failed]
    assert near_misses(checks, expected, urls) == ["__REDDIT__/f/machine learning/subscribe.json"]
    passed = [response, dict(failed, status="success"), failed, failed, failed]
    assert near_misses(passed, expected, urls) == []
    assert near_misses(checks, expected, [u.replace("MachineLearning", "machine%20learning") for u in urls]) == []
