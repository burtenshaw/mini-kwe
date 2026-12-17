"""Edit, recover, commit and reload through a real TodoMVC application."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from browser_cases import launch, sandbox
from todo_site import CHECKSUM, Checklist, ConditionalList

from minikwe import interaction, row_scope
from minikwe.browser import Browser, Screen

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Browser as Engine

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(
    not Path(f"/out/browser/runtime/{CHECKSUM}.zip").is_file(),
    reason="needs the TodoMVC runtime zip from the HF bucket",
)


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with playwright.sync_playwright() as pw, launch(pw) as browser:
        yield browser


def act(driver: Browser, op: str, item: dict, value: str = "") -> Screen:
    assert driver.perform(dict(op=op, id=item["ref"], value=value)) == "executed"
    return driver.observe()


@pytest.mark.parametrize(
    ("family", "seed"), [("add", 312000), ("rename", 312060), ("remove", 312120), ("finish", 312180)]
)
def test_keyboard_actions_and_independent_reload(engine: Engine, family: str, seed: int):
    with sandbox(engine) as page:
        task = Checklist(family, seed, "vanillajs")
        task.start(page)
        initial = task.state_digest()
        driver = Browser(page, keyboard=True)
        view = act(driver, "CLICK", next(i for i in driver.observe().items if i["text"] == "All"))
        assert len([i for i in view.items if i.get("inline")]) == 6
        names = re.findall(r'"([^"]+)"', task.goal)
        if family == "add":
            field = next(i for i in view.items if i["editable"])
            assert "single-line" in driver.perform(dict(op="TYPE", id=field["ref"], value=names[0] + "\n"))
            assert task.state_digest() == initial and not driver.observe().item({"id": field["ref"]})["value"]
            view = act(driver, "TYPE", field, names[0])
            assert task.state_digest() == initial and not task.verify()["passed"]
            assert "choose Enter" in driver.perform(dict(op="KEY", id=field["ref"], value="Control+w"))
            act(driver, "KEY", field, "Enter")
        else:
            title = next(i for i in view.items if i.get("inline") and i["text"] == names[0])
            if family == "finish":
                check = next(i for i in view.items if i["type"] == "checkbox" and names[0] in i["context"])
                assert check["checked"] == "false"
                act(driver, "CLICK", check)
            elif family == "remove":
                view = act(driver, "HOVER", title)
                close = next(i for i in view.items if i["tag"] == "button" and names[0] in i["context"])
                assert "×" in close["label"], close
                act(driver, "CLICK", close)
            else:
                for text, key in [("Wrong draft", "Escape"), (names[1], "Enter")]:
                    view = act(driver, "DBLCLICK", title)
                    edit = next(i for i in view.items if i.get("focused") and i["editable"])
                    act(driver, "TYPE", edit, text)
                    act(driver, "KEY", edit, key)
                    if key == "Escape":
                        assert task.state_digest() == initial and not task.verify()["passed"]
                        title = next(i for i in driver.screen.items if i.get("inline") and i["text"] == names[0])
        assert task.state_digest() != initial
        assert task.verify()["passed"], task.verify()
        page.reload()
        assert task.verify()["passed"]


def test_wrong_row_and_pending_input_cannot_pass(engine: Engine):
    with sandbox(engine) as page:
        task = Checklist("finish", 312181, "vanillajs")
        task.start(page)
        page.get_by_text("All", exact=True).click()
        target = re.search(r'"([^"]+)"', task.goal)[1]
        rows = page.locator(".todo-list li")
        wrong = next(row for row in rows.all() if row.locator("label").inner_text() != target)
        wrong.locator(".toggle").click()
        assert task.verify()["collateral"] == 1
        wrong.locator(".toggle").click()
        rows.filter(has_text=target).locator(".toggle").click()
        page.locator(".new-todo").fill("Unsaved work")
        verdict = task.verify()
        assert verdict["checks"]["records"] and verdict["checks"]["reloaded"] and not verdict["passed"]


@pytest.mark.parametrize(("app", "seed"), [("vanillajs", 512000), ("jquery", 512001)])
def test_reused_removal_id_cannot_delete_a_different_row(engine: Engine, app: str, seed: int) -> None:
    with sandbox(engine) as page:
        task = Checklist("prune", seed, app)
        task.start(page)
        driver = Browser(page, keyboard=True)
        view = act(driver, "CLICK", next(i for i in driver.observe().items if i["text"] == "All"))
        exception = re.search(r'"([^"]+)"', task.goal)[1]
        remove = [r for r in task.starting if r["completed"] and r["title"] != exception]
        assert len(remove) == 4
        for row in remove:
            title = next(i for i in view.items if i.get("inline") and i["text"] == row["title"])
            view = act(driver, "HOVER", title)
            (ref,) = interaction.row_removals(view)
            action = dict(op="CLICK", id=ref, row=row["title"], checked=True)
            initial = task.saved()
            for wrong in ({"checked": False}, {"checked": "true"}, {"row": exception}):
                assert "row check failed" in interaction.perform(driver, action | wrong, "guarded")
                assert task.saved() == initial
            assert interaction.perform(driver, action, "guarded") == "executed"
            previous, view = view, driver.observe()
            changes = interaction.visible_changes(previous, view)
            assert "no longer visible" in changes and row["title"] in changes and exception not in changes
            assert not interaction.visible_changes(view, view)
            assert "row check failed" in interaction.perform(driver, action, "guarded")
            assert len(task.saved()) == len(initial) - 1
        assert task.verify()["passed"] and task.verify()["lost"] == 0


def test_ambiguous_list_label_cannot_confirm_a_deletion(engine: Engine) -> None:
    with sandbox(engine) as page:
        page.set_content(
            "<ul>" + '<li><input type="checkbox">A<button aria-label="Remove"></button></li>' * 2 + "</ul>"
        )
        driver = Browser(page, keyboard=True)
        assert interaction.row_removals(driver.observe()) == {"2": None, "4": None}
        assert "row check failed" in interaction.perform(
            driver, dict(op="CLICK", id="2", row="A", checked=False), "guarded"
        )


@pytest.mark.parametrize(("app", "seed"), [("vanillajs", 662000), ("jquery", 662001)])
def test_preview_matches_whole_tags_and_stops_a_correctly_identified_wrong_row(engine: Engine, app: str, seed: int):
    with sandbox(engine) as page:
        task = ConditionalList("intersection", seed, app)
        task.start(page)
        driver = Browser(page, visual=True)
        view = act(driver, "CLICK", next(i for i in driver.observe().items if i["text"] == "All"))
        tag = re.search(r'"([^"]+)"', task.goal)[1]
        original = task.state_digest()
        assert len(row_scope.rows(view)) == 10
        assert "PREVIEW" in interaction.prompt(view, task.goal, [], "scope", 23)
        selection = dict(op="PREVIEW", contains=tag, checked=False)
        assert "Removal preview only" in interaction.perform(driver, selection, "scope")
        targets = {r["title"] for r in task.starting if r not in task.wanted}
        assert len(targets) == 3 and driver.removal_plan == dict.fromkeys(targets, False)
        protected = next(r["title"] for r in task.wanted if not r["completed"])
        assert tag in protected
        for title in [protected, *sorted(targets)]:
            label = next(i for i in view.items if i.get("inline") and i["text"] == title)
            view = act(driver, "HOVER", label)
            (ref,) = interaction.row_removals(view)
            action = dict(op="CLICK", id=ref, row=title, checked=False)
            if title == protected:
                assert "Outside" in interaction.perform(driver, action, "scope")
                assert task.state_digest() == original
            else:
                assert interaction.perform(driver, action, "scope") == "executed"
                view = driver.observe()
        assert task.verify()["passed"]


def test_preview_rejects_bad_conditions_and_blocks_a_bulk_delete(engine: Engine):
    with sandbox(engine) as page:
        task = ConditionalList("exceptions", 662102, "jquery")
        task.start(page)
        driver = Browser(page, visual=True)
        view = act(driver, "CLICK", next(i for i in driver.observe().items if i["text"] == "All"))
        keep = re.findall(r'"([^"]+)"', task.goal)
        request = {"op": "PREVIEW", "checked": True, "except": keep}
        assert "preview only" in interaction.perform(driver, request, "scope")
        assert len(driver.removal_plan) == 3 and not driver.removal_plan.keys() & set(keep)
        clear = next(i for i in view.items if i["text"] == "Clear completed")
        assert "blocked" in interaction.perform(driver, dict(op="CLICK", id=clear["ref"]), "scope")
        for bad in ({"checked": "false"}, {"except": ["absent"]}, {"only": []}, {"unknown": True}):
            assert "Invalid" in interaction.perform(driver, request | bad, "scope")
            assert not driver.removal_plan
        assert "preview only" in interaction.perform(driver, dict(op="PREVIEW", only=keep), "scope")
        assert driver.removal_plan == dict.fromkeys(keep, True) and task.saved() == task.starting


@pytest.mark.parametrize(("app", "seed"), [("vanillajs", 692180), ("jquery", 692180)])
def test_filtered_preview_and_premature_finish_do_not_edit_the_list(engine: Engine, app: str, seed: int):
    with sandbox(engine) as page:
        task = ConditionalList("intersection", seed, app)
        task.start(page)
        driver = Browser(page, visual=True)
        view = driver.observe()
        completed = list(row_scope.rows(view))
        assert row_scope.partial_list(view) and len(completed) == 5
        wrong = dict(op="PREVIEW", only=completed[:2])
        assert interaction.perform(driver, wrong, "coverage").startswith("Filtered list.")
        assert not driver.removal_plan
        view = act(driver, "CLICK", next(i for i in view.items if i["text"] == "All"))
        preview = dict(op="PREVIEW", contains="booked", checked=False)
        assert interaction.perform(driver, preview, "coverage").startswith("Removal preview only.")
        titles = sorted(driver.removal_plan)
        assert len(titles) == 3 and not set(titles).intersection(completed)
        for title in titles:
            view = act(driver, "HOVER", next(i for i in view.items if i.get("inline") and i["text"] == title))
            (ref,) = interaction.row_removals(view)
            if title == titles[-1]:
                before = task.state_digest()
                assert title in interaction.perform(driver, {"op": "DONE"}, "coverage")
                assert task.state_digest() == before and not task.verify()["passed"]
            action = dict(op="CLICK", id=ref, row=title, checked=False)
            assert interaction.perform(driver, action, "coverage") == "executed"
            view = driver.observe()
        assert not row_scope.remaining(driver)
        assert interaction.perform(driver, {"op": "DONE"}, "coverage") == "finished"
        assert task.verify()["passed"]
