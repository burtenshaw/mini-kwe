import json
from collections import Counter
from pathlib import Path

from workarena_plan import group, paired, splits

TASKS = json.loads(Path("results/workarena_runtime.json").read_bytes())["tasks"]


def test_splits_keep_seeds_apart_and_select_half_of_every_group():
    plan = splits(TASKS)
    assert plan == splits(list(reversed(TASKS)))
    assert {i["seed"] for i in plan["develop"]} == {0} and {i["seed"] for i in plan["select"]} == {1}
    assert Counter(i["task"] for i in plan["test"]) == dict.fromkeys(TASKS, 2)
    assert {i["seed"] for i in plan["test"]} == {2, 3}
    assert {i["task"] for i in plan["develop"]} <= set(plan["seen"]) == {i["task"] for i in plan["select"]}
    sizes, chosen = Counter(map(group, TASKS)), Counter(map(group, plan["seen"]))
    assert all(chosen[g] == (n + 1) // 2 for g, n in sizes.items())
    assert len(TASKS) == 31 and len(plan["seen"]) == 17


def test_paired_averages_seeds_within_a_type_before_resampling_types():
    rows = [
        dict(task=t, seed=s, policy=p, passed=ok)
        for t, s, p, ok in [
            ("a", 2, "kwe", True),
            ("a", 3, "kwe", True),
            ("a", 2, "shell", False),
            ("a", 3, "shell", True),
            ("b", 2, "kwe", False),
            ("b", 3, "kwe", False),
            ("b", 2, "shell", True),
            ("b", 3, "shell", False),
            ("c", 2, "kwe", True),
            ("c", 2, "shell", True),
            ("c", 3, "shell", True),
        ]
    ]
    report = paired(rows, "shell")
    assert (report["instances"], report["types"]) == (5, 3)
    kwe = report["policies"]["kwe"]
    assert (kwe["passed"], kwe["wins"], kwe["losses"]) == (3, 1, 1)
    assert kwe["difference"] == 0.0 and kwe["interval"][0] < 0 < kwe["interval"][1]
    seen = paired(rows, "shell", {"a"})["policies"]["kwe"]
    assert (seen["passed"], seen["difference"], seen["interval"]) == (2, 0.5, (0.5, 0.5))
