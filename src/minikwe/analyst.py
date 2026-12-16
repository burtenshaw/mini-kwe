"""Read-only evidence search and SQL-driven deliverables for office work."""

import csv
import io
import json
import re
from functools import cached_property
from pathlib import Path

from minikwe.agent import tool
from minikwe.office import Workspace, extract, quote

EXPORT = tool(
    "export",
    "Save SELECT results directly. queries maps sheet/section names to SQLite SELECT strings. CSV needs one query. XLSX makes one sheet per query. For TXT/MD/DOCX put [[section]] markers in text to insert tables. For CSV/XLSX set text to empty. Limit 10000 rows total.",
    name="string",
    queries="object",
    text="string",
)
EXPORT["function"]["parameters"]["properties"]["queries"]["additionalProperties"] = {"type": "string"}


def literal(value: str | int | float | None) -> str | int | float | None:
    if (
        isinstance(value, str)
        and value.lstrip().startswith(("=", "+", "-", "@"))
        and not re.fullmatch(r"[+-]?[0-9.,]+", value)
    ):
        return "'" + value
    return value


class Analyst(Workspace):
    allow_calculations = True
    tools = [
        *(t for t in Workspace.tools if t["function"]["name"] != "query"),
        tool(
            "query",
            "Read-only SQLite SELECT for calculations and CSV/XLSX tables. Use inventory for names. CSV values are text. Returns 200 rows.",
            sql="string",
        ),
        tool(
            "evidence",
            "Search all reference documents for a literal phrase. Gives surrounding lines and page numbers. Use search or query for CSV/XLSX.",
            term="string",
        ),
        EXPORT,
    ]

    @cached_property
    def references(self) -> dict[str, list[str]]:
        return {k: extract(p).splitlines() for k, p in self.files.items() if p.suffix.lower() not in (".xlsx", ".csv")}

    def evidence(self, term: str) -> str:
        if not isinstance(term, str) or not term.strip():
            return "Use a nonempty phrase."
        hits = []
        for name, lines in self.references.items():
            page = ""
            count = 0
            for i, line in enumerate(lines):
                if name.lower().endswith(".pdf") and re.fullmatch(r"Page \d+", line):
                    page = line
                position = line.casefold().find(term.casefold())
                if position >= 0:
                    before = " ".join([*lines[max(0, i - 2) : i], line[:position]])[-200:]
                    after = " ".join([line[position:], *lines[i + 1 : i + 3]])[:450]
                    hits.append(f"{name} {page} line {i + 1}: {before}{after}")
                    count += 1
                    if count == 6:
                        break
        return "\n".join(hits) or "No matches in documents."

    def export(self, args: dict) -> str:
        name, queries, text = args["name"], args["queries"], args.get("text", "")
        suffix = Path(name).suffix.lower()
        if not isinstance(queries, dict) or not queries or not isinstance(text, str):
            return "Use an object mapping table names to SELECT statements and a text string."
        if suffix == ".csv" and len(queries) != 1:
            return "CSV takes one query."
        if suffix in (".csv", ".xlsx") and text:
            return "Set text to empty for a data file."
        if suffix not in (".csv", ".xlsx", ".md", ".txt", ".docx"):
            return "Use CSV, XLSX, MD, TXT or DOCX."
        tables = {}
        remaining = 10000
        size = 0
        for title, sql in queries.items():
            if not title.strip() or not isinstance(sql, str):
                return "Use a nonempty title and a SELECT string."
            cur = self.select(sql)
            rows = [[col[0] for col in cur.description]]
            for row in cur:
                remaining -= 1
                size += sum(len(str(v)) + 1 for v in row)
                if remaining < 0 or size > 4000000:
                    return "Result too large. Filter or aggregate."
                rows.append(list(row))
            tables[title] = rows
        if suffix in (".xlsx", ".csv"):
            data = {k: [[literal(item) for item in row] for row in rows] for k, rows in tables.items()}
            if suffix == ".xlsx":
                text = json.dumps(data)
            else:
                buf = io.StringIO()
                csv.writer(buf).writerows(next(iter(data.values())))
                text = buf.getvalue()
        else:
            if any(f"[[{title}]]" not in text for title in tables):
                return "Include a [[title]] marker for each query in text."

            def table(match: re.Match) -> str:
                rows = tables[match[1]]
                return "\n".join("\t".join("" if v is None else str(v) for v in row) for row in rows)

            text = re.sub(r"\[\[([^\[\]]+)\]\]", table, text)
        result = super()._execute("write", {"name": name, "content": text})
        counts = {k: len(v) - 1 for k, v in tables.items()}
        return f"{result} Data rows {json.dumps(counts)}"

    def _execute(self, action: str, args: dict) -> str:
        if action == "export":
            return self.export(args)
        if action == "evidence":
            return self.evidence(args["term"])
        if action == "inventory":
            listing = json.loads(super()._execute(action, args))
            for key, entry in listing["tables"].items():
                entry["sample"] = [
                    [str(x)[:60] if x is not None else None for x in row[:16]]
                    for row in self.select(f"SELECT * FROM {key} LIMIT 2")
                ]
            return json.dumps(listing)
        return super()._execute(action, args)


class Reader(Analyst):
    guidance = (
        "No SQL tables are loaded. Use evidence, search and read for document data. "
        "Saved files do not become tables. For query or export, use SELECT with verified values. "
        "For example, replace the numbers in WITH data(x) AS (VALUES (3),(4)) SELECT SUM(x) FROM data."
    )

    def execute(self, action: str, args: dict) -> str:
        result = super().execute(action, args)
        if action == "inventory" and result.startswith("{"):
            listing = json.loads(result)
            if not listing["tables"]:
                return json.dumps(dict(listing, sql_guidance=self.guidance))
        if action in ("query", "export") and result.startswith("Tool error: no such table") and not self.tables:
            return f"{result}. {self.guidance}"
        return result


class Auditor(Analyst):
    tools = [
        *Analyst.tools,
        tool(
            "revise",
            "Replace one exact, unique passage in a saved .txt, .md, .csv or .docx. Include neighboring text if ambiguous.",
            name="string",
            old="string",
            new="string",
        ),
    ]

    def _execute(self, action: str, args: dict) -> str:
        if action != "revise":
            return super()._execute(action, args)
        name, old, new = args["name"], args["old"], args["new"]
        if not isinstance(old, str) or not old.strip() or not isinstance(new, str):
            return "Supply a nonempty passage and a replacement string."
        saved = {p.name: p for p in self.outputs.iterdir() if p.is_file() and not p.is_symlink()}
        if name not in saved or saved[name].suffix.lower() not in (".txt", ".md", ".csv", ".docx"):
            return "Choose a saved .txt, .md, .csv or .docx file."
        path = saved[name]
        text = extract(path) if path.suffix.lower() == ".docx" else path.read_bytes().decode("utf-8")
        if old not in text or text.find(old) != text.rfind(old):
            return "Passage absent or ambiguous. Read the file and copy one exact, unique passage."
        return super()._execute("write", dict(name=name, content=text.replace(old, new, 1)))


class Surveyor(Auditor):
    @cached_property
    def categories(self) -> dict:
        results = {}
        remaining = 4000
        for name, table in self.tables.items():
            if not 1 <= table["rows"] <= 50_000 or len(table["columns"]) > 64:
                continue
            results[name] = {}
            for column in table["columns"]:
                counts = self.select(f"SELECT {quote(column)}, COUNT(*) FROM {name} GROUP BY 1 LIMIT 9").fetchall()
                if len(counts) <= 8 and all(len(str(v)) <= 60 for v, _ in counts):
                    remaining -= len(json.dumps({column: counts}))
                    if remaining < 0:
                        return results
                    results[name][column] = counts
        return results

    def _execute(self, action: str, args: dict) -> str:
        response = super()._execute(action, args)
        if action != "inventory":
            return response
        listing = json.loads(response)
        for name, counts in self.categories.items():
            if counts:
                listing["tables"][name]["value_counts"] = counts
        return json.dumps(listing)
