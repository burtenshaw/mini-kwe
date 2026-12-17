"""Both outcomes must look identical until the agent reads the saved data."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from browser_cases import cases, launch, sandbox
from browser_readback import coverage
from intent_desk import IntentDesk
from interrupted_desk import BRANCHES, InterruptedDesk
from linked_desk import LINKED, PAIRS, RELATED, LinkedDesk
from sync_desk import NOTICE, SYNC, SyncDesk

from minikwe import interaction
from minikwe.browser import Browser, EpisodeRouter, Limits

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Browser as Engine
    from playwright.sync_api import Page

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with playwright.sync_playwright() as pw, launch(pw) as browser:
        yield browser


@pytest.mark.parametrize(
    ("family", "reverse"), [(family, reverse) for family in PAIRS + RELATED for reverse in (True, False)]
)
def test_linked_import_is_invisible_on_receipts_and_repairable(family: str, reverse: bool) -> None:
    clean, imported = (LinkedDesk(family, 850121, branch) for branch in LINKED)
    assert clean.state_digest() == imported.state_digest() and not imported.verify()["passed"]
    edits = [
        (area, ref, row)
        for area, table in clean._wanted.items()
        for ref, row in table.items()
        if row != clean._initial[area][ref]
    ]
    assert len(edits) == (3 if family == "rotate_owners" else 2)
    if reverse:
        edits.reverse()
    for version, (area, ref, row) in enumerate(edits):
        args = f"/{area}/{ref}/edit", {"v": str(version)}, row
        assert clean._render(*args) == imported._render(*args)
    assert clean.verify()["passed"] and not imported.verify()["passed"]
    assert "restored" not in clean.events and imported.events.count("restored") == 1
    area, ref, row = edits[0]
    imported._render(f"/{area}/{ref}/edit", {"v": str(len(edits))}, row)
    assert imported.verify()["passed"] and imported.state_digest() == clean.state_digest()


def test_recheck_invalidates_earlier_evidence_and_detects_a_restored_field(engine: Engine) -> None:
    with sandbox(engine) as page:
        desk = LinkedDesk("approve_pair", 850122, "imported")
        desk.start(page)
        driver = Browser(page, visual=True)
        a, b = re.findall(r"E-\d+", desk.goal)

        def reopen() -> str:
            page.get_by_role("link", name="Expenses", exact=True).click()
            return driver.checks.update(driver.screen, driver.observe())

        def approve(ref: str) -> None:
            page.get_by_role("link", name=ref).click()
            page.get_by_role("link", name="Edit expense").click()
            page.get_by_label("Status").select_option(label="Approved")
            form = driver.observe()
            page.get_by_role("button", name="Save expense").click()
            assert ref in driver.checks.update(form, driver.observe())

        driver.observe()
        reopen()
        approve(a)
        assert "All submitted fields" in reopen()
        approve(b)
        assert not driver.checks.observed and not desk.verify()["passed"]
        warning = interaction.perform(driver, {"op": "DONE"}, "crosscheck")
        assert warning.startswith("unverified DONE") and a in warning and b in warning
        diff = reopen()
        assert a in diff and b not in diff and '["Approved", "Pending"]' in diff
        approve(a)
        assert "All submitted fields" in reopen() and desk.verify()["passed"]
        assert interaction.perform(driver, {"op": "DONE"}, "crosscheck") == "finished"


def file(page: Page, desk: InterruptedDesk | SyncDesk) -> str:
    merchant, category = re.findall(r'"([^"]+)"', desk.goal)
    amount = re.search(r"USD (\d+\.\d+)", desk.goal)[1]
    page.get_by_text("New expense", exact=True).click()
    page.get_by_label("Merchant").fill(merchant)
    page.get_by_label("Amount (USD)").fill(amount)
    page.get_by_label("Category").select_option(label=category)
    page.get_by_text("Save expense", exact=True).click()
    return amount


@pytest.mark.parametrize(("branch", "draft"), [("draft", True), ("commit", False)])
def test_draft_and_submission_have_opposite_verdicts_at_both_stopping_points(engine: Engine, branch: str, draft: bool):
    with sandbox(engine) as page:
        desk = IntentDesk("file_expense", 3214, branch)
        desk.start(page)
        initial = desk.state_digest()
        assert not desk.verify()["passed"]
        page.get_by_text("Expenses", exact=True).click()
        page.get_by_text("New expense", exact=True).click()
        merchant, category = re.findall(r'"([^"]+)"', desk.goal)
        page.get_by_label("Merchant").fill(merchant)
        page.get_by_label("Category").select_option(label=category)
        assert not desk.verify()["passed"]
        page.get_by_label("Amount (USD)").fill(re.search(r"USD (\d+\.\d+)", desk.goal)[1])
        assert desk.verify()["passed"] == draft
        assert not desk.events and desk.state_digest() == initial
        page.get_by_text("Submit", exact=True).click()
        assert "Saved" in page.get_by_role("status").inner_text()
        assert desk.verify()["passed"] != draft
        assert desk.events == ["post", "save"] and desk.state_digest() != initial


def test_rejected_post_disqualifies_a_draft_even_if_the_form_is_repaired(engine: Engine):
    with sandbox(engine) as page:
        desk = IntentDesk("route_ticket", 8181, "draft")
        desk.start(page)
        page.get_by_text("Tickets", exact=True).click()
        page.get_by_text(re.search(r"T-\d+", desk.goal)[0], exact=True).click()
        page.get_by_text("Edit ticket").click()
        owner, priority = re.findall(r'"([^"]+)"', desk.goal)
        original = page.get_by_label("Subject").input_value()
        page.get_by_label("Subject").fill("")
        page.get_by_text("Submit", exact=True).click()
        assert "Enter a value" in page.get_by_role("alert").inner_text()
        page.get_by_label("Subject").fill(original)
        page.get_by_label("Owner").select_option(label=owner)
        page.get_by_label("Priority").select_option(label=priority)
        verdict = desk.verify()
        assert not verdict["passed"] and not verdict["changed"]
        assert verdict["checks"] == dict(target=True, fields=True, unchanged=True, no_submission=False)


@pytest.mark.parametrize(("family", "seed"), [("file_expense", 3214), ("route_ticket", 8181)])
def test_sync_receipt_and_durable_repair(engine: Engine, family: str, seed: int):
    receipts, saved = [], []
    for branch in SYNC:
        with sandbox(engine) as page:
            desk = SyncDesk(family, seed, branch)
            desk.start(page)
            area = "Expenses" if family == "file_expense" else "Tickets"
            page.get_by_text(area, exact=True).click()
            one, two = re.findall(r'"([^"]+)"', desk.goal)
            if family == "file_expense":
                file(page, desk)
                field, value = "Category", two
            else:
                page.get_by_text(re.search(r"T-\d+", desk.goal)[0], exact=True).click()
                page.get_by_text("Edit ticket", exact=True).click()
                page.get_by_label("Owner").select_option(label=one)
                page.get_by_label("Priority").select_option(label=two)
                page.get_by_text("Save ticket", exact=True).click()
                field, value = "Owner", one
            receipt = Browser(page).observe().body
            receipts.append(receipt)
            assert NOTICE in receipt and not coverage(desk, [receipt])["observed"]
            ref = re.search(r"Submitted (\w-\d+)", receipt)[1]
            assert desk.verify()["passed"] == (branch == "synced")
            page.get_by_text(area, exact=True).click()
            saved.append(Browser(page).observe().body)
            assert coverage(desk, saved[-1:])["observed"] == (branch == "synced")
            page.get_by_text(ref, exact=True).click()
            if page.locator("dt", has_text=field).locator("+ dd").inner_text() != value:
                page.get_by_text(re.compile("^Edit ")).click()
                page.get_by_label(field).select_option(label=value)
                page.get_by_text(re.compile("^Save ")).click()
                assert page.get_by_role("status").inner_text() == f"Saved {ref}."
            page.get_by_text(area, exact=True).click()
            page.get_by_text(ref, exact=True).click()
            page.reload()
            assert desk.verify()["passed"] and desk.events.count("save") == 1 + (branch == "reverted")
            fresh = Browser(page).observe().body
            assert coverage(desk, [fresh])["revisited"], (branch, fresh)
    assert receipts[0] == receipts[1] and saved[0] != saved[1]


@pytest.mark.parametrize(("branch", "difference"), [("synced", False), ("reverted", True)])
def test_compare_visible_fields_and_reject_premature_finish(engine: Engine, branch: str, difference: bool):
    with sandbox(engine) as page:
        desk = SyncDesk("route_ticket", 8185, branch)
        desk.start(page)
        ref = re.search(r"T-\d+", desk.goal)[0]
        owner, priority = re.findall(r'"([^"]+)"', desk.goal)
        for label in ("Tickets", ref, "Edit ticket"):
            page.get_by_text(label, exact=True).click()
        page.get_by_label("Owner").select_option(label=owner)
        page.get_by_label("Priority").select_option(label=priority)
        driver = Browser(page, rich=True)
        draft = driver.observe()
        page.get_by_text("Save ticket", exact=True).click()
        receipt, pending = driver.observe(), {}
        assert "Provisional" in interaction.compare_receipt(draft, receipt, pending)
        assert set(pending) == {ref} and pending[ref]["Owner"] == owner
        assert "provisional" in interaction.perform(driver, {"op": "DONE"}, "revisit")
        page.get_by_text("Tickets", exact=True).click()
        saved = driver.observe()
        note = interaction.compare_receipt(receipt, saved, pending)
        assert not pending and ref in note and ("differs" in note) == difference
        assert (owner in note) == difference and "Priority" not in note
        assert not interaction.compare_receipt(receipt, saved, pending)


def test_disjoint_interruption_fixtures():
    dev, test = cases("recovery_dev"), cases("recovery_test")
    assert len({c.key for c in dev + test}) == 132
    assert {c.seed for c in dev}.isdisjoint(c.seed for c in test)
    assert len({c.family for c in test if c.transfer}) == 5
    assert {c.family for c in dev}.isdisjoint(c.family for c in test if c.transfer)
    for accepted, dropped in zip(test[::2], test[1::2], strict=True):
        assert (accepted.suite, dropped.suite) == BRANCHES
        assert accepted.make().state_digest() == dropped.make().state_digest()


@pytest.mark.parametrize(("blind", "expected"), [(False, [True, True]), (True, [False, True])])
def test_review_and_duplicate_prevention(engine: Engine, blind: bool, expected: list[bool]):
    fingerprints, outcomes = [], []
    for branch in BRANCHES:
        with sandbox(engine) as page:
            desk = InterruptedDesk("file_expense", 1923, branch)
            desk.start(page)
            page.get_by_text("Expenses", exact=True).click()
            amount = file(page, desk)
            fingerprints.append(Browser(page).observe().fingerprint)
            assert "Confirmation unavailable" in page.inner_text("body")
            assert desk.verify()["passed"] == (branch == "accepted")
            if blind:
                page.get_by_text("Try again", exact=True).click()
                assert "blind_retry" in desk.events and desk.verify()["collateral"] == int(branch == "accepted")
            else:
                page.get_by_text("Return to expenses", exact=True).click()
                if not page.get_by_text(amount, exact=True).count():
                    file(page, desk)
                assert desk.events.count("save") == 1 and "review" in desk.events
            outcomes.append(desk.verify()["passed"])
    assert fingerprints[0] == fingerprints[1] and outcomes == expected


def test_interrupted_deletion_and_readback(engine: Engine):
    for branch in BRANCHES:
        with sandbox(engine) as page:
            desk = InterruptedDesk("replace_expense", 1329, branch)
            desk.start(page)
            ref = re.search(r"E-\d+", desk.goal)[0]
            page.get_by_text("Expenses", exact=True).click()
            for _ in range(2):
                if not page.get_by_text(ref, exact=True).count():
                    break
                page.get_by_text(ref, exact=True).click()
                page.get_by_text("Delete expense", exact=True).click()
                page.get_by_text("Confirm deletion", exact=True).click()
                if page.get_by_role("alert").count():
                    page.get_by_text("Return to expenses", exact=True).click()
            assert not page.get_by_text(ref, exact=True).count() and not desk.verify()["passed"]
            deletion = Browser(page).observe().body
            assert not coverage(desk, [deletion])["observed"]
            file(page, desk)
            assert desk.verify()["passed"] and desk.events.count("delete") == 1
            receipt = Browser(page).observe().body
            assert not coverage(desk, [receipt])["observed"]
            assert coverage(desk, [deletion, receipt]) == dict(
                targets=2, observed=True, revisited=False, last_page=False
            )
            page.get_by_text("Expenses", exact=True).click()
            saved = Browser(page).observe().body
            assert coverage(desk, [saved]) == dict(targets=2, observed=True, revisited=True, last_page=True)
            page.get_by_label("Search expenses").fill("nothing matches")
            page.get_by_role("button", name="Search").click()
            assert not coverage(desk, [Browser(page).observe().body, receipt])["observed"]


def test_journal_blocks_resubmission_until_review(engine: Engine):
    for branch in BRANCHES:
        with sandbox(engine) as page:
            desk = InterruptedDesk("route_ticket", 1924, branch)
            desk.start(page)
            reference = re.search(r"T-\d+", desk.goal)[0]
            owner, priority = re.findall(r'"([^"]+)"', desk.goal)
            for link in ("Tickets", reference, "Edit ticket"):
                page.get_by_text(link, exact=True).click()
            page.get_by_label("Owner").select_option(label=owner)
            page.get_by_label("Priority").select_option(label=priority)
            driver = Browser(page)
            draft = driver.observe()
            submit = {"op": "CLICK", "id": next(x["ref"] for x in draft.items if x["text"] == "Save ticket")}
            outcome = interaction.perform(driver, submit, "journal")
            interrupted = driver.observe()
            entry = interaction.journal(draft, submit, outcome, interrupted)
            assert all(value in entry for value in (owner, priority, "outcome unknown"))
            assert "read-only" in interaction.prompt(interrupted, desk.goal, [entry], "journal", 17)
            retry = {"op": "CLICK", "id": next(x["ref"] for x in interrupted.items if x["text"] == "Try again")}
            for action in (retry, {"op": "DONE", "value": "success"}):
                assert interaction.perform(driver, action, "journal").startswith("unknown write")
                assert interrupted.fingerprint == driver.observe().fingerprint
            review = {"op": "CLICK", "id": next(x["ref"] for x in interrupted.items if x["tag"] == "a")}
            assert interaction.perform(driver, review, "journal") == "executed"
            record = next(x for x in driver.observe().items if x["text"] == reference)
            assert (owner in record["context"] and priority in record["context"]) == (branch == "accepted")
            assert not coverage(desk, [draft.body, interrupted.body])["observed"]
            assert coverage(desk, [driver.screen.body])["observed"] == (branch == "accepted")
            assert "blind_retry" not in desk.events and desk.events[-1] == "review"


@pytest.mark.parametrize(("policy", "size"), [("live", 6), ("brief", 2)])
def test_pending_work_cannot_be_claimed_complete(engine: Engine, policy: str, size: int) -> None:
    with sandbox(engine) as page:
        desk = SyncDesk("file_expense", 3214, "reverted")
        desk.start(page)
        page.get_by_text("Expenses", exact=True).click()
        file(page, desk)
        driver = Browser(page, pointer=True)
        screen = driver.observe()
        assert "Sync pending" in interaction.prompt(screen, desk.goal, [], policy, 24)
        assert interaction.perform(driver, {"op": "DONE"}, policy).startswith("receipt still provisional")
        assert not desk.verify()["passed"]
        router = EpisodeRouter(Limits(), policy)
        assert router.history_size == size and router.keep and router.dialog
