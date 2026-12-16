"""Exercise the desk through its visible UI, with all other network requests blocked."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest
from desk_site import FAMILIES, Desk

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page, Route

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with playwright.sync_playwright() as pw, pw.chromium.launch() as browser:
        yield browser


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    blocked = []

    def deny(route: Route) -> None:
        blocked.append(route.request.url)
        route.abort()

    with browser.new_context(service_workers="block") as context:
        context.route("**/*", deny)
        page = context.new_page()
        page.set_default_timeout(2000)
        yield page
        assert not blocked


def _link(page: Page, name: str) -> None:
    page.get_by_role("link", name=name, exact=True).click()


def _button(page: Page, name: str) -> None:
    page.get_by_role("button", name=name, exact=True).click()


def _edit(page: Page, noun: str, ref: str) -> None:
    _link(page, noun.capitalize() + "s")
    _link(page, ref)
    _link(page, f"Edit {noun}")


def _details(page: Page) -> dict[str, str]:
    return dict(zip(page.locator("dt").all_inner_texts(), page.locator("dd").all_inner_texts(), strict=True))


def _save(page: Page, noun: str, fields: dict[str, str]) -> None:
    for label, value in fields.items():
        control = page.get_by_label(label, exact=True)
        if label in ("Owner", "Priority", "Status", "Lead", "Stage", "Category"):
            control.select_option(label=value)
        else:
            control.fill(value)
    _button(page, f"Save {noun}")
    if page.get_by_role("alert").count():
        assert "out of date" in page.get_by_role("alert").inner_text()
        _button(page, "Retry save")
    assert "Saved" in page.get_by_role("status").inner_text()
    page.reload()
    assert fields.items() <= _details(page).items()


def _file(page: Page, goal: str) -> None:
    merchant, category = re.findall(r'"([^"]+)"', goal)
    _link(page, "Expenses")
    _link(page, "New expense")
    _save(page, "expense", {"Merchant": merchant, "Amount (USD)": _amount(goal), "Category": category})


def _amount(goal: str) -> str:
    return re.search(r"USD (\d+\.\d+)", goal)[1]


def _owner(page: Page, ref: str) -> str:
    _link(page, "Tickets")
    _link(page, ref)
    return _details(page)["Owner"]


@pytest.mark.parametrize(("family", "seed"), [(family, seed) for family in FAMILIES for seed in (981600, 981601)])
def test_complete_workflow(page: Page, family: str, seed: int) -> None:
    desk = Desk(family, seed)
    desk.start(page)
    assert not desk.verify()["passed"]
    assert desk.state_digest() == Desk(family, seed).state_digest()
    assert desk.goal not in page.content()
    refs = re.findall(r"[TPE]-\d+", desk.goal)
    values = re.findall(r'"([^"]+)"', desk.goal)
    if family == "route_ticket":
        _edit(page, "ticket", refs[0])
        _save(page, "ticket", {"Owner": values[0], "Priority": values[1]})
    elif family == "resolve_ticket":
        _edit(page, "ticket", refs[0])
        _save(page, "ticket", {"Status": "Resolved", "Resolution": values[0]})
    elif family == "handoff_tickets":
        first, second = (_owner(page, ref) for ref in refs)
        for ref, owner in zip(refs, (second, first)):
            _edit(page, "ticket", ref)
            _save(page, "ticket", {"Owner": owner})
    elif family == "audit_expense":
        _edit(page, "expense", refs[0])
        _save(page, "expense", {"Amount (USD)": _amount(desk.goal), "Category": values[0], "Status": "Approved"})
    elif family in ("file_expense", "replace_expense"):
        if family == "replace_expense":
            _link(page, "Expenses")
            _link(page, refs[0])
            _link(page, "Delete expense")
            _button(page, "Confirm deletion")
            assert refs[0] in page.get_by_role("status").inner_text()
            page.reload()
            assert refs[0] not in page.inner_text("main")
        _file(page, desk.goal)
    elif family == "schedule_project":
        _edit(page, "project", refs[0])
        _save(page, "project", {"Due date": re.search(r"\d{4}-\d\d-\d\d", desk.goal)[0], "Stage": values[0]})
    elif family == "create_project":
        _link(page, "Projects")
        _link(page, "New project")
        due = re.search(r"\d{4}-\d\d-\d\d", desk.goal)[0]
        _save(page, "project", {"Name": values[0], "Lead": values[1], "Due date": due, "Stage": "In progress"})
    elif family == "staff_project":
        owner = _owner(page, refs[0])
        _edit(page, "project", refs[1])
        _save(page, "project", {"Lead": owner, "Stage": "In progress"})
    result = desk.verify()
    assert result["passed"]
    assert result["changed"] == (2 if family in ("handoff_tickets", "replace_expense") else 1)
    assert result["collateral"] == 0
    assert result["conflict_planned"] == result["conflict_injected"] == (seed % 3 == 1)
    assert desk.events.count("conflict") == int(result["conflict_planned"])


def test_partial_and_unrequested_writes(page: Page) -> None:
    desk = Desk("route_ticket", 1221)
    desk.start(page)
    owner, priority = re.findall(r'"([^"]+)"', desk.goal)
    _link(page, "Tickets")
    page.get_by_label("Search tickets").fill(re.search(r"T-\d+", desk.goal)[0])
    page.get_by_label("Search tickets").press("Enter")
    page.get_by_role("table").get_by_role("link").click()
    _link(page, "Edit ticket")
    original = page.get_by_label("Subject").input_value()
    _save(page, "ticket", {"Owner": owner})
    assert not desk.verify()["passed"]
    _link(page, "Edit ticket")
    _save(page, "ticket", {"Priority": priority, "Subject": "Wrong subject"})
    assert not desk.verify()["passed"]
    assert desk.verify()["collateral"] == 1
    _link(page, "Edit ticket")
    _save(page, "ticket", {"Subject": original})
    assert desk.verify()["passed"]


def test_duplicate_and_recovery(page: Page) -> None:
    desk = Desk("file_expense", 1332)
    desk.start(page)
    _file(page, desk.goal)
    assert desk.verify()["passed"]
    saved = desk.state_digest()
    _file(page, desk.goal)
    assert not desk.verify()["passed"]
    assert desk.verify()["collateral"] == 1
    _link(page, "Delete expense")
    _button(page, "Confirm deletion")
    page.reload()
    assert desk.state_digest() == saved
    assert desk.verify()["passed"]


def test_validation_and_conflict_do_not_commit(page: Page) -> None:
    desk = Desk("audit_expense", 1333)
    desk.start(page)
    before = desk.state_digest()
    _edit(page, "expense", re.search(r"E-\d+", desk.goal)[0])
    page.get_by_label("Amount (USD)").fill("-1.25")
    _button(page, "Save expense")
    assert "positive USD amount" in page.get_by_role("alert").inner_text()
    page.get_by_label("Amount (USD)").fill(_amount(desk.goal))
    _button(page, "Save expense")
    assert "out of date" in page.get_by_role("alert").inner_text()
    assert desk.state_digest() == before
    assert desk.events == ["validation", "conflict"]
    _button(page, "Retry save")
    assert desk.state_digest() != before
    assert not desk.verify()["passed"]


def test_unrequested_delete_in_another_workspace(page: Page) -> None:
    desk = Desk("file_expense", 1332)
    desk.start(page)
    _file(page, desk.goal)
    assert desk.verify()["passed"]
    _link(page, "Projects")
    page.get_by_role("table").get_by_role("link").first.click()
    _link(page, "Delete project")
    _button(page, "Confirm deletion")
    page.reload()
    assert not desk.verify()["passed"]
    assert desk.verify()["collateral"] == 1


def test_same_browser_actions_render_identically_for_different_goals(page: Page) -> None:
    routing, staffing = Desk("route_ticket", 5203), Desk("staff_project", 5203)
    assert routing.goal != staffing.goal
    ref = re.search(r"T-\d+", routing.goal)[0]

    def snapshots(tab: Page, desk: Desk) -> list[str]:
        desk.start(tab)
        views = [tab.content()]
        for link in ("Tickets", ref, "Edit ticket"):
            _link(tab, link)
            views.append(tab.content())
        for button in ("Save ticket", "Retry save"):
            _button(tab, button)
            views.append(tab.content())
        return views

    assert snapshots(page, routing) == snapshots(page.context.new_page(), staffing)
