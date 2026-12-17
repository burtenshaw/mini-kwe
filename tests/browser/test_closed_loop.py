from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from browser_cases import DEVELOPMENT, SITE, TRANSFER, MiniWoB, cases, launch, sandbox
from desk_site import Desk

from minikwe.browser import Browser, Screen
from minikwe.web import prediction_from

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Browser as Engine

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not SITE.is_dir(), reason="needs the MiniWoB++ site from the HF browser runtime")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with playwright.sync_playwright() as pw, launch(pw) as browser:
        yield browser


def test_partitions_and_cold_families():
    dev, test = cases("dev"), cases("test")
    assert len({c.key for c in dev + test}) == len(dev) + len(test) == 246
    assert len({c.family for c in test if c.transfer}) == 13
    assert not {c.family for c in dev}.intersection(c.family for c in test if c.transfer)
    assert sum(c.suite == "desk" and c.seed % 3 == 1 for c in test) == 36


@pytest.mark.parametrize(("family", "seed"), [(family, 521 + i) for i, family in enumerate(DEVELOPMENT + TRANSFER)])
def test_browser_resets_to_same_screen(engine: Engine, family: str, seed: int):
    samples = []
    for _ in range(2):
        with sandbox(engine) as tab:
            task = MiniWoB(family, seed)
            task.start(tab)
            screen = Browser(tab).observe()
            assert task.goal and screen.items and not task.terminal() and not task.verify()["passed"]
            assert "reward-display" not in screen.body and len(screen.index().nodes) == len(screen.items)
            samples.append((task.goal, screen.fingerprint))
    assert samples[0] == samples[1]


def pick(screen: Screen, **criteria: str) -> str:
    return next(i["ref"] for i in screen.items if all(i[k] == v for k, v in criteria.items()))


def test_real_selection_wrong_choice_and_reset(engine: Engine):
    for correct in (False, True):
        with sandbox(engine) as tab:
            task = MiniWoB("choose-list", 309)
            task.start(tab)
            driver = Browser(tab)
            first = driver.observe()
            goal = task.goal.removeprefix("Select ").removesuffix(" from the list and click Submit.")
            control = first.item({"id": pick(first, tag="select")})
            other = next(x for x in control["options"] if x != goal)
            assert not task.verify()["passed"]
            assert driver.perform({"op": "SELECT", "id": control["ref"], "value": other}) == "executed"
            second = driver.observe()
            assert second.item({"id": control["ref"]})["value"] == other
            if correct:
                assert driver.perform({"op": "SELECT", "id": control["ref"], "value": goal}) == "executed"
            screen = driver.observe()
            assert driver.perform({"op": "CLICK", "id": pick(screen, tag="button")}) == "executed"
            assert task.terminal() and task.verify()["passed"] == correct


def test_no_hidden_or_remote_controls(engine: Engine):
    with sandbox(engine) as tab:
        desk = Desk("route_ticket", 8)
        desk.start(tab)
        assert not tab.evaluate("""() => fetch("https://outside.invalid/").then(() => true, () => false)""")
        tab.set_content(
            '<input type=hidden value=secret><button style="display:none">Target</button><button disabled>Disabled</button><input id=x><select><option>Option</option></select>'
        )
        driver = Browser(tab)
        screen = driver.observe()
        assert len(screen.items) == 3 and "secret" not in str(screen) and "Target" not in str(screen)
        assert driver.perform(prediction_from("no response")) == "invalid action or ID"
        assert driver.perform({"op": "CLICK", "id": "1"}).startswith("disabled")
        assert driver.perform({"op": "SELECT", "id": "3", "value": "missing"}) == "choose a displayed option"
        assert driver.perform({"op": "TYPE", "id": "2", "value": "preserved"}) == "executed"
        assert driver.observe().item({"id": "2"})["value"] == "preserved"
        assert driver.perform({"op": "DONE"}) == "finished" and not desk.verify()["passed"]
