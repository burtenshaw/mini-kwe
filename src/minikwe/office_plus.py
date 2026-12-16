"""Resolve table sources and explain rejected SQL calls without changing their execution."""

import json
import re
from difflib import get_close_matches

from minikwe.agent import tool
from minikwe.office import quote
from minikwe.office_tables import Tables, compact


class TablesPlus(Tables):
    tools = [
        *(t for t in Tables.tools if t["function"]["name"] != "schema"),
        tool(
            "schema",
            "Find columns and sample values by table ID, exact input filename or workbook/sheet. Use the returned table ID in SQL. Use catalog to list all sources. Start at offset 0, then next_offset.",
            table="string",
            offset="integer",
        ),
    ]

    def schema(self, name: str, offset: int) -> str:
        if name == "catalog":
            return super().schema(name, offset)
        if name not in self.tables:
            matches = [
                k
                for k, entry in self.tables.items()
                if entry["source"] == name or name in self.files and entry["source"].startswith(name + "/")
            ]
            if len(matches) > 1:
                examples = {k: self.tables[k]["source"] for k in matches[:8]}
                raise ValueError(
                    f"Multiple sheets. Choose a table ID from inventory. Matches include {compact(examples)}"
                )
            if matches:
                name = matches[0]
        meta, body = super().schema(name, offset).split("\n", 1)
        return compact(dict(json.loads(meta), table=name)) + "\n" + body

    def execute(self, action: str, args: dict) -> str:
        result = super().execute(action, args)
        if action == "export" and result.startswith("Result too large."):
            return (
                "Result too large. Nothing saved. The entire export shares 10,000 rows and 4,000,000 characters "
                "across all queries. Check COUNT(*) first. For summaries use GROUP BY. For full data use separate "
                "non-overlapping parts only if allowed. Never silently omit required rows."
            )
        if action in ("query", "export") and result.startswith("Tool error: no such column: "):
            missing = result.rsplit(".", 1)[-1].removeprefix("Tool error: no such column: ").casefold()
            ids = set(re.findall(r"\bt\d+\b", json.dumps(args.get("queries", args.get("sql"))).lower()))
            labels = {
                c.casefold(): f"{k}.{quote(c)}"
                for k, t in self.tables.items()
                if not ids or k in ids
                for c in t["columns"]
                if len(c) <= 120
            }
            close = [labels[c] for c in get_close_matches(missing[:120], sorted(labels), n=3)]
            result += (
                " Check schema for the correct table. Double-quote exact column names and single-quote text values."
            )
            if close:
                result += " Verify the meaning before using similar names " + ", ".join(close) + "."
        return result
