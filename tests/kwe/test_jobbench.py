from pathlib import Path

import pytest

from minikwe.jobbench import _evidence, _parse, _save, _score, _select


def test_weighted_all_criteria_scoring():
    rubrics = [
        {"weight": 10, "criterion": ["total", "tax"]},
        {"weight": 8, "criterion": ["recipient", "date"]},
    ]
    verdicts = _parse(
        """```json
        {"R2C1":[true,"To CFO"], "R1C1":[true,"Sum 90"],
         "R1C2":[false,"No tax line"], "R2C2":[true,"May 5"]}
        ```""",
        ["R1C1", "R1C2", "R2C1", "R2C2"],
    )
    result = _score(rubrics, verdicts)
    assert result["score"] == 0.4444
    assert not result["passed"]
    assert [r["passed"] for r in result["details"]["rubrics"]] == [False, True]
    assert result["details"]["total_score"] == 8
    assert result["details"]["max_score"] == 18


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        ('{"R1C1":["false","unseen"]}', "binary verdict"),
        ('{"R1C1":[1,"yes"]}', "binary verdict"),
        ('{"R1C1":[true,""]}', "explanation"),
        ('{"R1C1":[false,"missing"],"R1C1":[true,"override"]}', "Duplicate"),
        ('{"R1C2":[true,"wrong criterion"]}', "every criterion"),
        ("{}", "every criterion"),
    ],
)
def test_invalid_judgements_are_not_scores(reply: str, error: str):
    with pytest.raises(ValueError, match=error):
        _parse(reply, ["R1C1"])


def test_judge_budget_keeps_small_files_and_ends_of_large_tables():
    files, truncated = _evidence(
        {"a.csv": "Id,Amount\n" + "1,23\n" * 50_000 + "Total,1150000", "memo.txt": "See ledger."}
    )
    assert len(files) <= 80_000
    assert truncated == ["a.csv"]
    assert "See ledger." in files and "Id,Amount" in files and "Total,1150000" in files


def test_task_order_and_split_are_stable():
    files = [f"dataset_easy/o{i:02}/task1/task_folder/TASK_INSTRUCTIONS.txt" for i in reversed(range(63))]
    files += ["dataset/o01/task1/task_folder/TASK_INSTRUCTIONS.txt", "dataset_easy/o01/task1/RUBRICS.json"]
    assert _select(files, "easy", 1) == "dataset_easy/o01/task1"
    with pytest.raises(IndexError):
        _select(files, "easy", -1)
    with pytest.raises(ValueError, match="Incomplete"):
        _select(files, "main", 0)


def test_artifact_export_preserves_originals_and_rejects_reuse(tmp_path: Path):
    outputs = tmp_path / "outputs"
    destination = tmp_path / "bucket"
    (outputs / "tables").mkdir(parents=True)
    (outputs / "tables" / "data.csv").write_bytes(b"label,value\r\nA,7\r\n")
    _save(outputs, destination)
    (outputs / "tables" / "data.csv").write_text("revised")
    with pytest.raises(ValueError, match="empty artifact"):
        _save(outputs, destination)
    assert (destination / "tables" / "data.csv").read_bytes() == b"label,value\r\nA,7\r\n"
