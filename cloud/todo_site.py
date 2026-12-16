"""Fresh unmodified TodoMVC pages. Only the evaluator can seed or read the application store."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from random import Random
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from todo_assets import APPS, CHECKSUM

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route

TASKS = ("add", "rename", "remove", "finish", "reopen", "triage", "archive", "replace")
BULK = ("prune", "cancel", "rotate", "handoff", "refresh", "sweep")
SELECTION = ("cancel", "refresh", "sweep")
CONDITIONS = ("intersection", "exceptions", "mixed", "exact", "retag")
TOPICS = ("budget", "staffing", "supplier", "launch", "roadmap", "invoice", "renewal", "quality")
TEAMS = ("North", "South", "Central", "East", "West", "Global", "Regional", "Field")
ROOT = "https://checklist.test/"


@lru_cache(maxsize=1)
def assets() -> dict[str, bytes]:
    raw = Path(f"/out/browser/runtime/{CHECKSUM}.zip").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == CHECKSUM
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        return {key: archive.read(key) for key in archive.namelist()}


class Checklist:
    def __init__(self, family: str, seed: int, app: str):
        if family not in TASKS + BULK or app not in APPS:
            raise ValueError("Choose a supported task and application")
        self.app, self.namespace = app, "todos-" + app
        self.events: list[str] = []
        rng = Random(seed)
        teams, topics = rng.sample(TEAMS, 6 if family in BULK else 4), rng.sample(TOPICS, 4)
        number = rng.randrange(100, 1000)
        names = [f"{team} {topic} review {number}" for team in teams[:-1] for topic in topics[:2]]
        rng.shuffle(names)
        ids = rng.sample(range(1000, 9000), len(names))
        self.starting = [
            dict(id=i, title=name, completed=j % 2 == 1) for j, (i, name) in enumerate(zip(ids, names, strict=True))
        ]
        self.wanted = deepcopy(self.starting)
        self.filter = rng.choice(["active", "completed", "all"])
        a, b, c = names[:3]
        new = f"{teams[-1]} {topics[2]} review {number}"
        rename = f"{teams[-1]} {topics[3]} follow-up {number}"
        if family in BULK:
            goal = self.bulk(family, names, new, rename, topics[0])
        elif family == "add":
            goal = f'Add one active item named "{new}".'
            self.wanted.append(dict(id=None, title=new, completed=False))
        elif family == "rename":
            goal = f'Rename "{b}" to "{rename}" in place, keeping it completed.'
            self.wanted[1]["title"] = rename
        elif family == "remove":
            goal = f'Delete only "{a}" from the list.'
            del self.wanted[0]
        elif family == "finish":
            goal = f'Mark "{a}" complete.'
            self.wanted[0]["completed"] = True
        elif family == "reopen":
            goal = f'Reopen "{b}" and mark "{c}" complete.'
            self.wanted[1]["completed"] = False
            self.wanted[2]["completed"] = True
        elif family == "triage":
            goal = f'Rename "{a}" in place to "{rename}", mark it complete, then add an active item named "{new}".'
            self.wanted[0].update(title=rename, completed=True)
            self.wanted.append(dict(id=None, title=new, completed=False))
        elif family == "archive":
            goal = f'Remove all completed items except "{b}". Keep that one completed and leave all active items alone.'
            self.wanted = [r for r in self.wanted if not r["completed"] or r["title"] == b]
        else:
            goal = f'Delete "{b}", add "{new}" as an active item, and mark "{c}" complete.'
            del self.wanted[1]
            self.wanted.append(dict(id=None, title=new, completed=False))
            self.wanted[1]["completed"] = True
        self.goal = (
            goal + " Preserve every other item, its status and the list order. Show All and verify the saved list."
        )

    def bulk(self, family: str, names: list[str], new: str, rename: str, topic: str) -> str:
        if family in ("prune", "cancel"):
            completed = family == "prune"
            state = "completed" if completed else "active"
            keep = 5 if completed else 4
            remove = [i for i, row in enumerate(self.starting) if row["completed"] == completed and i != keep]
            goal = f'Remove all {state} items except "{names[keep]}". Keep that item {state}.'
        elif family == "rotate":
            remove = [0, 3, 7, 8]
            goal = "Remove exactly these four items, regardless of completion status. " + json.dumps(
                [names[i] for i in remove]
            )
        elif family == "handoff":
            remove = [3, 5, 9]
            goal = (
                f'Of the items originally completed, keep "{names[1]}" complete, reopen "{names[7]}" and remove '
                f'all other originally completed items. Then mark "{names[2]}" complete.'
            )
            self.wanted[7]["completed"] = False
            self.wanted[2]["completed"] = True
        elif family == "refresh":
            keep, *remove = [i for i, name in enumerate(names) if f" {topic} " in name]
            goal = (
                f'Remove all {topic} reviews except "{names[keep]}". Rename that exception in place to "{rename}" '
                "without changing its status."
            )
            self.wanted[keep]["title"] = rename
        else:
            remove = [1, 4, 8]
            goal = (
                f'Remove "{names[1]}", "{names[4]}" and "{names[8]}". Mark "{names[2]}" complete '
                f'and add one active item named "{new}".'
            )
            self.wanted[2]["completed"] = True
            self.wanted.append(dict(id=None, title=new, completed=False))
        self.wanted = [r for i, r in enumerate(self.wanted) if i not in remove]
        return goal

    def _serve(self, route: Route) -> None:
        key = self.app + urlsplit(route.request.url).path
        if key in assets():
            mime = {".html": "text/html", ".js": "application/javascript", ".css": "text/css"}
            route.fulfill(body=assets()[key], content_type=mime[Path(key).suffix] + "; charset=utf-8")
        else:
            route.abort()

    def _open(self, page: Page, view: str) -> None:
        fragment = "" if view == "all" and self.app == "vanillajs" else view
        page.route(ROOT + "**", self._serve)
        page.goto(ROOT + "index.html#/" + fragment)
        page.locator(".new-todo").wait_for()

    def start(self, page: Page) -> None:
        self.page = page
        self._open(page, "all")
        data = {"todos": self.starting} if self.app == "vanillajs" else self.starting
        page.evaluate("([key,data]) => localStorage.setItem(key,JSON.stringify(data))", [self.namespace, data])
        page.reload()
        page.get_by_text(self.filter.capitalize(), exact=True).click()
        page.wait_for_function(
            "n => document.querySelectorAll('.todo-list li').length===n",
            arg=len(self.starting) if self.filter == "all" else len(self.starting) // 2,
        )
        assert self.saved() == self.starting

    def saved(self) -> list[dict]:
        data = self.page.evaluate("key => JSON.parse(localStorage.getItem(key))", self.namespace)
        return data["todos"] if self.app == "vanillajs" else data

    def normalized(self) -> list[dict]:
        original = {r["id"] for r in self.starting}
        return [r if r["id"] in original else dict(r, id=None) for r in self.saved()]

    def state_digest(self) -> str:
        return hashlib.sha256(json.dumps(self.normalized(), sort_keys=True).encode()).hexdigest()

    @staticmethod
    def rows(page: Page) -> list:
        return page.locator(".todo-list li").evaluate_all("""rows => rows.map(row =>
            [row.querySelector('label').innerText,row.querySelector('input[type=checkbox]').checked])""")

    def verify(self) -> dict:
        saved = self.saved()
        actual = self.normalized()
        display = [[r["title"], r["completed"]] for r in self.wanted]
        fresh = self.page.context.new_page()
        fresh.set_default_timeout(3000)
        self._open(fresh, "all")
        reloaded = self.rows(fresh)
        fresh.close()
        checks = dict(
            records=actual == self.wanted,
            unique=len({r["id"] for r in saved}) == len(saved),
            reloaded=reloaded == display,
            visible=self.rows(self.page) == display and not self.page.locator(".editing").count(),
            no_draft=self.page.locator(".new-todo").input_value() == "",
        )
        expected = {r["id"]: r for r in self.wanted}
        old = {r["id"]: r for r in self.starting}
        current = {r["id"]: r for r in actual if r["id"] is not None}
        collateral = sum(current.get(k) not in (v, expected.get(k)) for k, v in old.items())
        new = [r for r in actual if r["id"] is None]
        if expected.get(None) in new:
            new.remove(expected[None])
        return dict(
            passed=all(checks.values()),
            checks=checks,
            changed=sum(current.get(k) != v for k, v in old.items()) + len(saved) - len(current),
            collateral=collateral + len(new),
            lost=len((old.keys() & expected.keys()) - current.keys()),
        )


class ConditionalList(Checklist):
    """Vary label boundaries, completion status, order and exceptions independently."""

    def __init__(self, family: str, seed: int, app: str):
        super().__init__("prune", seed, app)
        rng = Random(seed)
        word, similar = rng.choice(
            [("signed", "unsigned"), ("paid", "prepaid"), ("approved", "unapproved"), ("booked", "rebooked")]
        )
        teams = rng.sample(TEAMS, 6)
        number = rng.randrange(1000, 10000)
        names = [f"{team} / {tag} / batch {number}" for tag in (word, similar) for team in teams[:5]]
        for i, row in enumerate(self.starting):
            row.update(title=names[i], completed=i % 2 == 1)
        self.wanted = deepcopy(self.starting)
        if family == "intersection":
            remove = {0, 2, 4}
            goal = f'Delete the active entries with the exact tag "{word}". Keep completed entries and other tags.'
        elif family == "exceptions":
            remove = {3, 5, 9}
            goal = f'Keep "{names[7]}" and "{names[1]}" completed. Delete all the other completed entries.'
        elif family == "mixed":
            remove = {1, 3}
            self.wanted[0]["completed"] = True
            self.wanted[7]["completed"] = False
            goal = (
                f'Delete only the originally completed entries tagged "{word}" (exact tag). '
                f'Then mark "{names[0]}" complete and reopen "{names[7]}".'
            )
        elif family == "exact":
            remove = {0, 4, 6, 8}
            goal = f"Delete these four entries by their full titles: {json.dumps([names[i] for i in (4, 6, 0, 8)])}."
        else:
            assert family == "retag"
            remove = {0, 1, 2, 4}
            replacement = f"{teams[5]} / pending / batch {number}"
            self.wanted[3]["title"] = replacement
            goal = (
                f'Delete entries with the exact tag "{word}" except "{names[3]}". '
                f'Rename that exception in place to "{replacement}", keeping its status.'
            )
        order = rng.sample(range(len(names)), len(names))
        self.starting = [self.starting[i] for i in order]
        self.wanted = [self.wanted[i] for i in order if i not in remove]
        self.goal = (
            goal + " Preserve all other items, their statuses and their order. Show All and verify the saved list."
        )
