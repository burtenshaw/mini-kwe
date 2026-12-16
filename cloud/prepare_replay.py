"""Stage the next five cross-domain tasks per shard, with no first-action sample overlap."""

import gzip
import json
import os
import random
import zipfile
from pathlib import Path
from urllib.request import urlretrieve

revision = "17ece8eb89862368edc0cc806acee6fca5163474"
base = f"https://huggingface.co/datasets/osunlp/Mind2Web/resolve/{revision}/"
out = Path("/out/replay")
out.mkdir(exist_ok=True)
urlretrieve(base + "test.zip", "test.zip")
with zipfile.ZipFile("test.zip") as archive:
    archive.setpassword(b"mind2web")
    names = sorted(n for n in archive.namelist() if n.startswith("test_domain/") and n.endswith(".json"))
    assert len(names) == 10
    for j, name in enumerate(names):
        if os.environ.get("FILL_ONLY") and j != 0:
            continue
        rows = json.loads(archive.read(name))
        random.Random(42 + j).shuffle(rows)
        samples = [] if os.environ.get("FILL_ONLY") else [(i * 10 + j, t) for i, t in enumerate(rows[10:15])]
        if j == 0:
            # The last shard has only 12 tasks. Use the next unused rows of shard 0.
            samples.extend(zip([29, 39, 49], rows[15:18], strict=True))
        for index, task in samples:
            sample = {k: task[k] for k in ("annotation_id", "website", "confirmed_task", "action_reprs")}
            sample["actions"] = [
                {k: step[k] for k in ("cleaned_html", "pos_candidates", "neg_candidates", "operation")}
                for step in task["actions"]
            ]
            (out / f"{index}.json.gz").write_bytes(gzip.compress(json.dumps(sample).encode()))
        print(j, flush=True)
