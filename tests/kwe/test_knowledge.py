import json
from pathlib import Path

import pytest

from minikwe.agent import POLICIES, Router, ScopedTools, ToolModel
from minikwe.office import Workspace
from minikwe.web import candidates, grade


def test_isolated_tools_and_sql(tmp_path: Path):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "orders.csv").write_text("client,amount\nA,37\nB,4\nA,2\n")
    ws = Workspace(inputs, tmp_path / "work")
    assert json.loads(ws.execute("inventory", {}))["tables"]["t1"]["rows"] == 3
    assert json.loads(
        ws.execute("query", {"sql": "select client,sum(amount) from t1 group by client order by client"})
    )["rows"] == [["A", 39], ["B", 4]]
    for sql in ["DROP TABLE t1", "ATTACH ':memory:' AS other", "SELECT load_extension('n/a')", "pragma database_list"]:
        assert ws.execute("query", {"sql": sql}).startswith("Tool error")
    for name in ["orders.csv", "../input.txt", "/tmp/other.md", ".", ""]:
        ws.execute("write", {"name": name, "content": "bad"})
    assert not ws.artifacts() and (inputs / "orders.csv").read_text().endswith("A,2\n")


def test_deliverables(tmp_path: Path):
    ws = Workspace(tmp_path, tmp_path / "output")
    for name, content in [("book.xlsx", '{"Summary":[["A",39]]}'), ("brief.docx", "Result\n39"), ("report.txt", "Sum")]:
        assert "Saved" in ws.execute("write", {"name": name, "content": content})
    ws.execute("append", {"name": "report.txt", "content": " 39"})
    assert ws.artifacts() == {"book.xlsx": "Sheet Summary\nA\t39", "brief.docx": "Result\n39", "report.txt": "Sum 39"}
    assert "Result" in ws.execute("search", {"name": "brief.docx", "term": "result"})
    assert "39" in ws.execute("read", {"name": "report.txt", "offset": 4})


def test_scoped_repeats_and_delivery(tmp_path: Path):
    ws = Workspace(tmp_path, tmp_path / "out")
    tools = ScopedTools(ws.tools, ws.execute, True)
    assert "Unknown" in tools.execute({"name": "shell", "arguments": "{}"})
    assert "Invalid" in tools.execute({"name": "read", "arguments": "{"})
    arg = {"name": "query", "arguments": '{"sql":"select 1"}'}
    assert "No tabular" in tools.execute(arg)
    assert "Already" in tools.execute(arg)
    model = ToolModel(Router(), ws.tools, 4096, "deliver")
    assert [t["function"]["name"] for t in model.delivery_tools([{"role": "assistant"}] * 12)] == ["write"]
    assert set(POLICIES) >= {"deliver", "basic", "verify"}


@pytest.mark.parametrize(
    ("op", "value", "score"), [("TYPE", "Austin", 1), ("CLICK", "Austin", 0), ("TYPE", "Boston", 0)]
)
def test_blind_dom_and_scoring(op: str, value: str, score: int):
    row = dict(
        cleaned_html='<button backend_node_id="2">Next</button><input backend_node_id="1" placeholder="City">',
        pos_candidates=[{"backend_node_id": "1"}],
        neg_candidates=[{"backend_node_id": "2"}],
        annotation_id="x",
        website="example",
        operation={"op": "TYPE", "value": "Austin"},
    )
    assert list(candidates(row)) == ["2", "1"]
    assert grade(row, json.dumps(dict(id=1, op=op, value=value)))["score"] == score
    assert grade(row, "bad")["score"] == 0
    row["pos_candidates"] = []
    assert not grade(row, "{}")["details"]["available"]


def test_saved_page_is_inert(tmp_path: Path):
    (tmp_path / "page.html").write_text(
        '<html><script>hidden</script><body><a href="https://example.org/ref">Evidence</a><p>42</p></body></html>'
    )
    ws = Workspace(tmp_path, tmp_path / "out")
    result = ws.execute("read", {"name": "page.html", "offset": 0})
    assert "Evidence" in result and "https://example.org/ref" in result and "42" in result
    assert "hidden" not in result


def test_tool_budget_and_invalidation(tmp_path: Path):
    from minikwe.agent import BudgetedTools

    ws = Workspace(tmp_path, tmp_path / "out")
    tools = BudgetedTools(ws.tools, ws.execute, 5)
    read = dict(name="inventory", arguments="{}")
    write = dict(name="write", arguments=json.dumps({"name": "note.md", "content": "final"}))
    assert "note.md" not in tools.execute(read)
    assert "Duplicate" in tools.execute(read)
    assert "Saved" in tools.execute(write)
    assert "note.md" in tools.execute(read)
    assert "Duplicate" in tools.execute(write)
    assert "exhausted" in tools.execute(read)
    assert tools.blocked == 3 and tools.remaining == 0


def test_recovery_discards_partial_writes_and_stops_expanding(tmp_path: Path):
    from minikwe.agent import KnowledgeAgent

    ws = Workspace(tmp_path, tmp_path / "out")
    model = ToolModel(Router(), ws.tools, 4096, "recover")
    agent = KnowledgeAgent(
        model, ScopedTools(ws.tools, ws.execute), system_template="test", instance_template="{{ task }}"
    )
    cut = {"content": "partial", "extra": {"usage": {"finish": "length"}}}
    assert agent.execute_actions(cut)[0]["role"] == "user" and model.limit == 8192
    partial = {
        "id": "t",
        "function": {"name": "write", "arguments": json.dumps({"name": "draft.txt", "content": "part"})},
    }
    assert "Nothing executed" in agent.execute_actions(dict(cut, tool_calls=[partial]))[0]["content"]
    assert ws.artifacts() == {}
    assert agent.execute_actions(cut)[0]["extra"]["exit_status"] == "Truncated" and model.limit == 8192
