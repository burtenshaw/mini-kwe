"""Draw disjoint Mind2Web development and confirmation sets from the pinned test archive."""

import gzip
import json
import random
import shutil
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlretrieve

REVISION = "17ece8eb89862368edc0cc806acee6fca5163474"
ROOT = Path("/out")


def annotation(path: Path) -> str:
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)["annotation_id"]


def stage(training: str = "") -> None:
    cohorts = [("web", range(100, 200)), ("replay", range(50))]
    if training:
        if not training.isalnum():
            raise ValueError("Invalid training run")
        cohorts += [
            ("web", range(30)),
            ("web", range(10000, 10100)),
            ("replay", range(9000, 9016)),
            ("replay", range(10000, 10050)),
        ]
    paths = [
        ROOT / suite / (f"{i}.json" if suite == "web" else f"{i}.json.gz")
        for suite, indices in cohorts
        for i in indices
    ]
    with ThreadPoolExecutor(12) as pool:
        seen = set(pool.map(annotation, paths))
    if len(seen) != len(paths):
        raise ValueError("Duplicate prior task")
    print("Prior tasks", len(seen), flush=True)
    urlretrieve(f"https://huggingface.co/datasets/osunlp/Mind2Web/resolve/{REVISION}/test.zip", "test.zip")
    targets = (
        [("replay", i) for i in range(9000, 9016)]
        + [("web", i) for i in range(10000, 10100)]
        + [("replay", i) for i in range(10000, 10050)]
    )
    rng = random.Random(20261217)
    if training:
        ids = set(json.loads((ROOT / training / "training_ids.json").read_bytes()))
        if len(seen) != 346 or ids & seen:
            raise ValueError("Development, evaluation or training overlap")
        seen.update(ids)
        targets = [("replay", i) for i in range(11000, 11100)]
        rng = random.Random(20261218)
    with zipfile.ZipFile("test.zip") as archive, TemporaryDirectory() as cache:
        archive.setpassword(b"mind2web")
        names = sorted(n for n in archive.namelist() if n.startswith("test_domain/") and n.endswith(".json"))
        available = []
        for i, name in enumerate(names):
            raw = (
                subprocess.check_output(["unzip", "-p", "-P", "mind2web", "test.zip", name])
                if shutil.which("unzip")
                else archive.read(name)
            )
            (Path(cache) / str(i)).write_bytes(raw)
            tasks = json.loads(raw)
            available.extend((name, i) for i, t in enumerate(tasks) if t["annotation_id"] not in seen)
        print("Unused tasks", len(available), flush=True)
        chosen = list(zip(rng.sample(available, len(targets)), targets, strict=True))
        for shard, name in enumerate(names):
            tasks = json.loads((Path(cache) / str(shard)).read_bytes())
            for (file, i), (suite, index) in chosen:
                if file != name:
                    continue
                task = tasks[i]
                if task["annotation_id"] in seen:
                    raise ValueError("Task reuse")
                seen.add(task["annotation_id"])
                item = {k: task[k] for k in ("annotation_id", "website", "confirmed_task")}
                actions = [
                    {k: step[k] for k in ("cleaned_html", "pos_candidates", "neg_candidates", "operation")}
                    for step in task["actions"]
                ]
                if suite == "web":
                    data = json.dumps(item | actions[0]).encode()
                    path = ROOT / suite / f"{index}.json"
                else:
                    data = gzip.compress(
                        json.dumps(dict(item, actions=actions, action_reprs=task["action_reprs"])).encode(), mtime=0
                    )
                    path = ROOT / suite / f"{index}.json.gz"
                if path.exists() and path.read_bytes() != data:
                    raise ValueError("Conflicting staged task")
                if not path.exists():
                    path.write_bytes(data)
        print("Distinct old and new tasks", len(seen))


if __name__ == "__main__":
    stage(*sys.argv[1:])
