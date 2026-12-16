"""Measure the pilot deliverables and the evidence shown to the judge without exporting their content."""

import csv
import json
import sys

from office_keep_report import ROOT, digest
from office_plus_report import runtime
from tool_metrics import read


def measure(row: dict) -> dict:
    from openpyxl import load_workbook

    from minikwe.jobbench import _evidence
    from minikwe.office import artifact_text, invalid_package

    folder = ROOT / row["batch"] / "office" / row["policy"] / str(row["index"])
    details = json.loads((folder / "result.json").read_bytes())["details"]
    files, sizes = {}, []
    for path in sorted((folder / "files").glob("*")):
        files[path.name] = artifact_text(path)
        if path.suffix.lower() == ".csv":
            with path.open(encoding="utf-8-sig", newline="") as stream:
                sizes.append(max(0, sum(1 for _ in csv.reader(stream)) - 1))
        if path.suffix.lower() == ".xlsx" and not invalid_package(path):
            book = load_workbook(path, read_only=True, data_only=True)
            sizes.extend(max(0, sum(1 for _ in sheet.values) - 1) for sheet in book)
            book.close()
    evidence, truncated = _evidence(files)
    if (
        details["artifact_chars"] != {name: len(text) for name, text in files.items()}
        or details["truncated"] != truncated
    ):
        raise ValueError(f"Different artifacts or evidence truncation for {folder}")
    return dict(
        batch=row["batch"],
        index=row["index"],
        policy=row["policy"],
        files=len(files),
        extracted_characters=sum(map(len, files.values())),
        evidence_with_headers=len(evidence),
        truncated=len(truncated),
        rows_after_first_per_sheet_or_csv=sizes,
    )


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    runtime(config["plan"]["trial_revision"])
    csv.field_size_limit(4_000_000)
    rows = []
    for batch, expected in config["exports"].items():
        sample = read(ROOT, batch)
        if digest(sample) != expected or any(r["index"] not in config["plan"]["pilot"] for r in sample):
            raise ValueError("Unexpected pilot inputs")
        rows.extend(measure(r) for r in sample)
    (ROOT / config["output"]).write_text(json.dumps(rows, indent=2) + "\n")
