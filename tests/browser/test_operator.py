"""Reachability checks using newly exposed controls and only information available on screen."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from browser_cases import SITE, MiniWoB, launch, sandbox
from desk_site import Desk

from minikwe.browser import Browser
from minikwe.interaction import control, final_button, perform, remember

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Browser as Engine

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not SITE.is_dir(), reason="needs the MiniWoB++ site from the HF browser runtime")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with playwright.sync_playwright() as pw, launch(pw) as browser:
        yield browser


def click(driver: Browser, ref: str) -> None:
    assert driver.perform({"op": "CLICK", "id": ref}) == "executed"
    driver.observe()


def test_picker_uses_visible_list_not_clipped_native_input(engine: Engine):
    with sandbox(engine) as tab:
        task = MiniWoB("form-sequence-3", 2105)
        task.start(tab)
        option, button = re.fullmatch(
            'Choose (.+) from the dropdown, then click the button labeled "(.+)".', task.goal
        ).groups()
        driver = Browser(tab, rich=True)
        first = driver.observe()
        assert not any(i["tag"] == "select" for i in first.items)
        click(driver, next(i["ref"] for i in first.items if i.get("dropdown")))
        click(driver, next(i["ref"] for i in driver.screen.items if i["tag"] == "li" and i["text"] == option))
        assert not any(i["tag"] == "li" for i in driver.screen.items)
        click(driver, next(i["ref"] for i in driver.screen.items if i["text"] == button))
        assert task.verify()["passed"]


@pytest.mark.parametrize(("seed", "correction"), [(234, False), (235, True), (236, True)])
def test_stepper_context_and_correction(engine: Engine, seed: int, correction: bool):
    with sandbox(engine) as tab:
        task = MiniWoB("order-food", seed)
        task.start(tab)
        driver = Browser(tab, rich=True)
        driver.observe()

        def adjust(symbol: str, hint: str) -> None:
            click(driver, next(i["ref"] for i in driver.screen.items if i["text"] == symbol and hint in i["context"]))

        if correction:
            initial = driver.screen.fingerprint
            adjust("+", "")
            assert initial != driver.screen.fingerprint
            adjust("-", "")
            assert initial == driver.screen.fingerprint
        if "one of each" in task.goal:
            for name in task.goal.split(": ")[1].split(", "):
                adjust("+", name)
        else:
            for _ in range(int(task.goal.split()[1])):
                adjust("+", task.goal.split()[-1])
        click(driver, next(i["ref"] for i in driver.screen.items if i["tag"] == "button"))
        assert task.verify()["passed"]


def test_record_memory_survives_first_write(engine: Engine):
    with sandbox(engine) as tab:
        desk = Desk("handoff_tickets", 1515)
        desk.start(tab)
        tab.get_by_role("link", name="Tickets").click()
        driver = Browser(tab, rich=True)
        records = {}
        first, second = re.findall(r"T-\d+", desk.goal)
        seen = remember(driver.observe(), desk.goal, records)
        assert set(records) == {first, second} and "most recent list" not in seen
        original = records[first][0]
        other = records[second][0].split("Owner=")[1].split(",")[0]
        tab.get_by_text(first, exact=True).click()
        tab.get_by_text("Edit ticket", exact=True).click()
        tab.get_by_label("Owner").select_option(label=other)
        tab.get_by_text("Save ticket", exact=True).click()
        tab.get_by_text("Tickets", exact=True).click()
        updated = remember(driver.observe(), desk.goal, records)
        assert original in updated and "most recent list" in updated
        assert records[first][0] != records[first][1] and other in records[first][1]
        assert not desk.verify()["passed"]


def test_menu_hover_exposes_unseen_option_before_selection(engine: Engine):
    with sandbox(engine) as tab:
        task = MiniWoB("click-menu", 133741)
        task.start(tab)
        parent, leaf = task.goal.removeprefix("Select ").split(">")
        driver = Browser(tab, structured=True)
        first = driver.observe()
        assert leaf not in str(first.items)
        (branch,) = [item for item in first.items if item["text"] == parent]
        assert "HOVER" in control(branch), branch
        assert driver.perform({"op": "HOVER", "id": branch["ref"]}) == "executed"
        assert not task.terminal()
        opened = driver.observe()
        assert leaf in opened.body, opened
        click(driver, next(i["ref"] for i in opened.items if i["text"] == leaf))
        assert task.verify()["passed"]


def test_disclosure_is_separate_from_selecting_a_name(engine: Engine):
    with sandbox(engine) as tab:
        task = MiniWoB("navigate-tree", 133440)
        task.start(tab)
        driver = Browser(tab, structured=True)
        target = re.search(r'"([^"]+)"', task.goal)[1]
        assert target not in {i["text"] for i in driver.observe().items}
        for _ in range(20):
            entry = next((i for i in driver.screen.items if i["text"] == target), None)
            if entry:
                assert entry["entry"] in ("file", "folder")
                click(driver, entry["ref"])
                break
            expand = next(i for i in driver.screen.items if i.get("disclosure") == "expand")
            assert expand["branch"] in control(expand)
            click(driver, expand["ref"])
            assert not task.terminal()
        assert task.verify()["passed"]


def test_ready_draft_needs_visible_submit(engine: Engine):
    with sandbox(engine) as tab:
        task = MiniWoB("form-sequence-2", 133621)
        task.start(tab)
        driver = Browser(tab, structured=True)
        click(driver, [x for x in driver.observe().items if x["type"] == "radio"][1]["ref"])
        box = next(x["ref"] for x in driver.screen.items if x["type"] == "text")
        driver.perform({"op": "TYPE", "id": box, "value": "11"})
        finish = final_button(driver.observe())
        assert "Submit" in finish and not task.verify()["passed"]
        before = driver.screen.fingerprint
        assert "still open" in perform(driver, {"op": "DONE"}, "finalize")
        assert before == driver.observe().fingerprint and not task.terminal()
        click(driver, next(i["ref"] for i in driver.screen.items if control(i) == finish))
        assert task.verify()["passed"]


def test_review_does_not_force_submission(engine: Engine):
    with sandbox(engine) as tab:
        tab.set_content("<input value=draft><button onclick='document.body.remove()'>Submit</button>")
        driver = Browser(tab, structured=True)
        first = driver.observe()
        done = {"op": "DONE", "value": "User requested a draft only"}
        assert "repeat DONE" in perform(driver, done, "finalize")
        assert perform(driver, done, "finalize") == "finished"
        assert driver.observe() == first


def test_slider_keyboard_adjustment_and_real_submission(engine: Engine):
    with sandbox(engine) as tab:
        task = MiniWoB("form-sequence", 232120)
        task.start(tab)
        driver = Browser(tab, widgets=True)
        target, position = re.search(r"Select (-?\d+) with the slider, click the (\d)", task.goal).groups()
        (slider,) = [i for i in driver.observe().items if "slider" in i]
        assert "at most" in driver.perform(dict(op="ADJUST", id=slider["ref"], value="500"))
        assert driver.perform(dict(op="ADJUST", id=slider["ref"], value=target)) == "executed"
        assert driver.observe().item(slider_id := {"id": slider["ref"]})["slider"] == target
        assert driver.screen.item(slider_id)["slider"] in control(driver.screen.item(slider_id))
        click(driver, [x for x in driver.screen.items if x["type"] == "checkbox"][int(position) - 1]["ref"])
        click(driver, next(i["ref"] for i in driver.screen.items if i["text"] == "Submit"))
        assert task.verify()["passed"]


def test_select_multiple_and_scroll_disabled_text(engine: Engine):
    with sandbox(engine) as tab:
        tab.set_content(
            "<select multiple><option>A</option><option disabled>B</option><option>C</option></select>"
            "<textarea rows=2 disabled onscroll=\"document.querySelector('button').disabled=false\">"
            + "text\n" * 80
            + "last line</textarea><button disabled>Next</button>"
        )
        driver = Browser(tab, widgets=True)
        choices, text, button = driver.observe().items
        assert choices["selected"] == [] and text["scroll"] == 0 and button["disabled"]
        assert "disabled" in driver.perform(dict(op="SELECT", id=choices["ref"], value=["A", "B"]))
        assert driver.perform(dict(op="SELECT", id=choices["ref"], value=["A", "C"])) == "executed"
        assert driver.observe().items[0]["selected"] == ["A", "C"]
        assert driver.perform(dict(op="SCROLL", id=text["ref"], value="bottom")) == "executed"
        _, bottom, button = driver.observe().items
        assert bottom["scroll"] == 100 and bottom["tail"].endswith("last line") and not button["disabled"]


@pytest.mark.parametrize(("length", "end"), [(1, "4:30am"), (2, "5am"), (3, "5:30am")])
def test_calendar_drag_produces_the_expected_visible_time_editor(engine: Engine, length: int, end: str):
    with sandbox(engine) as tab:
        task = MiniWoB("daily-calendar", 232000)
        task.start(tab)
        driver = Browser(tab, widgets=True)
        slots = [i for i in driver.observe().items if "slot" in i]
        assert len(slots) == 48
        busy = next(i["ref"] for i in slots if i["slot"]["busy"])
        assert "continuous" in driver.perform(dict(op="DRAG", id=busy, to=busy))
        assert driver.perform(dict(op="DRAG", id=slots[8]["ref"], to=slots[7 + length]["ref"])) == "executed"
        editor = driver.observe()
        assert f"4am to {end}" in " ".join(editor.body.split()), editor.body
        assert not task.terminal()
        click(driver, next(i["ref"] for i in editor.items if i["text"] == "Cancel"))
        assert all(i["text"] != "Create" for i in driver.screen.items)
        assert not task.verify()["passed"]


def test_clicking_an_icon_updates_only_its_post(engine: Engine):
    with sandbox(engine) as tab:
        task = MiniWoB("social-media-all", 232240)
        task.start(tab)
        driver = Browser(tab, widgets=True)
        action, user = re.search(r'"(\w+)" button on all posts by (@\w+)', task.goal).groups()
        original = driver.observe()
        choices = [i for i in original.items if i["label"] == action.lower() and user in i["context"].split()]
        assert choices and not any(i.get("pressed") for i in original.items)
        for i, choice in enumerate(choices):
            click(driver, choice["ref"])
            assert sum(bool(x.get("pressed")) for x in driver.screen.items) == i + 1
        click(driver, next(i["ref"] for i in driver.screen.items if i["text"] == "Submit"))
        assert task.verify()["passed"]
