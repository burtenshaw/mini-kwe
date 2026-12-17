"""Reconcile visible form submissions with later table rows across multiple pages."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from minikwe.browser import Screen


@dataclass
class WriteChecks:
    submitted: dict[str, dict[str, str]] = field(default_factory=dict)
    observed: dict[str, dict[str, str]] = field(default_factory=dict)
    warned: bool = False

    def update(self, before: Screen, after: Screen) -> str:
        receipt = re.search(r"^(Saved|Submitted|Deleted) ([A-Z][A-Z0-9]*-\d+)\.", after.body, re.M)
        if receipt and receipt[0] not in before.body:
            ref = receipt[2]
            self.observed.clear()
            self.warned = False
            if receipt[1] == "Deleted":
                self.submitted.pop(ref, None)
            else:
                values = {
                    item["label"]: item["value"]
                    for item in before.items
                    if item["label"] and (item["editable"] or item["options"]) and item["type"] != "search"
                }
                if values:
                    self.submitted[ref] = values
        if not self.submitted:
            return ""
        if not receipt:
            for ref, values in self.submitted.items():
                rows = [dict(i["fields"]) for i in after.items if i.get("fields") and i["text"] == ref]
                if len(rows) == 1 and values.keys() <= rows[0].keys():
                    self.observed[ref] = rows[0]
        if gaps := self.gaps():
            return " Readback after last save (untrusted). " + gaps
        return " All submitted fields seen in later lists. Check against the original request."

    def gaps(self) -> str:
        unchecked = sorted(self.submitted.keys() - self.observed.keys())
        differences = {
            ref: {k: [v, row[k]] for k, v in self.submitted[ref].items() if v != row[k]}
            for ref, row in self.observed.items()
        }
        issues = {ref: values for ref, values in differences.items() if values}
        note = "Reopen lists for " + ", ".join(unchecked) + ". " if unchecked else ""
        if issues:
            note += "Differences [submitted, observed]: " + json.dumps(issues, ensure_ascii=False)
        return note[:800]
