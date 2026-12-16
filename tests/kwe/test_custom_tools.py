import csv
import json
import zipfile
from pathlib import Path

from openpyxl import load_workbook

from minikwe.agent import ToolModel
from minikwe.analyst import Analyst
from minikwe.navigation import Page
from minikwe.office import Workspace, workspace_for
from minikwe.ranking import forest, rank


def test_searchable_snapshot_order_context_and_rank():
    source = '<main><button backend_node_id="1" aria_label="Open menu"/>'
    source += "".join(f'<a backend_node_id="{i}">Article {i}</a>' for i in range(2, 200))
    source += '<input backend_node_id="200" placeholder="Origin"/><a backend_node_id="999">Hidden</a></main>'
    page = Page(source, {str(i) for i in range(1, 201)})
    assert "200 input" in page.prompt("Set an origin", "example", [])
    assert page.rank("Origin") == ["200"] and page.rank("open menu") == ["1"]
    assert page.execute("locate", {"query": "", "offset": 199}) == "200 matches\n200 input placeholder=Origin"
    assert "199 a Article 199" in page.execute("inspect", {"id": 200})
    assert "Unknown" in page.execute("inspect", {"id": "999"})
    assert "Hidden" not in page.prompt("Set an origin", "example", ["click"])


def test_large_sql_exports_and_constraints(tmp_path: Path):
    (tmp_path / "source.csv").write_text("name,units\n" + "".join(f"Item{i},{i}\n" for i in range(450)))
    ws = workspace_for("analyst", tmp_path, tmp_path / "out")
    assert type(workspace_for("checkpoint", tmp_path, tmp_path / "reference")) is Workspace
    assert json.loads(ws.execute("inventory", {}))["tables"]["t1"]["sample"][0] == ["Item0", "0"]
    queries = {"Full": "SELECT * FROM t1", "Summary": "SELECT SUM(units) AS Total, '=2+2' AS tag FROM t1"}
    assert "Saved" in ws.execute("export", {"name": "a.xlsx", "queries": queries})
    book = load_workbook(ws.outputs / "a.xlsx")
    assert book["Full"].max_row == 451 and book["Summary"]["A2"].value == sum(range(450))
    assert book["Summary"]["B2"].data_type == "s"
    assert "Saved" in ws.execute("export", {"name": "full.csv", "queries": {"Orders": queries["Full"]}})
    assert len(list(csv.reader((ws.outputs / "full.csv").read_text().splitlines()))) == 451
    for name in ["source.csv", "../x.csv", "/tmp/bad.csv"]:
        assert "Saved" not in ws.execute("export", {"name": name, "queries": {"A": "SELECT 1"}})
    for sql in [
        "DROP TABLE t1",
        "ATTACH ':memory:' AS other",
        "select load_extension('file')",
        "select * from t1,t1 b",
    ]:
        assert "Saved" not in ws.execute("export", {"name": "bad.csv", "queries": {"A": sql}})
    assert not (ws.outputs / "bad.csv").exists()
    assert json.loads(ws.execute("query", {"sql": "SELECT COUNT(*) FROM t1"}))["rows"] == [[450]]


def test_documents_and_calculations_without_tables(tmp_path: Path):
    (tmp_path / "terms.md").write_text("Title\nNet amounts\ninclude the discount\nQuarter 4")
    (tmp_path / "notes.txt").write_text("A" * 800 + "\n" + "B" * 1200 + " cap is 50 per week")
    ws = Analyst(tmp_path, tmp_path / "out")
    assert "cap is 50 per week" in ws.execute("evidence", {"term": "CAP"})
    assert "terms.md" in ws.execute("evidence", {"term": "NET"})
    assert "discount" in ws.execute("evidence", {"term": "net"})
    assert json.loads(ws.execute("query", {"sql": "SELECT round(7.5*2)"}))["rows"] == [[15]]
    args = {
        "name": "memo.docx",
        "queries": {"Totals": "SELECT 3*5 AS net, '[[Other]]' AS data", "Other": "SELECT 1 AS x"},
    }
    assert "marker" in ws.execute("export", args)
    assert "Saved" in ws.execute("export", dict(args, text="Report\n[[Totals]]\n[[Other]]"))
    assert ws.artifacts() == {"memo.docx": "Report\nnet\tdata\n15\t[[Other]]\nx\n1"}


def test_learned_order_is_invariant_to_candidate_ids():
    def snapshot(keys: list[str]) -> Page:
        markup = f'<main><a backend_node_id="{keys[0]}">Open offers</a><input placeholder="Destination" backend_node_id="{keys[1]}"><button backend_node_id="{keys[2]}">Go</button></main>'
        return Page(markup, set(keys))

    assert len(forest()) == 100
    a = snapshot(["7", "58", "2"])
    b = snapshot(["751", "1", "12"])
    task = "Find a trip to Madrid"
    history = ["[button] Find trips -> CLICK"]
    assert [a.labels[k] for k in rank(a, task, history)] == [b.labels[k] for k in rank(b, task, history)]
    assert "Find trips" in a.prompt(task, "site", history, learned="guide")
    assert set(rank(a, task, [])) == set(a.nodes)


def test_save_only_step_after_draft_turns_then_releases_research_tools(tmp_path: Path, scripted):
    ws = Analyst(tmp_path, tmp_path / "out")
    router = scripted([({"role": "assistant", "content": "x"}, "stop")] * 2)
    router.effort = "low"
    model = ToolModel(router, ws.tools, 4096, draft=14)
    messages = [{"role": "assistant", "content": ""} for _ in range(14)]
    model.query(messages)
    assert {t["function"]["name"] for t in router.sent[-1]["tools"]} == {"append", "write", "export"}
    assert router.sent[-1]["reasoning_effort"] == "none" and router.sent[-1]["messages"][-1]["role"] == "user"
    messages.append({"role": "tool", "content": ws.execute("write", {"name": "draft.md", "content": "Draft"})})
    model.query(messages)
    assert router.sent[-1]["tools"] == ws.tools and router.sent[-1]["reasoning_effort"] == "low"


def test_unreadable_office_package_does_not_hide_valid_files(tmp_path: Path):
    ws = Workspace(tmp_path, tmp_path / "out")
    with zipfile.ZipFile(ws.outputs / "invalid.xlsx", "w") as archive:
        archive.writestr("fragment.xml", "partial content")
    (ws.outputs / "broken.docx").write_bytes(b"partial")
    ws.execute("write", {"name": "final.docx", "content": "Valid evidence"})
    assert ws.artifacts() == {"invalid.xlsx": "", "broken.docx": "", "final.docx": "Valid evidence"}
