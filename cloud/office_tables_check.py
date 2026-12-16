"""Measure publisher inventories and exercise the opt-in table tools on actual Easy fixtures inside HF."""

import csv
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from tool_metrics import read

ROOT = Path("/out")


def profile(path: Path) -> dict:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = [line for line in text.splitlines() if line.strip()]
    result = dict(size=path.stat().st_size, lines=len(lines), replacement=text.count("\ufffd"), nul=text.count("\x00"))
    if not lines or max(map(len, lines)) > 100_000:
        return result
    for delimiter in (",", "\t", ";", "|"):
        if delimiter not in lines[0]:
            continue
        first = next(csv.reader([lines[0]], delimiter=delimiter))
        result[delimiter] = dict(
            columns=len(first),
            unique=len(set(first)),
            empty=first.count(""),
            longest=max(map(len, first)),
            widths=Counter(map(len, csv.reader(lines, delimiter=delimiter))).most_common(5),
        )
    return result


def pages(ws, table: str) -> tuple[list[dict], int]:
    records, offset, count = [], 0, 0
    while offset is not None:
        page = ws.execute("schema", dict(table=table, offset=offset))
        assert len(page) < 24_000
        meta, body = page.split("\n", 1)
        records.append(body)
        offset = json.loads(meta)["next_offset"]
        count += 1
    return [json.loads(x) for x in "".join(records).splitlines()], count


def verify(ws, initial: dict) -> dict:
    from minikwe.office import quote

    text = ws.execute("inventory", {})
    assert len(text) <= 16_000
    listing = json.loads(text)
    catalog, catalog_pages = pages(ws, "catalog")
    assert sum(r["kind"] == "tables" for r in catalog) == len(ws.tables)
    if "tables" in listing:
        assert set(listing["tables"]) == set(ws.tables)
    added, checked, schema_pages = [], 0, 0
    for name, metadata in ws.tables.items():
        records, count = pages(ws, name)
        schema_pages += count
        assert [r["column"] for r in records] == metadata["columns"]
        checked += len(records)
        if len(records) >= 49:
            column = records[48]["column"]
            query = json.loads(ws.execute("query", dict(sql=f"SELECT {quote(column)} FROM {name} LIMIT 2")))
            assert query["columns"] == [column]
            assert records[48]["sample"] == [str(x[0])[:48] if x[0] is not None else None for x in query["rows"]]
        if "delimiter" in metadata:
            path = ws.files[metadata["source"]]
            rows = csv.reader(path.read_text(encoding="utf-8-sig").splitlines(), delimiter=metadata["delimiter"])
            if metadata["header"]:
                next(rows)
            for expected, actual in zip(rows, ws.select(f"SELECT * FROM {name} ORDER BY rowid"), strict=True):
                assert expected == list(actual)
            added.append(dict(rows=metadata["rows"], columns=len(records), header=metadata["header"]))
    assert len(ws.tables) == initial["tables"] + len(added)
    return dict(
        inventory=len(text),
        catalog_pages=catalog_pages,
        schema_pages=schema_pages,
        columns_checked=checked,
        added=added,
    )


def check(index: int, config: dict) -> dict:
    from minikwe.jobbench import _manifest, _select, _stage
    from minikwe.office import workspace_for

    with TemporaryDirectory() as work:
        source = Path(work) / "in"
        _stage(_select(_manifest(), "easy", index), source)
        ws = workspace_for("publisher", source, Path(work) / "out")
        before = ws.execute("inventory", {})
        result = dict(
            index=index,
            inventory=len(before),
            tables=len(ws.tables),
            columns=max((len(t["columns"]) for t in ws.tables.values()), default=0),
            text=[profile(p) for p in sorted(ws.files.values()) if p.suffix.lower() in (".txt", ".tsv", ".psv")],
        )
        if config.get("verify"):
            result["tableskeep"] = verify(workspace_for("tables", source, Path(work) / "new"), result)
        return result


if __name__ == "__main__":
    subprocess.run(["tar", "xzf", "/out/office-v2.tgz"], check=True)
    sys.path[:0] = ["lib", "src"]
    config = json.loads(sys.argv[1])
    ids = {r["index"] for r in read(ROOT, "f1bofficepublisher")}
    if not set(config["indices"]) <= ids:
        raise ValueError("Outside the selected Easy sample")
    rows = [check(i, config) for i in config["indices"]]
    (ROOT / config["output"]).write_text(json.dumps(rows, indent=2) + "\n")
