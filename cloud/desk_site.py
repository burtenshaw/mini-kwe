"""An in-memory operations desk served to one Chromium page per trial."""

from __future__ import annotations

import hashlib
import json
import re
from calendar import monthrange
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
from random import Random
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, urlsplit

from jinja2 import Environment, StrictUndefined

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route

FAMILIES = (
    "route_ticket",
    "resolve_ticket",
    "file_expense",
    "audit_expense",
    "schedule_project",
    "create_project",
    "handoff_tickets",
    "replace_expense",
    "staff_project",
)
HELD_OUT = FAMILIES[6:]

_TEAM = ("Nora Bell", "Omar Park", "Kim Watts", "Jon Cruz", "Priya Singh", "Lea Meyer")
_PRIORITIES = ("Normal", "Low", "High", "Urgent")
_CATEGORIES = ("Travel", "Meals", "Supplies", "Software")
_STAGES = ("Planned", "In progress", "On hold", "Complete")
_AMOUNT = "Amount (USD)"
_FIELDS = {
    "tickets": {
        "Subject": (),
        "Owner": _TEAM,
        "Priority": _PRIORITIES,
        "Status": ("Open", "Waiting", "Resolved"),
        "Resolution": (),
    },
    "expenses": {"Merchant": (), _AMOUNT: (), "Category": _CATEGORIES, "Status": ("Pending", "Approved", "Declined")},
    "projects": {"Name": (), "Lead": _TEAM, "Due date": (), "Stage": _STAGES},
}
_SUBJECTS = (
    "Invoice export",
    "Invoice address",
    "Blank dashboard",
    "Report access",
    "Report export",
    "Sync delay",
    "Missed reminder",
    "Login loop",
)
_MERCHANTS = ("North Rail", "Field Cafe", "Atlas Paper", "Orbit Cloud", "Cobalt Taxi", "Cedar Books")
_PROJECTS = ("Harbor", "Field notes", "June fair", "Lotus", "City map", "Winter tour", "Nimbus", "Clearwater")

Row = dict[str, str]
Table = dict[str, Row]


def _due(rng: Random) -> str:
    return (date(2027, 1, 1) + timedelta(days=rng.randrange(365))).isoformat()


def _amount(rng: Random) -> str:
    return f"{rng.randrange(550, 69000) / 100:.2f}"


def _fixture(rng: Random) -> dict[str, Table]:
    tables: dict[str, Table] = {area: {} for area in _FIELDS}
    for area, rows in tables.items():
        ids = rng.sample(range(100, 900), 6)
        names = rng.sample({"tickets": _SUBJECTS, "expenses": _MERCHANTS, "projects": _PROJECTS}[area], 6)
        team = rng.sample(_TEAM, len(_TEAM))
        for i, number in enumerate(ids):
            if area == "tickets":
                values = (names[i], team[i], rng.choice(_PRIORITIES[:3]), rng.choice(("Open", "Waiting")), "")
            elif area == "expenses":
                values = (names[i], _amount(rng), rng.choice(_CATEGORIES), "Pending" if i % 2 else "Approved")
            else:
                values = (names[i], team[i], _due(rng), _STAGES[i % 4])
            rows[f"{area[0].upper()}-{number}"] = dict(zip(_FIELDS[area], values, strict=True))
    return tables


def _request(family: str, rng: Random, wanted: dict[str, Table]) -> str:
    """Construct the instruction and a separate, never rendered snapshot of the requested result."""
    tickets, expenses, projects = wanted["tickets"], wanted["expenses"], wanted["projects"]
    ticket, other = rng.sample(list(tickets), 2)
    if family == "route_ticket":
        owner = tickets[other]["Owner"]
        priority = rng.choice([level for level in _PRIORITIES if level != tickets[ticket]["Priority"]])
        tickets[ticket].update(Owner=owner, Priority=priority)
        return f'Assign ticket {ticket} to "{owner}" and set its priority to "{priority}".'
    if family == "resolve_ticket":
        note = rng.choice(("Confirmed with customer", "Verified after update", "Workaround accepted", "Issue cleared"))
        tickets[ticket].update(Status="Resolved", Resolution=note)
        return f'Mark ticket {ticket} as Resolved with the exact resolution "{note}".'
    if family == "handoff_tickets":
        tickets[ticket]["Owner"], tickets[other]["Owner"] = tickets[other]["Owner"], tickets[ticket]["Owner"]
        return f"Swap the owners of tickets {ticket} and {other}."

    expense = rng.choice([key for key, row in expenses.items() if row["Status"] == "Pending"])
    amount = _amount(rng)
    if amount == expenses[expense][_AMOUNT]:
        amount = "700.00"
    if family == "audit_expense":
        category = rng.choice([name for name in _CATEGORIES if name != expenses[expense]["Category"]])
        expenses[expense].update({_AMOUNT: amount, "Category": category, "Status": "Approved"})
        return f'Correct expense {expense} to USD {amount}, change its category to "{category}" and mark it Approved.'
    if family in {"file_expense", "replace_expense"}:
        merchant, category = rng.choice(_MERCHANTS), rng.choice(_CATEGORIES)
        wanted["expenses"]["new"] = {"Merchant": merchant, _AMOUNT: amount, "Category": category, "Status": "Pending"}
        task = f'File one new Pending expense for USD {amount} at "{merchant}" under "{category}".'
        if family == "replace_expense":
            del expenses[expense]
            return f"Delete expense {expense}. {task}"
        return task

    project = rng.choice([key for key, row in projects.items() if row["Stage"] == "Planned"])
    due = _due(rng)
    if due == projects[project]["Due date"]:
        due = "2028-01-03"
    if family == "schedule_project":
        stage = rng.choice(("In progress", "On hold"))
        projects[project].update({"Due date": due, "Stage": stage})
        return f'Set the due date of project {project} to {due} and its stage to "{stage}".'
    if family == "create_project":
        name = rng.choice([name for name in _PROJECTS if all(row["Name"] != name for row in projects.values())])
        lead = rng.choice(_TEAM)
        projects["new"] = {"Name": name, "Lead": lead, "Due date": due, "Stage": "In progress"}
        return f'Create one project named "{name}" led by "{lead}", due {due}, with stage In progress.'
    if family == "staff_project":
        if tickets[ticket]["Owner"] == projects[project]["Lead"]:
            ticket = other
        projects[project].update(Lead=tickets[ticket]["Owner"], Stage="In progress")
        return f"Make the owner of ticket {ticket} the lead of project {project} and move the project to In progress."
    raise ValueError(f"Unknown desk family {family!r}")


def _validate(area: str, draft: Row) -> str:
    for field, options in _FIELDS[area].items():
        if field != "Resolution" and not draft[field]:
            return f"Enter a value for {field}."
        if options and draft[field] not in options:
            return f"Choose a valid {field}."
    if area == "expenses":
        amount = draft[_AMOUNT]
        if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,2})?", amount) or Decimal(amount) <= 0:
            return "Enter a positive USD amount with up to two decimal places, such as 12.50."
        draft[_AMOUNT] = f"{Decimal(amount):.2f}"
    if area == "projects":
        parts = re.fullmatch(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", draft["Due date"])
        if parts:
            year, month, day = map(int, parts.groups())
            if year and 1 <= month <= 12 and 1 <= day <= monthrange(year, month)[1]:
                return ""
        return "Enter a valid due date in YYYY-MM-DD format."
    if draft.get("Status") == "Resolved" and not draft["Resolution"]:
        return "Add a resolution before marking a ticket Resolved."
    return ""


_PAGE = Environment(autoescape=True, undefined=StrictUndefined).from_string(
    """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{{ title }} · Operations desk</title>
<link rel="icon" href="data:,">
<style>
body { max-width: 62rem; margin: auto; padding: 2rem; font: 16px/1.5 system-ui; color: #172937 }
nav, .actions { display: flex; align-items: center; gap: 1.6rem; padding: 1rem 0 }
nav, th, td { border-bottom: 1px solid #d5dfe6 }
a { color: #005b75 }
table { width: 100%; border-collapse: collapse }
th, td { text-align: left; padding: .6rem }
th { background: #eaf3f7 }
dl { display: grid; grid-template-columns: 10rem auto; gap: .5rem } dt { font-weight: bold }
input, select, button { font: inherit; padding: .45rem; border: 1px solid #617986; border-radius: .3rem }
input, select { width: 20rem; box-sizing: border-box }
button { cursor: pointer; color: white; background: #005b75 }
label { display: inline-block; width: 10rem }
[role=alert] { padding: .7rem; background: #fff0cd } [role=status] { padding: .7rem; background: #d3f3e7 }
</style></head>
<body>
<nav><strong>Operations desk</strong>{% for section in sections %}
<a href="/{{ section }}">{{ section|capitalize }}</a>{% endfor %}</nav>
<main><h1>{{ title }}</h1>
{% if message %}<p role="status">{{ message }}</p>{% endif %}
{% if error %}<p role="alert">{{ error }}</p>{% endif %}
{% if mode == 'home' %}
<p>Open a workspace to search, create or update records.</p>
{% elif mode == 'list' %}
<form action="/{{ area }}" class="actions">
<label for="q">Search {{ area }}</label><input id="q" name="q" type="search" value="{{ query }}">
<button>Search</button>{% if query %}<a href="/{{ area }}">Clear search</a>{% endif %}
<a href="/{{ area }}/new">New {{ noun }}</a></form>
<table><thead><tr><th>Reference</th>{% for field in fields %}<th>{{ field }}</th>{% endfor %}</tr></thead>
<tbody>{% for ref, row in rows.items() %}
<tr><td><a href="/{{ area }}/{{ ref }}">{{ ref }}</a></td>{% for field in fields %}<td>{{ row[field] }}</td>{% endfor %}</tr>
{% else %}<tr><td colspan="{{ fields|length + 1 }}">No matching records</td></tr>{% endfor %}</tbody></table>
{% else %}
{% if mode in ('view', 'delete') or conflict %}
{% if conflict %}<h2>Latest saved values</h2>{% endif %}
{% if current %}<dl>{% for field, value in current.items() %}<dt>{{ field }}</dt><dd>{{ value or '—' }}</dd>{% endfor %}</dl>
{% else %}<p>No record created. Your draft is below.</p>{% endif %}
{% endif %}
{% if mode == 'view' %}
<div class="actions"><a href="{{ path }}/edit">Edit {{ noun }}</a><a href="{{ path }}/delete">Delete {{ noun }}</a></div>
{% else %}
<form method="post" action="{{ path }}?v={{ version }}">
{% if mode == 'delete' %}<p>This will permanently remove this {{ noun }}.</p>
{% else %}
{% for field, choices in fields.items() %}
<p><label for="field{{ loop.index }}">{{ field }}</label>
{% if choices %}<select id="field{{ loop.index }}" name="{{ field }}">
{% for choice in choices %}<option{% if choice == draft.get(field) %} selected{% endif %}>{{ choice }}</option>{% endfor %}
</select>
{% else %}<input id="field{{ loop.index }}" name="{{ field }}" value="{{ draft.get(field, '') }}"
{% if field == 'Due date' %} placeholder="YYYY-MM-DD"{% elif field == 'Resolution' %} placeholder="Required when resolved"{% endif %}>
{% endif %}</p>
{% endfor %}
{% endif %}
<div class="actions"><button>{% if mode == 'delete' %}Confirm deletion{% elif conflict %}Retry save{% else %}Save {{ noun }}{% endif %}</button>
<a href="/{{ area }}{% if current %}/{{ key }}{% endif %}">Cancel</a></div>
</form>
{% endif %}
{% endif %}
</main>
{% if message %}<script>history.replaceState(null, "", {{ path|tojson }})</script>{% endif %}
</body></html>"""
)


class Desk:
    request = staticmethod(_request)

    def __init__(self, family: str, seed: int):
        rng = Random(seed)
        self._initial = _fixture(rng)
        self._wanted = deepcopy(self._initial)
        self._rows = deepcopy(self._initial)
        self.goal = (
            self.request(family, rng, self._wanted) + " Leave everything else unchanged and verify the saved result."
        )
        self._version = 0
        self._next = 900
        self._conflict_planned = seed % 3 == 1
        self.events: list[str] = []

    def start(self, page: Page) -> None:
        page.route("https://desk.test/**", self._route)
        page.goto("https://desk.test/")

    def _route(self, route: Route) -> None:
        request = route.request
        url = urlsplit(request.url)
        post = dict(parse_qsl(request.post_data or "", keep_blank_values=True)) if request.method == "POST" else None
        route.fulfill(
            content_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-store"},
            body=self._render(url.path, dict(parse_qsl(url.query)), post),
        )

    def _render(self, path: str, query: Row, post: Row | None) -> str:
        area, key, action, *_ = [*path.strip("/").split("/"), "", ""]
        rows = self._rows.get(area, {})
        current = rows.get(key, {})
        noun = area[:-1]
        mode = "home" if not area else "list"
        if key:
            mode = "new" if key == "new" else action or "view"
        if (
            (area and area not in _FIELDS)
            or (key and key != "new" and not current)
            or action not in ("", "edit", "delete")
        ):
            return _PAGE.render(title="Record unavailable", sections=_FIELDS, mode="home", message="", error="")

        draft = current
        error = message = ""
        conflict = False
        if post is not None and mode in {"edit", "new", "delete"}:
            if mode != "delete":
                draft = {field: post.get(field, "").strip() for field in _FIELDS[area]}
                error = _validate(area, draft)
            if error:
                self.events.append("validation")
            elif mode != "delete" and self._conflict_planned and "conflict" not in self.events:
                self._version += 1
                self.events.append("conflict")
            if not error and query.get("v") != str(self._version):
                conflict = True
                error = "This form is out of date. Nothing was saved. Review the latest values and try again."
            elif not error:
                self._version += 1
                if mode == "delete":
                    del rows[key]
                    self.events.append("delete")
                    message = f"Deleted {key}."
                    path, mode = f"/{area}", "list"
                else:
                    if mode == "new":
                        key = f"{area[0].upper()}-{self._next}"
                        self._next += 1
                    rows[key] = current = draft
                    self.events.append("save")
                    message = f"Saved {key}."
                    path, mode = f"/{area}/{key}", "view"

        search = query.get("q", "").strip()
        if search:
            rows = {k: row for k, row in rows.items() if search.casefold() in " ".join((k, *row.values())).casefold()}
        title = {
            "home": "Workspaces",
            "list": area.capitalize(),
            "view": f"{noun.capitalize()} {key}",
            "new": f"New {noun}",
            "edit": f"Edit {noun} {key}",
            "delete": f"Delete {noun} {key}?",
        }[mode]
        return _PAGE.render(
            title=title,
            sections=_FIELDS,
            area=area,
            fields=_FIELDS.get(area),
            key=key,
            noun=noun,
            path=path,
            mode=mode,
            rows=rows,
            query=search,
            current=current,
            draft=draft,
            version=self._version,
            error=error,
            message=message,
            conflict=conflict,
        )

    def state_digest(self) -> str:
        payload = [self._initial, self._rows, self.goal, self._conflict_planned]
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def verify(self) -> dict:
        changed = collateral = 0
        checks = {"updates": True, "additions": True}
        for area, initial in self._initial.items():
            saved, wanted = self._rows[area], self._wanted[area]
            for key, original in initial.items():
                actual, target = saved.get(key), wanted.get(key)
                changed += actual != original
                if target != original and actual != target:
                    checks["updates"] = False
                if actual != original and actual != target:
                    if not actual or not target or any(actual[f] not in (original[f], target[f]) for f in original):
                        collateral += 1
            additions = [row for key, row in saved.items() if key not in initial]
            changed += len(additions)
            if "new" in wanted:
                if wanted["new"] in additions:
                    additions.remove(wanted["new"])
                else:
                    checks["additions"] = False
            collateral += len(additions)
        checks["preserved"] = collateral == 0
        return {
            "passed": all(checks.values()),
            "changed": changed,
            "collateral": collateral,
            "checks": checks,
            "conflict_planned": self._conflict_planned,
            "conflict_injected": "conflict" in self.events,
        }
