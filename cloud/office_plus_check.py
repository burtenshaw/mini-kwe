"""Exercise aliases and rejected writes against actual pilot inputs with the trial archive."""

import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from office_plus_report import ROOT, runtime


def check(index: int) -> Counter:
    from minikwe.jobbench import _manifest, _select, _stage
    from minikwe.office import workspace_for

    counts = Counter()
    with TemporaryDirectory() as work:
        source = Path(work) / "in"
        _stage(_select(_manifest(), "easy", index), source)
        ws = workspace_for("tablesplus", source, Path(work) / "out")
        for key, entry in ws.tables.items():
            direct = ws.execute("schema", dict(table=key, offset=0))
            assert json.loads(direct.partition("\n")[0])["table"] == key
            assert direct == ws.execute("schema", dict(table=entry["source"], offset=0))
            counts["resolved_sources"] += 1
            error = ws.execute("query", dict(sql=f"SELECT missing_field_for_check FROM {key}"))
            assert "no such column" in error and "Check schema" in error
            counts["column_hints"] += 1
            if entry["rows"] > 10_000:
                result = ws.execute("export", dict(name="test.csv", queries={"Data": f"SELECT * FROM {key}"}))
                assert result.startswith("Result too large. Nothing saved.") and not ws.artifacts()
                counts["oversize_hints"] += 1
        for file in ws.files:
            matches = [k for k, t in ws.tables.items() if t["source"].split("/")[0] == file]
            if matches:
                response = ws.execute("schema", dict(table=file, offset=0))
                if len(matches) == 1:
                    assert json.loads(response.partition("\n")[0])["table"] == matches[0]
                    counts["resolved_files"] += 1
                else:
                    assert "Multiple sheets" in response
                    counts["disambiguated_workbooks"] += 1
    return counts


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    runtime(config["trial_revision"])
    (ROOT / config["output"]).write_text(json.dumps({i: check(i) for i in config["pilot"]}, indent=2) + "\n")
