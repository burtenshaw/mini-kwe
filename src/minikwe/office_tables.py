"""Conservative text-table discovery and bounded, navigable SQL inventories."""

import csv
import json
import re
from collections.abc import Iterator
from itertools import chain, islice

from minikwe.agent import tool
from minikwe.analyst import Analyst
from minikwe.office import extract

LIMIT = 16_000


def compact(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def delimited(text: str) -> tuple[Iterator, dict] | None:
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 3 or "\x00" in text or "\ufffd" in text or max(map(len, lines)) > csv.field_size_limit():
        return None
    for delimiter in ("\t", "|", ";", ","):
        if delimiter not in lines[0]:
            continue
        width = len(next(csv.reader([lines[0]], delimiter=delimiter)))
        if not 2 <= width <= 1024:
            continue
        # Require a full rectangular file. Quoted delimiters and doubled quotes stay inside their field.
        sep = re.escape(delimiter)
        field = rf'(?:"(?:[^"]|"")*"|[^{sep}"]*)'
        record = re.compile(rf"{field}(?:{sep}{field}){{{width - 1}}}")
        if not all(record.fullmatch(line) for line in lines):
            continue
        first, *sample = islice(csv.reader(lines, delimiter=delimiter), 33)
        columns = list(zip(*sample, strict=True))
        if not any(any(col) and all(len(v.split()) <= 1 for v in col) for col in columns):
            continue
        if all(row[-1].rstrip().endswith((".", "!", "?")) for row in sample):
            continue
        header = len(set(first)) == width and all(
            0 < len(label) <= 128 and any(c.isalpha() for c in label) and label not in col
            for label, col in zip(first, columns, strict=True)
        )
        rows = csv.reader(lines, delimiter=delimiter)
        if not header:
            rows = chain([[f"col{i + 1}" for i in range(width)]], rows)
        return rows, dict(delimiter=delimiter, header=header)
    return None


class Tables(Analyst):
    tools = [
        *(t for t in Analyst.tools if t["function"]["name"] != "query"),
        tool(
            "query",
            "Read-only SQLite SELECT on inventory tables, including delimited text. Use schema for exact column names. CSV and text values are strings. Returns 200 rows.",
            sql="string",
        ),
        tool(
            "schema",
            "List numbered columns and sample values for a table ID, or use catalog for all files and tables. Start at character offset 0. Continue at next_offset.",
            table="string",
            offset="integer",
        ),
    ]

    def table_sources(self) -> Iterator[tuple[str, Iterator, dict]]:
        yield from super().table_sources()
        for path in sorted(self.files.values()):
            if path.suffix.lower() in (".txt", ".tsv", ".psv") and (match := delimited(extract(path))):
                yield path.name, *match

    def sample(self, name: str) -> list:
        return [
            [str(value)[:48] if value is not None else None for value in row]
            for row in self.select(f"SELECT * FROM {name} LIMIT 2")
        ]

    def directory(self) -> dict:
        return dict(
            inputs={k: v.stat().st_size for k, v in self.files.items()},
            outputs={p.name: p.stat().st_size for p in self.outputs.iterdir()},
            tables={
                key: dict({k: v for k, v in entry.items() if k != "columns"}, column_count=len(entry["columns"]))
                for key, entry in self.tables.items()
            },
        )

    def inventory(self) -> str:
        listing = self.directory()
        for key, entry in listing["tables"].items():
            entry["columns"] = self.tables[key]["columns"]
            entry["sample"] = self.sample(key)
        for omit in ("sample", "columns", "first_columns"):
            if len(result := compact(listing)) <= LIMIT:
                return result
            listing["more"] = "Use schema with a table ID and offset 0 for all column names and examples."
            for entry in listing["tables"].values():
                values = entry.pop(omit)
                if omit == "columns":
                    entry["first_columns"] = values[:6]
        if len(result := compact(listing)) <= LIMIT:
            return result
        return compact(
            dict(
                counts={k: len(v) for k, v in self.directory().items()},
                more="Use schema with table catalog and offset 0.",
            )
        )

    def schema(self, name: str, offset: int) -> str:
        if name == "catalog":
            items = [
                dict(kind=kind, id=key, details=value)
                for kind, entries in self.directory().items()
                for key, value in entries.items()
            ]
        elif name in self.tables:
            rows = self.sample(name)
            items = [
                dict(position=i + 1, column=column, sample=[r[i] for r in rows])
                for i, column in enumerate(self.tables[name]["columns"])
            ]
        else:
            raise ValueError("Choose a table ID from inventory or use catalog.")
        text = "\n".join(map(compact, items))
        if not isinstance(offset, int) or not 0 <= offset <= len(text):
            raise ValueError("Use a character offset from the previous page or start at 0.")
        end = min(offset + LIMIT, len(text))
        if end < len(text):
            boundary = text.rfind("\n", offset, end)
            if boundary >= offset:
                end = boundary + 1
        return (
            compact(dict(offset=offset, next_offset=end if end < len(text) else None, entries=len(items)))
            + "\n"
            + text[offset:end]
        )

    def _execute(self, action: str, args: dict) -> str:
        if action == "inventory":
            return self.inventory()
        if action == "schema":
            return self.schema(args["table"], args["offset"])
        return super()._execute(action, args)
