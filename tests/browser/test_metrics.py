import pytest
from browser_cases import cases
from browser_metrics import calendar_matches, check_cohort, confirmation, form_matches, stratified, summarize

from minikwe.browser import EpisodeRouter, limits_for


def test_radio_and_all_fields_must_match_even_when_native_reward_ignores_radio_position():
    goal = 'Check the 2nd radio button and enter the number "-5" into the 1st textbox.'
    buttons = [dict(type="radio", checked=v) for v in ("false", "true", "false")]
    fields = [dict(type="text", value=v) for v in ("-5", "", "")]
    assert form_matches(goal, buttons + fields)
    assert not form_matches(goal, buttons[1:] + buttons[:1] + fields)
    assert not form_matches(goal, buttons + fields[::-1])
    assert not form_matches(goal, buttons + fields[:2] + fields[:1])


def test_mixed_samples_exclude_earlier_seeds_and_pair_interruptions():
    def keys(split: str) -> set[tuple[str, int]]:
        return {(c.family, c.seed) for c in cases(split)}

    earlier = set().union(*(keys(s) for s in ("dev", "test", "recovery_dev", "recovery_test")))
    dev, test = keys("mixed_dev"), keys("mixed_test")
    assert not earlier & (dev | test) and not dev & test
    assert len(dev) == 47 and len(test) == 201
    cohort = cases("mixed_test")
    assert len(cohort) == 228 and len({c.family for c in cohort if c.transfer}) == 10
    assert {(c.family, c.seed) for c in cohort if c.suite == "accepted"} == {
        (c.family, c.seed) for c in cohort if c.suite == "dropped"
    }


def test_equal_setting_weight_with_paired_branches_and_repeats():
    def pair(suite: str, fixture: str, before: bool, after: bool) -> tuple[dict, dict]:
        common = dict(suite=suite, fixture=fixture)
        return dict(**common, passed=before), dict(**common, passed=after)

    pairs = [
        pair("wob", "one", False, True),
        pair("wob", "two", False, True),
        pair("desk", "three", True, False),
        pair("accepted", "four", False, True),
        pair("dropped", "four", False, False),
    ]
    assert stratified(pairs * 2) == {
        "requests": 4,
        "baseline": 1 / 3,
        "candidate": 1 / 2,
        "paired": {"delta": 1 / 6, "interval": [1 / 6, 1 / 6]},
    }


def test_wrong_screen_worker_or_missing_arm_fails_closed():
    catalog = dict(runtime="r", chromium="c", entries={"foo": dict(split="test", fixture="screen")})
    row = dict(batch="a", key="foo", revision="rev", runtime="r", chromium="c", split="test", fixture="screen")
    trials = [dict(**row, policy=p, sha256=p) for p in ("old", "new")]
    check_cohort([trials], ["old", "new"], catalog, "test")
    for key in ("fixture", "revision", "policy", "sha256", "split", "runtime", "chromium"):
        with pytest.raises(AssertionError):
            check_cohort([[trials[0], {**trials[1], key: "old"}]], ["old", "new"], catalog, "test")
    with pytest.raises(AssertionError):
        check_cohort([trials[:1]], ["old", "new"], catalog, "test")


def test_event_must_start_in_window_and_last_the_full_duration() -> None:
    goal = 'Create a 1.5 hours event named "Gym", between 12PM and 4PM.'
    assert calendar_matches(goal, "Gym 12pm to 1:30pm Cancel Create")
    assert calendar_matches(goal, "2:30pm to 4pm")
    assert not calendar_matches(goal, "11:30am to 1pm")
    assert not calendar_matches(goal, "3pm to 4:30pm")
    assert not calendar_matches(goal, "1pm to 2pm")
    assert not calendar_matches(goal, "No selection")


def test_cross_site_rates_pair_implementations_and_distinguish_all_six_settings() -> None:
    earlier = {(c.suite, c.family, c.seed) for c in cases("cross_dev")}
    pairs = []
    for case in cases("cross_test"):
        assert (case.suite, case.family, case.seed) not in earlier
        both = dict(suite=case.suite, family=case.family, seed=case.seed, fixture=str(case.seed))
        pairs.append(
            (dict(**both, passed=case.suite == "wob"), dict(**both, passed=case.suite in ("desk", "jquery", "draft")))
        )
    assert len(pairs) == 122
    stats = stratified(pairs * 2)
    assert stats["requests"] == 90
    assert stats["baseline"] == 1 / 6 and stats["candidate"] == 1 / 3 and stats["paired"]["interval"] == [1 / 6, 1 / 6]


def test_fresh_comparison_uses_common_model_limits_and_no_unscored_hover_task() -> None:
    dev, test = cases("fresh_dev"), cases("fresh_test")
    assert len({c.key for c in dev + test}) == len(dev) + len(test)
    assert "hover-shape" not in {c.family for c in test}
    assert len({c.family for c in test if c.transfer}) == 8
    split, arms = confirmation(dict(split="fresh_dev", baseline="pointmemorykeep", challenger="reviewkeep"))
    assert split == "fresh_test" and arms == ["pointmemorykeep", "reviewkeep", "layoutkeep", "upstreamkeep"]
    assert {limits_for(arm).tokens for arm in arms} == {16384}
    assert all(EpisodeRouter(limits_for(p), p).keep for p in arms[:-1])
    with pytest.raises(ValueError):
        EpisodeRouter(limits_for("guidekeep"), "guidekeep")
    assert limits_for("guide").tokens == 4096
    common = dict(status="done", passed=True, counts={}, cost=0, calls=1, tokens=1, operations=["DONE/"])
    joint = summarize(
        [
            dict(common, suite=key, events=[event, "review"])
            for key, event in (("accepted", "interruption"), ("reverted", "defaulted"))
        ]
    )
    assert joint["reviewed"] == 2 and joint["interrupted"] == joint["repaired"] == 1
