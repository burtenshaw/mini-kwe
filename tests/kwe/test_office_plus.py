import json
from pathlib import Path

from openpyxl import Workbook

from minikwe.agent import KEEP, POLICIES
from minikwe.office import workspace_for


def test_schema_resolves_only_exact_input_sources(tmp_path: Path):
    (tmp_path / "source data.txt").write_text("item,qty\nA,20\nB,30\n")
    ws = workspace_for(KEEP["tablespluskeep"], tmp_path, tmp_path / "out")
    assert POLICIES["tablesplus"] == POLICIES["tables"]
    args = dict(table="source data.txt", offset=0)
    old = workspace_for(KEEP["tableskeep"], tmp_path, tmp_path / "old")
    assert old.execute("schema", args).startswith("Tool error")
    by_name = ws.execute("schema", args)
    assert by_name == ws.execute("schema", dict(table="t1", offset=0))
    assert json.loads(by_name.splitlines()[0])["table"] == "t1"
    assert ws.execute("write", dict(name="saved.csv", content="v\n1")).startswith("Saved ")
    for name in ("saved.csv", "../source data.txt", "source", "SOURCE DATA.TXT", "t1; DROP TABLE t1"):
        assert ws.execute("schema", dict(table=name, offset=0)).startswith("Tool error")
    assert json.loads(ws.execute("query", dict(sql="SELECT SUM(qty) FROM t1")))["rows"] == [[50]]


def test_schema_disambiguates_workbook_sheets_instead_of_guessing(tmp_path: Path):
    book = Workbook()
    book.active.title = "Old"
    book.create_sheet("New")
    for number, sheet in enumerate(book):
        sheet.append(["code"])
        sheet.append([number])
    book.save(tmp_path / "rates.xlsx")
    ws = workspace_for("tablesplus", tmp_path, tmp_path / "out")
    ambiguous = ws.execute("schema", dict(table="rates.xlsx", offset=0))
    assert "Multiple sheets" in ambiguous and "t1" in ambiguous and "rates.xlsx/New" in ambiguous
    page = ws.execute("schema", dict(table="rates.xlsx/New", offset=0)).splitlines()
    assert json.loads(page[0])["table"] == "t2" and json.loads(page[1])["sample"] == ["1"]


def test_column_feedback_preserves_the_error_and_does_not_execute_a_correction(tmp_path: Path):
    (tmp_path / "amounts.csv").write_text("Order ID,Amount USD\n023,42\n")
    (tmp_path / "other.csv").write_text("Amount USD\n80\n")
    ws = workspace_for("tablesplus", tmp_path, tmp_path / "out")
    sql = "SELECT amount_usd FROM t1"
    for action, args in [("query", dict(sql=sql)), ("export", dict(name="out.csv", queries={"Bad": sql}))]:
        result = ws.execute(action, args)
        assert result.startswith("Tool error: no such column")
        assert 't1."Amount USD"' in result and "t2." not in result and "schema" in result
    assert not ws.artifacts()
    assert json.loads(ws.execute("query", dict(sql='SELECT "Amount USD" FROM t1')))["rows"] == [["42"]]


def test_oversize_guidance_counts_all_sheets_and_preserves_saved_output(tmp_path: Path):
    ws = workspace_for("tablesplus", tmp_path, tmp_path / "out")
    assert ws.execute("export", dict(name="report.xlsx", queries={"Prior": "SELECT 12 AS total"})).startswith("Saved ")
    previous = (ws.outputs / "report.xlsx").read_bytes()
    sql = "WITH RECURSIVE seq(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM seq WHERE i<6000) SELECT i FROM seq"
    result = ws.execute("export", dict(name="report.xlsx", queries={"First": sql, "Second": sql}))
    assert "10,000 rows" in result and "4,000,000 characters" in result and "across all queries" in result
    assert "COUNT(*)" in result and "Nothing saved" in result
    assert (ws.outputs / "report.xlsx").read_bytes() == previous
