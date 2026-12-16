import pytest
from analysis import compare
from optimize import select


def test_prevent_holdout_leakage_and_missing_pairs():
    plan = {"office": {"dev": [1, 2], "holdout": [5]}}
    rows = [
        dict(suite="office", policy=p, score=score, passed=False, cost=cost, index=i, task_id=str(i))
        for p, score, cost in [("basic", 0.5, 0.1), ("first", 0.6, 0.2), ("second", 0.6, 0.1)]
        for i in [1, 2]
    ]
    assert select(rows, plan, ["first", "second"])["office"]["challenger"] == "second"
    for broken in (rows[:-1], rows + [rows[0]], rows + [dict(rows[0], index=5)]):
        with pytest.raises(ValueError):
            select(broken, plan, ["first", "second"])
    with pytest.raises(ValueError):
        select(rows, {"office": {"dev": [1, 2], "holdout": [2]}}, ["first", "second"])


def test_paired_score_and_identity():
    split = {"web": {"holdout": [7, 8]}}
    choice = {"web": {"challenger": "focus"}}
    details = dict(element=True, operation=True, available=True, rendered=True, expected_op="CLICK", website="example")
    rows = [
        dict(
            policy=policy,
            index=i,
            task_id=str(i),
            suite="web",
            revision="r",
            score=int(i == 7 and policy == "focus"),
            status="Submitted",
            passed=i == 7 and policy == "focus",
            cost=0,
            steps=1,
            errors=0,
            truncations=0,
            repeats=0,
            tokens=12,
            seconds=1,
            details=details,
            length_stops=0,
        )
        for i in (7, 8)
        for policy in ("focus", "basic")
    ]
    summary = compare(rows, split, choice)["web"]
    assert summary["paired"]["delta"] == 0.5 and summary["strict"]["wins"] == 1
    for field in ("task_id", "revision"):
        with pytest.raises(ValueError):
            compare(rows[:-1] + [dict(rows[-1], **{field: "x"})], split, choice)
