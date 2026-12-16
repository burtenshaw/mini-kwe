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

    for policy in ("basic", "upstream"):
        arms = [dict(r, policy=policy) if r["policy"] == "basic" else r for r in rows]
        result = compare(arms, split, choice, baseline=policy)["web"]
        assert result[policy]["score"] == 0 and result["strict"]["wins"] == 1
        for broken in (
            arms[1:],
            arms + [arms[0]],
            [dict(arms[0], details=dict(details, expected_op="TYPE")), *arms[1:]],
        ):
            with pytest.raises(ValueError):
                compare(broken, split, choice, baseline=policy)
    with pytest.raises(ValueError):
        compare(rows, {"web": {"holdout": [7, 8], "dev": [8]}}, choice)

    repeated = [
        dict(r, replicate=run, score=int(run == 0 and r["score"]), passed=run == 0 and r["passed"])
        for run in (1, 0)
        for r in rows
    ]
    summary = compare(repeated, split, choice, repeats=2)["web"]
    assert summary["candidate"]["tasks"] == 2 and summary["candidate"]["trials"] == 4
    assert summary["candidate"]["runs"] == [dict(score=0.5, pass_count=1), dict(score=0, pass_count=0)]
    assert summary["strict"] == dict(delta=0.25, interval=[0, 0.5], wins=1, ties=1, losses=0)
    for broken in (
        repeated[:-1],
        [dict(repeated[0], replicate=0), *repeated[1:]],
        [dict(r, task_id="wrong") if r["replicate"] and r["index"] == 7 else r for r in repeated],
    ):
        with pytest.raises(ValueError):
            compare(broken, split, choice, repeats=2)


def test_replay_rejects_misaligned_steps():
    action = dict(website="example", available=True, rendered=True, expected_op="CLICK")
    a = dict(website="example", actions=[action, dict(action, expected_op="TYPE")])
    b = dict(website="example", actions=a["actions"][::-1])
    rows = [
        dict(suite="replay", task_id="example", index=2, policy=p, details=d, revision="test")
        for p, d in (("upstream", a), ("checkpoint", b))
    ]
    with pytest.raises(ValueError, match="fixtures"):
        compare(rows, {"replay": {"holdout": [2]}}, {"web": {"challenger": "checkpoint"}}, baseline="upstream")
