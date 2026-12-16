"""Portable tree scoring for the current page. Features use DOM order and past actions only."""

import json
import re
from collections import Counter
from collections.abc import Iterator
from functools import cache
from pathlib import Path

from minikwe.navigation import Page, words

TAGS = ("a", "label", "input", "select", "option", "button", "svg", "img", "textarea", "span", "div", "li", "form")
ROLES = ("button", "link", "menuitem", "combobox", "option", "tab", "checkbox", "textbox", "radio")
TYPES = ("text", "search", "radio", "checkbox", "submit", "email", "password", "date")
ACTIONS = (
    "search",
    "menu",
    "close",
    "location",
    "find",
    "submit",
    "date",
    "next",
    "filter",
    "show",
    "sign",
    "select",
    "add",
    "from",
    "destination",
    "where",
)


def features(page: Page, task: str, history: list[str]) -> Iterator[tuple[str, list[float]]]:
    goal = words(task)
    ordered = task.casefold()
    last = history[-1].casefold() if history else ""
    prev = words(last)
    prev_value = words(last.partition("->")[2].removeprefix(" type:"))
    preview = {k: i for i, k in enumerate(page.rank(task, preview=True))}
    size = len(page.nodes)
    seen = Counter()
    keys = list(page.nodes)
    frequency = Counter(page.labels.values())
    near = [i for i, k in enumerate(keys) if len(page.tokens[k] & prev) >= 2]
    for i, (key, node) in enumerate(page.nodes.items()):
        label = page.labels[key]
        plain = " ".join(" ".join(node.itertext()).split())[:130].casefold()
        tokens = page.tokens[key]
        context = set().union(*(page.tokens[k] for k in keys[max(0, i - 2) : i + 3] if k != key))
        common = tokens & goal
        role, kind = node.get("role"), node.get("type")
        props = words(
            " ".join(str(node.get(k, "")) for k in ("class", "name", "role", "placeholder", "aria_label", "aria-label"))
        )
        local = props | tokens
        yield (
            key,
            [
                len(history),
                "-> type" in last,
                "-> click" in last,
                "-> select" in last,
                len(goal),
                size,
                i,
                size - i,
                i / max(1, size),
                preview[key],
                len(label),
                len(plain),
                len(tokens),
                len(node),
                len(node.attrib),
                frequency[label],
                seen[label],
                len(common),
                len(common) / max(len(tokens), 1),
                len(common) / max(len(goal), 1),
                min((page.counts[w] for w in common), default=size + 1),
                min((ordered.find(w) for w in common), default=len(task) + 1),
                bool(plain) and plain in ordered,
                bool(plain) and plain in last,
                len(tokens & prev),
                len(tokens & prev_value),
                len(context & goal),
                len(context & prev),
                len(props & goal),
                min((abs(i - j) for j in near), default=size + 1),
                any(w.isdigit() for w in tokens),
                bool(re.search(r"\d", plain)),
                *(node.tag == t for t in TAGS),
                *(role == r for r in ROLES),
                *(kind == t for t in TYPES),
                *(a in local for a in ACTIONS),
                *(
                    a in node.attrib
                    for a in (
                        "value",
                        "placeholder",
                        "checked",
                        "selected",
                        "disabled",
                        "aria_label",
                        "alt",
                        "title",
                        "name",
                    )
                ),
            ],
        )
        seen[label] += 1


@cache
def forest() -> list:
    return json.loads(Path(__file__).with_name("ranker.json").read_bytes())["trees"]


def score(row: list, trees: list) -> float:
    total = 0.0
    for nodes in trees:
        node = nodes[0]
        while len(node) != 1:
            feature, threshold, left, right = node
            node = nodes[left if row[feature] <= threshold else right]
        total += node[0]
    return total


def rank(page: Page, task: str, history: list[str]) -> list[str]:
    scores = {key: score(row, forest()) for key, row in features(page, task, history)}
    return sorted(scores, key=scores.get, reverse=True)
