"""Frozen task populations and independent terminal checks for two offline browser suites."""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from desk_site import FAMILIES, HELD_OUT, Desk
from intent_desk import INTENTS, SINGLE_FORM, IntentDesk
from interrupted_desk import BRANCHES, RECOVERY_DEV, InterruptedDesk
from linked_desk import LINKED, PAIRS, RELATED, LinkedDesk
from sync_desk import SYNC, SyncDesk
from todo_assets import APPS
from todo_site import BULK, CONDITIONS, SELECTION, TASKS, Checklist, ConditionalList

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Browser, Page, Playwright, Route

DEVELOPMENT = (
    "choose-list",
    "click-checkboxes",
    "multi-layouts",
    "copy-paste-2",
    "enter-date",
    "read-table-2",
    "email-inbox-reply",
    "search-engine",
    "phone-book",
    "use-autocomplete-nodelay",
)
TRANSFER = (
    "click-checkboxes-large",
    "click-tab-2-hard",
    "click-collapsible-2-nodelay",
    "form-sequence-3",
    "multi-orderings",
    "enter-time",
    "order-food",
    "email-inbox-forward",
    "email-inbox",
    "book-flight-nodelay",
)
EXTRA = (
    "choose-date-nodelay",
    "click-dialog-2",
    "click-checkboxes-soft",
    "email-inbox-star-reply",
    "navigate-tree",
    "find-word",
    "read-table",
    "form-sequence-2",
    "email-inbox-forward-nl",
    "click-menu",
)
EXTENSION = (
    "buy-ticket",
    "daily-calendar",
    "click-scroll-list",
    "form-sequence",
    "email-inbox-important",
    "email-inbox-nl-turk",
    "social-media-all",
    "use-autocomplete",
    "sign-agreement",
    "click-menu-2",
)
WIDGETS = (
    "daily-calendar",
    "click-scroll-list",
    "form-sequence",
    "sign-agreement",
    "social-media-all",
    "use-autocomplete",
    "buy-ticket",
    "form-sequence-2",
    "navigate-tree",
    "order-food",
)
NEW_WIDGETS = (
    "use-slider",
    "use-slider-2",
    "scroll-text",
    "scroll-text-2",
    "social-media-some",
    "choose-date",
    "book-flight",
    "email-inbox-forward-nl-turk",
    "use-spinner",
    "highlight-text",
)
POINTER = ("highlight-text", "drag-items", "text-editor", "use-autocomplete", "book-flight")
NEW_POINTER = ("highlight-text-2", "drag-items-grid", "drag-sort-numbers", "copy-paste", "enter-text-dynamic")
LAYOUT = ("drag-items-grid", "text-editor", "click-color", "grid-coordinate", "click-shape")
NEW_LAYOUT = ("ascending-numbers", "count-shape", "hover-shape", "click-shades", "click-pie-nodelay")
CROSS = (
    "daily-calendar",
    "use-slider-2",
    "drag-items",
    "text-editor",
    "highlight-text",
    "use-autocomplete",
    "book-flight",
    "navigate-tree",
    "search-engine",
    "email-inbox",
    "form-sequence-2",
    "social-media-all",
)
NEW_CROSS = (
    "ascending-numbers",
    "email-inbox-delete",
    "number-checkboxes",
    "click-checkboxes-transfer",
    "choose-date-medium",
    "click-button-sequence",
    "simple-arithmetic",
    "text-transform",
)
MIXED_VISUAL = (
    "ascending-numbers",
    "count-shape",
    "number-checkboxes",
    "drag-items-grid",
    "click-shape",
    "grid-coordinate",
    "text-editor",
    "form-sequence-2",
    "daily-calendar",
    "use-autocomplete",
    "navigate-tree",
    "email-inbox",
)
UNSEEN_VISUAL = (
    "count-sides",
    "identify-shape",
    "find-greatest",
    "social-media",
    "email-inbox-noscroll",
    "simple-algebra",
    "visual-addition",
    "click-pie",
)
TARGETING = (
    "social-media",
    "social-media-some",
    "social-media-all",
    "count-sides",
    "count-shape",
    "click-shape",
    "drag-items-grid",
    "grid-coordinate",
    "ascending-numbers",
    "text-editor",
    "form-sequence-2",
    "email-inbox-star-reply",
    "use-autocomplete",
    "highlight-text-2",
    "click-menu-2",
)
NEW_TARGETING = ("click-widget", "click-tab-2-medium", "click-collapsible-2", "choose-date-easy", "click-option")
DUPLICATE_SEEDS = {("form-sequence-3", s) for s in (36782, 36785, 112780, 132780)}
SITE = Path("/tmp/site")


@dataclass(frozen=True)
class Case:
    suite: str
    family: str
    seed: int
    transfer: bool

    @property
    def key(self) -> str:
        return f"{self.suite}-{self.family}-{self.seed}"

    def make(self) -> Desk | MiniWoB | Checklist:
        if self.suite in APPS:
            if self.family in CONDITIONS:
                return ConditionalList(self.family, self.seed, self.suite)
            return Checklist(self.family, self.seed, self.suite)
        if self.suite in INTENTS:
            return IntentDesk(self.family, self.seed, self.suite)
        if self.suite in SYNC:
            return SyncDesk(self.family, self.seed, self.suite)
        if self.suite in LINKED:
            return LinkedDesk(self.family, self.seed, self.suite)
        if self.suite in BRANCHES:
            return InterruptedDesk(self.family, self.seed, self.suite)
        return {"desk": Desk, "wob": MiniWoB}[self.suite](self.family, self.seed)


def cases(split: str) -> list[Case]:
    if split in ("filtered_dev", "filtered_test"):
        dev = split == "filtered_dev"
        selected = []
        workflows = ("cancel", "intersection") if dev else ("cancel", "intersection", "refresh", "retag")
        for i, family in enumerate(workflows):
            start = (802000 if dev else 822000) + 60 * i
            seeds = [s for s in range(start, start + 60) if Case("vanillajs", family, s, False).make().filter != "all"]
            for seed in seeds[: 2 if dev else 6]:
                selected.extend(Case(app, family, seed, i >= 2) for app in APPS)
        return selected
    if split in ("linked_dev", "linked_test"):
        dev = split == "linked_dev"
        return [
            Case(suite, family, (752000 if dev else 772000) + 60 * i + j, family in RELATED)
            for i, family in enumerate(PAIRS if dev else PAIRS + RELATED)
            for j in range(3 if dev else 5)
            for suite in LINKED
        ]
    if split in ("target_dev", "target_test"):
        dev = split == "target_dev"
        return [
            Case("wob", family, (712000 if dev else 732000) + 60 * i + j, family in NEW_TARGETING)
            for i, family in enumerate(TARGETING if dev else TARGETING + NEW_TARGETING)
            for j in range(2 if dev else 4)
        ]
    if split in ("scope_dev", "scope_test"):
        dev = split == "scope_dev"
        return [
            Case(app, family, (672000 if dev else 692000) + 60 * i + j, family in CONDITIONS)
            for i, family in enumerate(SELECTION if dev else SELECTION + CONDITIONS)
            for j in range(3 if dev else 6)
            for app in APPS
        ]
    if split in ("fresh_dev", "fresh_test"):
        dev = split == "fresh_dev"
        base = 572000 if dev else 592000
        return [
            Case(suite, family, base + offset + 60 * i + j, family in UNSEEN_VISUAL)
            for offset, suites, families, repeats in (
                (0, ("wob",), MIXED_VISUAL if dev else MIXED_VISUAL + UNSEEN_VISUAL, 1 if dev else 3),
                (3000, ("desk",), FAMILIES, 1 if dev else 2),
                (6000, BRANCHES, FAMILIES[:2] if dev else FAMILIES, 1),
                (9000, SYNC, FAMILIES[2:4] if dev else FAMILIES, 1),
                (12000, INTENTS, SINGLE_FORM[:2] if dev else SINGLE_FORM, 1),
                (15000, APPS, TASKS + BULK, 1),
            )
            for i, family in enumerate(families)
            for j in range(repeats)
            for suite in suites
        ]
    if split in ("records_dev", "records_test"):
        dev = split == "records_dev"
        return [
            Case(app, family, (512000 if dev else 532000) + 60 * i + j, family not in BULK[:3])
            for i, family in enumerate(BULK[:3] if dev else BULK)
            for j in range(3 if dev else 5)
            for app in APPS
        ]
    if split in ("layout_dev", "layout_test"):
        dev = split == "layout_dev"
        return [
            Case("wob", family, (452000 if dev else 472000) + 60 * i + j, family in NEW_LAYOUT)
            for i, family in enumerate(LAYOUT if dev else LAYOUT + NEW_LAYOUT)
            for j in range(3 if dev else 6)
        ]
    if split in ("cross_dev", "cross_test"):
        dev = split == "cross_dev"
        base = 392000 if dev else 412000
        return [
            Case(suite, family, base + offset + 60 * i + j, family in NEW_CROSS)
            for offset, suites, families, repeats in (
                (0, ("wob",), CROSS if dev else CROSS + NEW_CROSS, 1 if dev else 2),
                (3000, ("desk",), FAMILIES, 1 if dev else 2),
                (6000, BRANCHES, FAMILIES[:2] if dev else FAMILIES, 1),
                (9000, SYNC, FAMILIES[2:4] if dev else FAMILIES, 1),
                (12000, INTENTS, SINGLE_FORM[:2] if dev else SINGLE_FORM, 1),
                (15000, APPS, TASKS, 1),
            )
            for i, family in enumerate(families)
            for j in range(repeats)
            for suite in suites
        ]
    if split in ("pointer_dev", "pointer_test"):
        dev = split == "pointer_dev"
        return [
            Case("wob", family, (352000 if dev else 372000) + 60 * i + j, family in NEW_POINTER)
            for i, family in enumerate(POINTER if dev else POINTER + NEW_POINTER)
            for j in range(3 if dev else 6)
        ]
    if split in ("todo_dev", "todo_test"):
        dev = split == "todo_dev"
        return [
            Case(app, family, (312000 if dev else 332000) + 60 * i + j, family not in TASKS[:4])
            for i, family in enumerate(TASKS[:4] if dev else TASKS)
            for j in range(3 if dev else 5)
            for app in (APPS[:1] if dev else APPS)
        ]
    if split in ("intent_dev", "intent_test"):
        dev = split == "intent_dev"
        return [
            Case(branch, family, (272000 if dev else 292000) + 60 * i + j, family not in SINGLE_FORM[:2])
            for i, family in enumerate(SINGLE_FORM[:2] if dev else SINGLE_FORM)
            for j in range(3 if dev else 6)
            for branch in INTENTS
        ]
    if split in ("widgets_dev", "widgets_test"):
        dev = split == "widgets_dev"
        return [
            Case("wob", family, (232000 if dev else 252000) + 60 * i + j, family in NEW_WIDGETS)
            for i, family in enumerate(WIDGETS if dev else WIDGETS + NEW_WIDGETS)
            for j in range(2 if dev else 6)
        ]
    if split in ("controls_dev", "controls_test"):
        dev = split == "controls_dev"
        families = DEVELOPMENT + TRANSFER + EXTRA + (() if dev else EXTENSION)
        return [
            Case("wob", family, seed, family in EXTENSION)
            for i, family in enumerate(families)
            for start in [(192000 if dev else 212000) + 60 * i]
            for seed in [s for s in range(start, start + 60) if (family, s) not in DUPLICATE_SEEDS][: 1 if dev else 4]
        ]
    if split in ("sync_dev", "sync_test"):
        dev = split == "sync_dev"
        return [
            Case(branch, family, (162000 if dev else 172000) + 60 * i + j, family not in RECOVERY_DEV)
            for i, family in enumerate(RECOVERY_DEV if dev else FAMILIES)
            for j in range(3 if dev else 6)
            for branch in SYNC
        ]
    if split in ("mixed_dev", "mixed_test"):
        dev = split == "mixed_dev"
        base = 112000 if dev else 132000
        return [
            Case(suite, family, seed, family in EXTRA)
            for offset, suites, families, n in (
                (0, ("wob",), DEVELOPMENT + TRANSFER + (() if dev else EXTRA), 1 if dev else 4),
                (3000, ("desk",), FAMILIES, 2 if dev else 6),
                (6000, BRANCHES, FAMILIES, 1 if dev else 3),
            )
            for i, family in enumerate(families)
            for start in [base + offset + i * 60]
            for seed in [s for s in range(start, start + 60) if (family, s) not in DUPLICATE_SEEDS][:n]
            for suite in suites
        ]
    if split in ("recovery_dev", "recovery_test"):
        dev = split == "recovery_dev"
        return [
            Case(branch, family, (82000 if dev else 91000) + 60 * i + j, family not in RECOVERY_DEV)
            for i, family in enumerate(RECOVERY_DEV if dev else FAMILIES)
            for j in range(3 if dev else 6)
            for branch in BRANCHES
        ]
    if split not in ("dev", "test"):
        raise ValueError("Choose dev or test")
    dev = split == "dev"
    result = []
    for suite, families, held, n in (
        ("wob", DEVELOPMENT + TRANSFER, TRANSFER, 2 if dev else 5),
        ("desk", FAMILIES, HELD_OUT, 3 if dev else 12),
    ):
        for i, family in enumerate(families):
            if dev and family in held:
                continue
            start = (7200 if dev else 36000) + 60 * i
            # Two seeds reproduced earlier starting screens in the blind Chromium preflight.
            seeds = [s for s in range(start, start + n + 2) if (family, s) not in DUPLICATE_SEEDS]
            result.extend(Case(suite, family, seed, family in held) for seed in seeds[:n])
    return result


def frozen_cases(split: str, inventory: dict) -> list[Case]:
    """Keep the original family blocks, allowing blind replacement of duplicate MiniWoB++ seeds."""
    fixtures = {k: v for k, v in inventory["entries"].items() if v["split"] == split}
    ordered = []
    for (key, entry), planned in zip(fixtures.items(), cases(split), strict=True):
        trial = Case(**{name: entry[name] for name in Case.__annotations__})
        assert trial.key == key
        if trial != planned:
            assert (
                split.startswith(("controls_", "widgets_", "pointer_", "cross_", "layout_", "fresh_", "target_"))
                and trial.suite == planned.suite == "wob"
            )
            assert trial.family == planned.family and trial.transfer == planned.transfer
            start = next(c.seed for c in cases(split) if c.family == trial.family)
            assert planned.seed <= trial.seed < start + 60
        ordered.append(trial)
    return ordered


def launch(pw: Playwright) -> Browser:
    return pw.chromium.launch(
        env={k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ},
        args=["--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND"],
    )


@contextmanager
def sandbox(browser: Browser) -> Iterator[Page]:
    with browser.new_context(
        offline=True,
        service_workers="block",
        accept_downloads=False,
        locale="en-US",
        timezone_id="UTC",
        viewport={"width": 1280, "height": 920},
    ) as context:
        context.route("**/*", lambda route: route.abort())
        context.route_web_socket("**/*", lambda socket: socket.close())
        tab = context.new_page()
        tab.set_default_timeout(3000)
        yield tab


class MiniWoB:
    def __init__(self, family: str, seed: int):
        known = DEVELOPMENT + TRANSFER + EXTRA + EXTENSION + NEW_WIDGETS + POINTER + NEW_POINTER + NEW_CROSS
        if family not in known + LAYOUT + NEW_LAYOUT + UNSEEN_VISUAL + NEW_TARGETING:
            raise ValueError("Unknown browser task")
        self.family, self.seed = family, seed
        self.events: list[str] = []

    def asset(self, route: Route) -> None:
        path = urlsplit(route.request.url).path
        local = (SITE / path.lstrip("/")).resolve()
        if (
            (path == f"/miniwob/{self.family}.html" or path.startswith(("/core/", "/common/")))
            and local.is_relative_to(SITE)
            and local.is_file()
        ):
            route.fulfill(path=local)
        else:
            route.abort()

    def start(self, page: Page) -> None:
        self.page = page
        page.route("https://wob.test/**", self.asset)
        page.goto(f"https://wob.test/miniwob/{self.family}.html")
        page.evaluate(
            """seed => {
            Math.seedrandom(seed);
            core.setDataMode("test");
            core.EPISODE_MAX_TIME = 1200000;
            core.startEpisodeReal();
            core.hideDisplay();
        }""",
            self.seed,
        )
        page.wait_for_function("() => WOB_TASK_READY && document.querySelector('#query').innerText.trim().length")
        self.goal = page.locator("#query").inner_text().strip()

    def state_digest(self) -> str | None:
        # A text-only fingerprint misses different color palettes and diagrams.
        if self.family in LAYOUT[2:] + NEW_LAYOUT[1:] + UNSEEN_VISUAL:
            return hashlib.sha256(self.page.screenshot(animations="disabled")).hexdigest()
        labels = self.page.locator("svg text:visible,button:visible").evaluate_all(
            """nodes => nodes.filter(n=> n.ownerSVGElement || getComputedStyle(n).position === 'absolute')
                .map(n => [n.textContent, n.getBoundingClientRect().toJSON()])"""
        )
        return hashlib.sha256(json.dumps(labels, sort_keys=True).encode()).hexdigest() if labels else None

    def terminal(self) -> bool:
        return self.page.evaluate("() => WOB_DONE_GLOBAL")

    def verify(self) -> dict:
        reward = self.page.evaluate("() => WOB_RAW_REWARD_GLOBAL")
        return {"passed": self.terminal() and reward == 1, "raw_reward": reward, "terminal": self.terminal()}
