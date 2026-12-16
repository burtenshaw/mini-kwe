import csv
import json
from pathlib import Path

import pytest

from minikwe.agent import KEEP, ScopedTools
from minikwe.office import quote, workspace_for


@pytest.mark.parametrize(("suffix", "separator"), [("TXT", ","), ("txt", ";"), ("tsv", "\t"), ("psv", "|")])
def test_text_tables_preserve_quoted_values_and_leading_zeroes(tmp_path: Path, suffix: str, separator: str):
    source = tmp_path / f"orders.{suffix}"
    with source.open("w", encoding="utf-8-sig", newline="") as out:
        csv.writer(out, delimiter=separator).writerows(
            [['item "key"', "qty", "notes"], ["001", "12", f'one{separator}two "units"'], ["002", "4", ""]]
        )
    ws = workspace_for(KEEP["tableskeep"], tmp_path, tmp_path / "out")
    assert workspace_for("publisher", tmp_path, tmp_path / "old").tables == {}
    table = json.loads(ws.execute("inventory", {}))["tables"]["t1"]
    assert table["rows"] == 2 and table["header"] and table["delimiter"] == separator
    assert table["sample"][0] == ["001", "12", f'one{separator}two "units"']
    assert json.loads(ws.execute("query", dict(sql="SELECT SUM(CAST(qty AS INTEGER)) FROM t1")))["rows"] == [[16]]
    assert ws.execute("export", dict(name="out.csv", queries={"Data": "SELECT * FROM t1"})).startswith("Saved ")
    assert "001" in ws.execute("read", dict(name=source.name, offset=0))
    assert ws.execute("query", dict(sql="DELETE FROM t1")).startswith("Tool error")
    assert ws.execute("schema", dict(table="t1; DROP TABLE t1", offset=0)).startswith("Tool error")
    assert json.loads(ws.execute("query", dict(sql="SELECT COUNT(*) FROM t1")))["rows"] == [[2]]


def test_headerless_data_retains_every_record_and_native_table_ids(tmp_path: Path):
    (tmp_path / "a.txt").write_text("001,ready,,20\n002,ready,,30\n003,done,,10\n")
    (tmp_path / "b.csv").write_text("name,count\none,1\n")
    ws = workspace_for("tables", tmp_path, tmp_path / "out")
    listing = json.loads(ws.execute("inventory", {}))
    assert listing["tables"]["t1"]["source"] == "b.csv"
    assert listing["tables"]["t2"]["header"] is False
    assert json.loads(ws.execute("query", dict(sql="SELECT col1, col3, col4 FROM t2 ORDER BY col1")))["rows"] == [
        ["001", "", "20"],
        ["002", "", "30"],
        ["003", "", "10"],
    ]


def test_ragged_or_ambiguous_documents_remain_searchable_prose(tmp_path: Path):
    documents = [
        "Dear colleague, thanks.\nToday, a note.\nTomorrow, another message.\n",
        "name,amount\nA,5\nB,6\nC,7,extra\n",
        'name,amount\nA,5\n"unclosed,6\n',
        "name,amount\nA,5\n",
        "name,value\nx,1\ny,2\x00\n",
        "name,value\nx,1\ny," + "q" * 140000,
    ]
    for i, text in enumerate(documents):
        (tmp_path / f"note{i}.txt").write_text(text)
    ws = workspace_for("tables", tmp_path, tmp_path / "out")
    assert json.loads(ws.execute("inventory", {}))["tables"] == {}
    assert "another message" in ws.execute("evidence", dict(term="Tomorrow"))
    assert "unclosed" in ws.execute("search", dict(name="note2.txt", term="unclosed"))
    assert json.loads(ws.execute("query", dict(sql="SELECT 2 * 3")))["rows"] == [[6]]


def test_many_wide_tables_have_bounded_complete_catalog_and_schema(tmp_path: Path):
    names = [f"field {i} " + "x" * 50 for i in range(500)]
    (tmp_path / "a.csv").write_text(",".join(names) + "\n" + ",".join(map(str, range(len(names)))))
    for i in range(90):
        (tmp_path / f"other-{i}-{'n' * 120}.csv").write_text("name,value\nx,1\n")
    ws = workspace_for("tables", tmp_path, tmp_path / "out")
    env = ScopedTools(ws.tools, ws.execute)

    def pages(table: str) -> list:
        parts, offset = [], 0
        while offset is not None:
            result = env.execute(dict(name="schema", arguments=json.dumps(dict(table=table, offset=offset))))
            assert len(result) <= 24_000 and "[truncated;" not in result
            metadata, body = result.split("\n", 1)
            assert json.loads(metadata)["offset"] == offset
            parts.append(body)
            offset = json.loads(metadata)["next_offset"]
        assert len(parts) > 1
        return [json.loads(line) for line in "".join(parts).splitlines()]

    assert "catalog" in json.loads(env.execute(dict(name="inventory", arguments="{}")))["more"]
    assert sum(r["kind"] == "tables" for r in pages("catalog")) == 91
    columns = pages("t1")
    assert [r["column"] for r in columns] == names
    assert columns[48] == dict(position=49, column=names[48], sample=["48"])
    assert json.loads(ws.execute("query", dict(sql=f"SELECT {quote(columns[-1]['column'])} FROM t1")))["rows"] == [
        ["499"]
    ]
    assert ws.execute("schema", dict(table="t1", offset=-1)).startswith("Tool error")
