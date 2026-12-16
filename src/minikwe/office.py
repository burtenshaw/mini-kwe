"""Scoped file and tabular analysis tools. No model-supplied code or filesystem paths."""

import csv
import datetime
import io
import json
import sqlite3
import time
import zipfile
from collections.abc import Iterator
from functools import cached_property
from pathlib import Path

from docx import Document
from lxml import html
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from pypdf import PdfReader

from minikwe.agent import tool


def extract(path: Path) -> str:
    match path.suffix.lower():
        case ".html" | ".htm":
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            if not text.strip():
                return ""
            page = html.fromstring(text)
            for hidden in page.xpath("//script|//style|//template|//noscript"):
                hidden.drop_tree()
            for link in page.xpath("//a[@href]"):
                if link.get("href").startswith(("https://", "http://")):
                    link.tail = f" ({link.get('href')})" + (link.tail or "")
            return "\n".join(s.strip() for s in page.itertext() if s.strip())
        case ".pdf":
            return "\n".join(f"Page {i}\n{page.extract_text()}" for i, page in enumerate(PdfReader(path).pages, 1))
        case ".docx":
            doc = Document(path)
            paragraphs = [p.text for p in doc.paragraphs]
            tables = ["\t".join(c.text for c in r.cells) for t in doc.tables for r in t.rows]
            return "\n".join(paragraphs + tables)
        case ".xlsx":
            lines = []
            for sheet in load_workbook(path, read_only=True):
                lines.append(f"Sheet {sheet.title}")
                for row in sheet.values:
                    lines.append("\t".join(str(v) if v is not None else "" for v in row))
            return "\n".join(lines)
        case _:
            return path.read_text(encoding="utf-8-sig", errors="replace")


def invalid_package(path: Path) -> bool:
    if path.suffix.lower() not in (".xlsx", ".docx"):
        return False
    if not zipfile.is_zipfile(path):
        return True
    with zipfile.ZipFile(path) as archive:
        return "[Content_Types].xml" not in archive.namelist()


def artifact_text(path: Path) -> str:
    return "" if invalid_package(path) else extract(path)


def quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


class Workspace:
    allow_calculations = False
    tools = [
        tool("inventory", "List input and saved files with byte sizes and available SQL tables."),
        tool(
            "read",
            "Read a file by exact name, starting at character offset 0 or later.",
            name="string",
            offset="integer",
        ),
        tool(
            "search",
            "Find text in a file, case insensitive. Returns matching numbered lines.",
            name="string",
            term="string",
        ),
        tool(
            "query",
            "One read-only SQLite SELECT over input CSV or XLSX tables. Use inventory for names. CSV values are text. Returns up to 200 rows.",
            sql="string",
        ),
        tool(
            "write",
            "Save or replace a .txt, .md, .csv, .json, .docx (plain paragraphs), or .xlsx (JSON object mapping sheet names to arrays of rows).",
            name="string",
            content="string",
        ),
        tool(
            "append",
            "Append text to a saved .txt, .md or .csv. Include any needed newlines.",
            name="string",
            content="string",
        ),
    ]

    def __init__(self, inputs: Path, outputs: Path):
        self.inputs, self.outputs = inputs, outputs
        self.files = {p.name: p for p in inputs.iterdir() if p.is_file() and not p.is_symlink()}
        self.outputs.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(":memory:")
        if hasattr(self.db, "setlimit"):
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)

    def table_sources(self) -> Iterator[tuple[str, Iterator, dict]]:
        for path in sorted(self.files.values()):
            if path.suffix.lower() == ".csv":
                yield path.name, csv.reader(io.StringIO(extract(path))), {}
            elif path.suffix.lower() == ".xlsx":
                for sheet in load_workbook(path, read_only=True, data_only=True):
                    yield f"{path.name}/{sheet.title}", sheet.values, {}

    @cached_property
    def tables(self) -> dict:
        tables = {}

        for source, rows, metadata in self.table_sources():
            header = next(rows, [])
            if not header:
                continue
            columns = []
            for i, cell in enumerate(header):
                col = str(cell or f"col{i + 1}")
                while col.lower() in [c.lower() for c in columns]:
                    col += "_"
                columns.append(col)
            name = f"t{len(tables) + 1}"
            self.db.execute(f"CREATE TABLE {name} ({','.join(map(quote, columns))})")
            n = len(columns)
            self.db.executemany(
                f"INSERT INTO {name} VALUES ({','.join('?' * n)})",
                (
                    [
                        v.isoformat() if isinstance(v, (datetime.date, datetime.time)) else v
                        for v in (list(row) + [None] * n)[:n]
                    ]
                    for row in rows
                ),
            )
            tables[name] = dict(
                source=source,
                columns=columns,
                rows=self.db.execute(f"SELECT count(*) FROM {name}").fetchone()[0],
                **metadata,
            )
        self.db.execute("PRAGMA query_only=ON")
        allowed = {sqlite3.SQLITE_READ, sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
        self.db.set_authorizer(
            lambda op, a, b, *_: sqlite3.SQLITE_OK if op in allowed and b != "load_extension" else sqlite3.SQLITE_DENY
        )
        return tables

    def select(self, sql: str) -> sqlite3.Cursor:
        _ = self.tables
        deadline = time.monotonic() + 3
        self.db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
        return self.db.execute(sql)

    def execute(self, action: str, args: dict) -> str:
        try:
            return self._execute(action, args)
        except (ValueError, KeyError, TypeError, sqlite3.Error, csv.Error, IndexError, OverflowError) as error:
            return f"Tool error: {error}"

    def _execute(self, action: str, args: dict) -> str:
        if action == "inventory":
            return json.dumps(
                dict(
                    inputs={k: v.stat().st_size for k, v in self.files.items()},
                    outputs={p.name: p.stat().st_size for p in self.outputs.iterdir()},
                    tables=self.tables,
                )
            )
        if action == "query":
            if not self.tables and not self.allow_calculations:
                return "No tabular inputs."
            cur = self.select(args["sql"])
            rows = cur.fetchmany(201)
            return json.dumps(
                dict(columns=[c[0] for c in cur.description], rows=rows[:200], more=len(rows) > 200), default=str
            )
        name = args["name"]
        if name != Path(name).name or name in ("", ".", "..") or len(name.encode()) > 240:
            return "Use a simple filename without directories."
        path = self.outputs / name
        if path.is_symlink():
            return "Links are unavailable."
        if action in ("read", "search"):
            source = self.files.get(name, path)
            if not source.is_file():
                return "Unknown file. Use inventory."
            text = extract(source)
            if action == "search":
                term = args["term"].casefold()
                return (
                    "\n".join(f"{i}: {s}" for i, s in enumerate(text.splitlines(), 1) if term in s.casefold())[:20000]
                    or "No matches"
                )
            start = max(0, args["offset"])
            return f"{len(text)} characters, offset {start}\n" + text[start : start + 20000]
        if name in self.files:
            return "Choose a new name. Inputs are read-only."
        content = args["content"]
        if not isinstance(content, str):
            return "Supply a string."
        suffix = path.suffix.lower()
        if action == "append" and suffix in (".txt", ".md", ".csv") and path.is_file():
            path.write_text(path.read_text() + content)
        elif action != "write":
            return "Cannot append. First write a text file."
        elif suffix in (".txt", ".md", ".csv", ".json"):
            path.write_text(content)
        elif suffix == ".docx":
            doc = Document()
            for line in content.splitlines():
                doc.add_paragraph(line)
            doc.save(str(path))
        elif suffix == ".xlsx":
            data = json.loads(content)
            if not isinstance(data, dict) or not data or not all(isinstance(rows, list) for rows in data.values()):
                return "Expected a JSON object mapping sheet names to rows."
            book = Workbook()
            book.remove(book.active)
            for title, rows in data.items():
                sheet = book.create_sheet(title)
                for row in rows:
                    if not isinstance(row, list):
                        return "Each row must be an array."
                    sheet.append(row)
                sheet.freeze_panes = "A2"
                for i, col in enumerate(sheet.columns, 1):
                    sheet.column_dimensions[get_column_letter(i)].width = min(
                        60, max(len(str(c.value)) for c in col) + 3
                    )
            book.save(path)
        else:
            return "Unsupported extension. See write tool."
        return f"Saved {name} ({path.stat().st_size} bytes)."

    def artifacts(self) -> dict[str, str]:
        return {p.name: artifact_text(p) for p in sorted(self.outputs.iterdir()) if p.is_file() and not p.is_symlink()}


def workspace_for(policy: str, inputs: Path, outputs: Path) -> Workspace:
    if policy == "tablesplus":
        from minikwe.office_plus import TablesPlus

        return TablesPlus(inputs, outputs)
    if policy == "tables":
        from minikwe.office_tables import Tables

        return Tables(inputs, outputs)
    if policy in ("auditor", "surveyor", "scribe"):
        from minikwe.analyst import Auditor, Surveyor

        return (Auditor if policy == "auditor" else Surveyor)(inputs, outputs)
    if policy in ("analyst", "editor", "publisher", "proof", "reader"):
        from minikwe.analyst import Analyst, Reader

        return (Reader if policy == "reader" else Analyst)(inputs, outputs)
    return Workspace(inputs, outputs)
