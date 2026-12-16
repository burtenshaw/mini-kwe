"""Extract training-only page features on independent HF workers and fit a compact tree ensemble."""

import gzip
import json
import random
import sys
from pathlib import Path
from urllib.request import urlretrieve

from minikwe.navigation import Page
from minikwe.ranking import features

REVISION = "17ece8eb89862368edc0cc806acee6fca5163474"
SHARDS = range(1, 11)


def extract(shard: int, root: Path) -> None:
    if shard not in SHARDS:
        raise ValueError("Exclude train_0 and all evaluation files")
    urlretrieve(
        f"https://huggingface.co/datasets/osunlp/Mind2Web/resolve/{REVISION}/data/train/train_{shard}.json",
        "train.json",
    )
    rng = random.Random(42 + shard)
    rows, tasks = [], []
    for task in json.loads(Path("train.json").read_bytes()):
        tasks.append(task["annotation_id"])
        for i, step in enumerate(task["actions"]):
            gold = {str(c["backend_node_id"]) for c in step["pos_candidates"]}
            if not gold:
                continue
            ids = gold | {str(c["backend_node_id"]) for c in step["neg_candidates"]}
            page = Page(step["cleaned_html"], ids)
            if not gold.intersection(page.nodes):
                continue
            ranked = page.rank(task["confirmed_task"], preview=True)
            selected = gold | set(ranked[:45]) | set(rng.sample(ranked, min(len(ranked), 45)))
            for key, row in features(page, task["confirmed_task"], task["action_reprs"][:i]):
                if key in selected:
                    rows.append([int(key in gold), *map(float, row)])
    print(shard, len(tasks), len(rows), sum(r[0] for r in rows), flush=True)
    (root / f"{shard}.json.gz").write_bytes(
        gzip.compress(json.dumps(dict(rows=rows, tasks=tasks)).encode(), compresslevel=2, mtime=0)
    )


def fit(root: Path) -> None:
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier

    pieces = []
    ids = set()
    for i in SHARDS:
        block = json.loads(gzip.decompress((root / f"{i}.json.gz").read_bytes()))
        if ids.intersection(block["tasks"]):
            raise ValueError("Duplicate training tasks")
        ids.update(block["tasks"])
        pieces.append(np.asarray(block["rows"], dtype=np.float32))
    data = np.concatenate(pieces)
    model = HistGradientBoostingClassifier(
        max_iter=100,
        max_leaf_nodes=15,
        min_samples_leaf=40,
        learning_rate=0.1,
        l2_regularization=1.5,
        random_state=42,
        early_stopping=False,
    )
    model.fit(data[:, 1:], data[:, 0])
    trees = []
    for step in model._predictors:
        trees.append(
            [
                [float(n["value"])]
                if n["is_leaf"]
                else [int(n["feature_idx"]), float(n["num_threshold"]), int(n["left"]), int(n["right"])]
                for n in step[0].nodes
            ]
        )
    from minikwe.ranking import score

    subset = data[:200, 1:]
    portable = [score(row, trees) for row in subset]
    if not np.allclose(model.decision_function(subset), np.asarray(portable) + model._baseline_prediction.item()):
        raise ValueError("Invalid portable tree export")
    print("training tasks, rows, positive examples", len(ids), len(data), int(data[:, 0].sum()))
    result = dict(
        revision=REVISION,
        shards=list(SHARDS),
        tasks=len(ids),
        examples=len(data),
        positives=int(data[:, 0].sum()),
        trees=trees,
    )
    (root / "ranker.json").write_text(json.dumps(result, separators=(",", ":")) + "\n")
    (root / "training_ids.json").write_text(json.dumps(sorted(ids)))


if __name__ == "__main__":
    folder = Path("/out") / sys.argv[1]
    folder.mkdir(exist_ok=True)
    if sys.argv[2] == "fit":
        fit(folder)
    else:
        extract(int(sys.argv[2]), folder)
