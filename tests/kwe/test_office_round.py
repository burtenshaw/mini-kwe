import json
from pathlib import Path

import pytest

from minikwe.agent import KEEP, POLICIES, PUBLISH, PUBLISHERS, ScopedTools
from minikwe.office import workspace_for
from minikwe.office_round import OFFICE_PROMPTS, guide_draft


def test_reader_distinguishes_document_values_from_input_tables(tmp_path: Path):
    (tmp_path / "report.md").write_text("Orders numbered 11 and 13")
    ws = workspace_for(KEEP["readerkeep"], tmp_path, tmp_path / "out")
    publisher = workspace_for(KEEP["publisherkeep"], tmp_path, tmp_path / "control")
    assert ws.tools == publisher.tools
    listing = json.loads(ws.execute("inventory", {}))
    assert listing["tables"] == {} and "No SQL tables" in listing["sql_guidance"]
    assert "sql_guidance" not in json.loads(publisher.execute("inventory", {}))
    assert "11 and 13" in ws.execute("evidence", dict(term="orders"))
    sql = "SELECT * FROM t1"
    assert listing["sql_guidance"] in ws.execute("query", dict(sql=sql))
    assert listing["sql_guidance"] in ws.execute("export", dict(name="bad.csv", queries={"Data": sql}))
    assert not ws.artifacts()
    assert json.loads(ws.execute("query", dict(sql="SELECT 11 + 13")))["rows"] == [[24]]
    query = "WITH data(x) AS (VALUES (11),(13)) SELECT SUM(x) AS total FROM data"
    assert ws.execute("export", dict(name="out.csv", queries={"Data": query})).startswith("Saved ")
    assert ws.artifacts()["out.csv"].splitlines() == ["total", "24"]
    assert json.loads(ws.execute("inventory", {}))["tables"] == {}


def test_reader_leaves_populated_inventory_and_sql_errors_unchanged(tmp_path: Path):
    (tmp_path / "orders.csv").write_text("units\n5\n7\n")
    reader = workspace_for("reader", tmp_path, tmp_path / "out")
    control = workspace_for("publisher", tmp_path, tmp_path / "control")
    assert reader.execute("inventory", {}) == control.execute("inventory", {})
    assert reader.execute("query", dict(sql="SELECT * FROM missing")) == "Tool error: no such table: missing"
    assert json.loads(reader.execute("query", dict(sql="SELECT SUM(units) FROM t1")))["rows"] == [[12]]


@pytest.mark.parametrize(
    ("policy", "extension"),
    [("auditor", "txt"), ("surveyor", "md"), ("auditor", "csv"), ("surveyor", "docx")],
)
def test_revision_requires_a_unique_passage_and_preserves_surrounding_text(tmp_path: Path, policy: str, extension: str):
    ws = workspace_for(policy, tmp_path, tmp_path / "out")
    name = f"result.{extension}"
    content = "AAA,8\nB,8\nTotal,17"
    assert ws.execute("write", dict(name=name, content=content)).startswith("Saved ")
    for old in ("AA", "8", "Missing", "", "17.00"):
        assert not ws.execute("revise", dict(name=name, old=old, new="9")).startswith("Saved ")
    assert ws.artifacts()[name] == content
    assert ws.execute("revise", dict(name=name, old="Total,17", new="Total,16")).startswith("Saved ")
    assert ws.artifacts()[name] == "AAA,8\nB,8\nTotal,16"


def test_revise_is_scoped_to_regular_deliverables(tmp_path: Path):
    reference = tmp_path / "notes.md"
    reference.write_text("source")
    ws = workspace_for("surveyor", tmp_path, tmp_path / "out")
    (ws.outputs / "link.md").symlink_to(reference)
    assert ws.execute("write", dict(name="book.xlsx", content='{"Sheet":[["source"]]}')).startswith("Saved ")
    for name in ("notes.md", "link.md", "../notes.md", str(reference), "book.xlsx"):
        assert not ws.execute("revise", dict(name=name, old="source", new="changed")).startswith("Saved ")
    assert reference.read_text() == "source"
    assert ws.artifacts() == {"book.xlsx": "Sheet Sheet\nsource"}


def test_value_counts_include_blanks_and_omit_high_cardinality_columns(tmp_path: Path):
    (tmp_path / "orders.csv").write_text(
        '"a""b",id,case\n' + "".join(f"X,{i},{'ok' if i < 7 else ''}\n" for i in range(10))
    )
    surveyor = workspace_for("surveyor", tmp_path, tmp_path / "out")
    assert json.loads(surveyor.execute("inventory", {}))["tables"]["t1"]["value_counts"] == {
        'a"b': [["X", 10]],
        "case": [["", 3], ["ok", 7]],
    }
    assert surveyor.execute("export", dict(name="data.csv", queries={"Data": "SELECT * FROM t1"})).startswith("Saved ")
    assert surveyor.execute("revise", dict(name="data.csv", old="X,4,ok", new="Y,4,ok")).startswith("Saved ")
    assert (surveyor.outputs / "data.csv").read_bytes().count(b"\r\n") == 11
    assert "data.csv" in json.loads(surveyor.execute("inventory", {}))["outputs"]
    publisher = workspace_for("publisher", tmp_path, tmp_path / "control")
    assert "value_counts" not in publisher.execute("inventory", {})
    assert "revise" not in {t["function"]["name"] for t in publisher.tools}
    assert POLICIES["publisher"] == PUBLISH
    for name in OFFICE_PROMPTS:
        assert name in PUBLISHERS and POLICIES[name].startswith(PUBLISH)


def test_scribe_responds_once_to_a_rejected_save_without_executing_it(tmp_path: Path):
    ws = workspace_for("scribe", tmp_path, tmp_path / "out")
    assert ws.tools == workspace_for("surveyor", tmp_path, tmp_path / "other").tools
    env = ScopedTools(ws.tools, ws.execute)
    action = dict(name="write", arguments='{"name":"answer.md","content":"unfinished')
    wire = [
        dict(role="assistant", tool_calls=[dict(id="a", function=action)]),
        dict(role="tool", tool_call_id="a", content=env.execute(action)),
        dict(role="user", content="Turn reminder"),
    ]
    guide_draft(wire)
    assert "did not execute" in wire[-1]["content"] and "unfinished" not in wire[-1]["content"]
    assert not ws.artifacts()
    wire.append(dict(role="assistant", content="Finished"))
    guide_draft(wire)
    assert wire[-1]["role"] == "assistant"


def test_scribe_ignores_invalid_reads_and_batches_with_a_successful_save(tmp_path: Path):
    ws = workspace_for("scribe", tmp_path, tmp_path / "out")
    env = ScopedTools(ws.tools, ws.execute)
    write = dict(name="write", arguments=json.dumps(dict(name="answer.md", content="Valid")))
    for batch in ([dict(name="read", arguments="{")], [write, dict(name="write", arguments="{")]):
        calls = [dict(id=str(n), function=c) for n, c in enumerate(batch)]
        wire = [dict(role="assistant", tool_calls=calls)]
        wire.extend(dict(role="tool", tool_call_id=c["id"], content=env.execute(c["function"])) for c in calls)
        guide_draft(wire)
        assert wire[-1]["role"] == "tool"
    assert ws.artifacts() == {"answer.md": "Valid"}
