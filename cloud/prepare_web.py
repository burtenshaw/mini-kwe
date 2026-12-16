"""Stage distinct first actions from Mind2Web on a private HF volume."""

import json
import random
import zipfile
from pathlib import Path
from urllib.request import urlretrieve

revision = "17ece8eb89862368edc0cc806acee6fca5163474"
base = f"https://huggingface.co/datasets/osunlp/Mind2Web/resolve/{revision}/"
out = Path("/out/web")
out.mkdir(exist_ok=True)


def stage(task: dict, index: int) -> None:
    step = task["actions"][0]
    row = {k: task[k] for k in ("annotation_id", "website", "confirmed_task")}
    row.update({k: step[k] for k in ("cleaned_html", "pos_candidates", "neg_candidates", "operation")})
    (out / f"{index}.json").write_text(json.dumps(row))


urlretrieve(base + "data/train/train_0.json", "train.json")
for i, task in enumerate(json.loads(Path("train.json").read_bytes())[:30]):
    stage(task, i)
    if i == 0:
        print(task["actions"][0]["cleaned_html"][:250], flush=True)
urlretrieve(base + "test.zip", "test.zip")
with zipfile.ZipFile("test.zip") as archive:
    archive.setpassword(b"mind2web")  # Public extraction instructions in OSU's README
    names = sorted(n for n in archive.namelist() if n.startswith("test_domain/") and n.endswith(".json"))
    print(names, flush=True)
    total = 0
    for j, name in enumerate(names):
        rows = json.loads(archive.read(name))
        random.Random(42 + j).shuffle(rows)
        for i, task in enumerate(rows):
            stage(task, 100 + i * len(names) + j)
            total += 1
        print(total, flush=True)
    assert total >= 100
