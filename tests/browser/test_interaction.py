from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from browser_cases import launch, sandbox

from minikwe.browser import Browser, EpisodeRouter, Limits
from minikwe.interaction import feedback, perform, prompt

if TYPE_CHECKING:
    from collections.abc import Iterator

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def driver() -> Iterator[Browser]:
    with playwright.sync_playwright() as pw, launch(pw) as browser, sandbox(browser) as tab:
        yield Browser(tab)


def test_failed_edit_and_correction(driver: Browser):
    driver.tab.set_content('<label>Due date<input type="date"></label><button>Send</button>')
    first = driver.observe()
    action = {"op": "TYPE", "id": "1", "value": "06/21/2027"}
    refused = perform(driver, action, "resolve")
    assert refused == "invalid native field format" and driver.observe().fingerprint == first.fingerprint
    trace = feedback(first, action, refused, driver.screen)
    next_prompt = prompt(driver.screen, "Set due date", [trace], "resolve", 12)
    assert "REJECTED" in next_prompt and "YYYY-MM-DD" in next_prompt and "06/21/2027" in next_prompt
    action["value"] = "2027-06-21"
    assert perform(driver, action, "resolve") == "executed"
    change = feedback(first, action, "executed", driver.observe())
    assert 'now [1] date Due date current="2027-06-21"' in change


def test_copy_preserves_whitespace_and_requires_visible_proof(driver: Browser):
    driver.tab.set_content("<textarea> Data  here. </textarea><input><p hidden>Saved 981</p>")
    first = driver.observe()
    action = {"op": "TYPE", "id": "2", "from": "1"}
    assert perform(driver, dict(action, **{"from": "2"}), "resolve").startswith("use a different")
    assert perform(driver, action, "resolve") == "executed"
    assert driver.observe().items[1]["value"] == first.items[0]["value"] == " Data  here. "
    done = {"op": "DONE", "value": "Saved 981"}
    assert perform(driver, done, "resolve").startswith("unverified")
    driver.tab.locator("p").evaluate("el => el.hidden=false")
    driver.observe()
    assert perform(driver, dict(done, value="Saved 983"), "resolve").startswith("unverified")
    assert perform(driver, done, "resolve") == "finished"


def test_whole_episode_cap_applies_across_decisions():
    limits = Limits()
    assert (limits.actions, limits.calls, limits.per_decision, limits.tokens) == (24, 32, 8, 4096)
    assert not EpisodeRouter(limits).exhausted()
    assert all(EpisodeRouter(cap).exhausted() for cap in [Limits(calls=0), Limits(seconds=0), Limits(cost=0)])
