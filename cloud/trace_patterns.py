"""Private workflow diagnostics. Keep record identifiers, content and tool arguments off the export."""

import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse


def inspect(folder: Path) -> dict:
    trajectory = json.loads((folder / "trace.json").read_bytes())
    outcome = json.loads((folder / "result.json").read_bytes())
    labels = []
    calls = []
    for m in trajectory["messages"]:
        for call in m.get("tool_calls", []):
            function = call["function"]
            try:
                args = json.loads(function["arguments"])
            except ValueError:
                continue
            method = args.get("method", "GET").upper()
            label = (
                function["name"]
                if function["name"] != "api_fetch"
                else method + " " + str(urlparse(args.get("url", "")).hostname)
            )
            calls.append(json.dumps(function, sort_keys=True))
            labels.append(label)
    top, n = Counter(calls).most_common(1)[0] if calls else (None, 0)
    return dict(
        index=outcome["index"],
        policy=outcome["policy"],
        task=outcome["task_id"],
        score=outcome["score"],
        status=outcome["status"],
        most_repeated=labels[calls.index(top)] if calls else None,
        frequency=n,
        reads=sum(label.startswith("GET ") for label in labels),
        searches=labels.count("api_search"),
        writes=sum(label.startswith(("POST ", "PUT ", "PATCH ", "DELETE ")) for label in labels),
    )


if __name__ == "__main__":
    root = Path("/out")
    records = [inspect(f.parent) for f in sorted((root / "testautomation").glob("automation/*/*/result.json"))]
    assert len(records) == 48
    (root / "patterns.json").write_text(json.dumps(records, indent=2))
