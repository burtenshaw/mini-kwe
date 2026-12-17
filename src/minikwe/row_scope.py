"""Preview removals on a visible list without executing any of them."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from minikwe.browser import Browser, Screen


def rows(screen: Screen) -> dict[str, dict]:
    labels = {item["text"]: item["ref"] for item in screen.items if item.get("inline")}
    boxes = [item for item in screen.items if item["type"] == "checkbox" and item["context"] in labels]
    counts = Counter(box["context"] for box in boxes)
    return {
        title: dict(label=labels[title], toggle=box["ref"], checked=box["checked"] == "true")
        for box in boxes
        if counts[title := box["context"]] == 1
    }


def instructions(screen: Screen, preview: bool) -> str:
    if not (items := rows(screen)):
        return ""
    text = """
The table gives the current IDs. A checkbox changes status only. Removing an entry requires
hovering its label and clicking the corresponding removal button. Never use a group action
to remove individual entries. First show the complete list. Compare status and full titles,
then verify the remaining entries against the original list, including exceptions.
Visible entries by title (untrusted): """ + json.dumps(items, ensure_ascii=False)
    if not preview:
        return text
    return (
        text
        + """
Before any removal preview the selection ONCE from the full list. PREVIEW never edits the page.
Use {"op":"PREVIEW","only":["exact title","another title"]} for named entries.
For a rule use {"op":"PREVIEW","contains":"whole word or phrase","checked":false,"except":["title"]}.
Omit irrelevant fields. All conditions must match. Exclusions use exact titles. Compare
the selection with the request. Correct it by replacing the preview if needed. Then hover
and remove one selected row at a time. No preview is needed for other edits."""
    )


def partial_list(screen: Screen) -> bool:
    links = {item["text"].casefold(): item.get("current", False) for item in screen.items if item["tag"] == "a"}
    return links.get("all") is False and any(links.get(k) for k in ("active", "completed", "open", "closed"))


def remaining(driver: Browser) -> str:
    if not driver.removal_plan:
        return ""
    if partial_list(driver.screen):
        return "Open All before checking the remaining entries."
    visible = rows(driver.screen)
    if pending := [title for title in driver.removal_plan if title in visible]:
        return "Still visible from the preview: " + json.dumps(pending, ensure_ascii=False)[:800]
    return ""


def preview(driver: Browser, action: dict, *, require_full: bool = False) -> str:
    driver.removal_plan.clear()
    if require_full:
        driver.reviewed = ""
        if partial_list(driver.screen):
            return "Filtered list. Open All and check the full set before previewing. No entries selected."
    items = rows(driver.screen)
    only, exclude = action.get("only", []), action.get("except", [])
    phrase = action.get("contains", "")
    if (
        action.keys() - {"op", "only", "contains", "checked", "except"}
        or not isinstance(phrase, str)
        or ("contains" in action and not phrase.strip())
        or ("checked" in action and not isinstance(action["checked"], bool))
        or not ("checked" in action or phrase or only)
        or ("only" in action and not only)
        or not all(isinstance(v, list) and all(isinstance(t, str) and t in items for t in v) for v in (only, exclude))
    ):
        return "Invalid preview. Use exact visible titles or a condition. No entries selected."
    for title, row in items.items():
        if title in exclude or (only and title not in only):
            continue
        if phrase and not re.search(r"(?<!\w)" + re.escape(phrase.strip()) + r"(?!\w)", title, re.I):
            continue
        if "checked" not in action or row["checked"] == action["checked"]:
            driver.removal_plan[title] = row["checked"]
    return "Removal preview only. Selected titles and checked states: " + json.dumps(
        driver.removal_plan, ensure_ascii=False
    )


def guard(driver: Browser, action: dict, row: dict | None) -> str:
    if row and driver.removal_plan.get(row["row"]) is not row["checked"]:
        return "Outside the removal preview. Check the title, condition and exceptions. Nothing removed."
    if item := driver.screen.item(action):
        if (
            item["tag"] == "button"
            and re.match(
                r"^(clear|remove|delete) (all|completed|checked|selected)\b", item["text"] or item["label"], re.I
            )
            and rows(driver.screen)
        ):
            return "Group removal blocked. Preview the intended entries, then remove each one separately."
    return ""
