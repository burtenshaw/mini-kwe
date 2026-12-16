"""A search index over the current page. No browser actions or network access."""

import re
from collections import Counter
from math import log

from lxml import html

from minikwe.agent import tool

ATTRS = ("role", "type", "aria-label", "placeholder", "title", "alt", "name", "value", "aria-checked", "aria-selected")
CONTROLS = {"button", "input", "select", "textarea", "combobox", "searchbox", "textbox"}
STOP = set("a an and are as at by for from i in is it of on or that the to with you".split())


def words(text: str) -> set[str]:
    return {s.removesuffix("s") if len(s) > 4 else s for s in re.findall(r"[^\W_]+", text.casefold())} - STOP


def describe(node) -> str:
    attrs = {k.replace("_", "-"): v for k, v in node.attrib.items()}
    fields = [node.tag, *(f"{k}={attrs[k][:85]}" for k in ATTRS if attrs.get(k))]
    text = " ".join(" ".join(node.itertext()).split())
    if not text and len(fields) == 1:
        text = node.get("id") or node.get("class") or node.get("href") or ""
    return " ".join(fields + [text[:130]]).strip()


class Page:
    tools = [
        tool(
            "locate",
            "Rank controls by any search words. Use synonyms or an exact label. Blank lists page order.",
            query="string",
            offset="integer",
        ),
        tool("inspect", "Inspect a candidate ID, its surrounding controls, parent and attributes.", id="string"),
    ]

    def __init__(self, source: str, ids: set[str]):
        self.nodes = {
            n.get("backend_node_id"): n
            for n in html.fromstring(source).xpath("//*[@backend_node_id]")
            if n.get("backend_node_id") in ids
        }
        self.labels = {key: describe(n) for key, n in self.nodes.items()}
        self.tokens = {key: words(label) for key, label in self.labels.items()}
        self.counts = Counter(word for tokens in self.tokens.values() for word in tokens)

    def rank(self, query: str, *, preview: bool = False) -> list[str]:
        terms = words(query)
        scores = {}
        for i, (key, node) in enumerate(self.nodes.items()):
            common = terms & self.tokens[key]
            if not preview and query.strip() and not common and query.casefold() not in self.labels[key].casefold():
                continue
            weight = sum(log(1 + len(self.nodes) / self.counts[w]) for w in sorted(common))
            score = weight / (1 + len(self.tokens[key]) / 12)
            if preview:
                score += 1.5 / (1 + i / 30)
                if node.tag in CONTROLS or node.get("role") in CONTROLS:
                    score += 2
            scores[key] = score
        return sorted(scores, key=scores.get, reverse=True)

    def show(self, ids: list[str]) -> str:
        return "\n".join(f"{key} {self.labels[key]}" for key in ids)

    def execute(self, name: str, args: dict) -> str:
        if name == "locate":
            start = args.get("offset", 0)
            if not isinstance(start, int) or start < 0:
                return "Use a nonnegative integer offset."
            hits = self.rank(str(args.get("query", "")))
            return f"{len(hits)} matches\n" + self.show(hits[start : start + 50])
        key = str(args.get("id"))
        if key not in self.nodes:
            return "Unknown id. Use locate."
        keys = list(self.nodes)
        pos = keys.index(key)
        node = self.nodes[key]
        parent = node.getparent()
        context = describe(parent) if parent is not None else ""
        return f"{str(dict(node.attrib))[:600]}\nParent {context}\n" + self.show(keys[max(0, pos - 5) : pos + 6])

    def prompt(
        self, task: str, website: str, history: list[str], *, wide: bool = False, learned: str = "", live: bool = False
    ) -> str:
        if learned:
            from minikwe.ranking import rank

            ranked = rank(self, task, history)
        else:
            ranked = self.rank(task, preview=True)
        chosen = set(ranked[:75] + list(self.nodes)[:30])
        visible = self.show([key for key in self.nodes if wide or key in chosen])[:42000]
        hint = "Likely controls by label and form type (may include later steps)"
        if learned:
            hint = (
                "Likely next interactions ranked using prior human demonstrations. Favor the earliest applicable choice"
            )
        if learned == "scout":
            shortlist = set(ranked[:35])
            visible = self.show([key for key in self.nodes if key in shortlist])
        instruction = "This action will be executed in a sandbox." if live else "No action will be executed."
        return f"""Predict a person's next physical interaction on {website}. {instruction}
Goal: {task}
Completed actions, oldest first:
{chr(10).join(history) or "(none, start here)"}
Current snapshot, {len(self.nodes)} candidates. Selected controls in page order, each starts with its id:
{visible}

{hint}:
{self.show(ranked[:15])}
Use locate to search the entire snapshot and inspect to check context. Return only JSON
{{"id":"element number","op":"CLICK or TYPE or SELECT","value":"exact input or empty for click"}}."""
