"""Use the published WebArena-Verified dataset and evaluator outside the policy process."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from webarena_verified import WebArenaVerified
from webarena_verified.types.config import WebArenaVerifiedConfig

DATA = Path("/tmp/evaluator/webarena_verified/assets/dataset")
FULL = "webarena-verified"
HARD = "subsets/webarena-verified-hard"
SITES = ("shopping_admin", "shopping", "reddit", "gitlab")


def load(name: str) -> dict | list:
    data = (DATA / f"{name}.json").read_bytes()
    assert (
        hashlib.sha256(data).hexdigest()
        == {
            FULL: "d65275660814663375028e9017e1f929e3c38321041b125795e2713b52243d30",
            HARD: "3b0a4df231bb5a0c642215e521c3fa97701a384f52a734dc2db8f617ad0591a7",
        }[name]
    )
    return json.loads(data)


def order(task: dict) -> bytes:
    return hashlib.sha256(f"kwe-arena-1-{task['id']}".encode()).digest()


def split() -> dict:
    hard = set(load(HARD)["task_ids"])
    tasks = load(FULL)
    assert len(tasks) == 812 and len(hard) == 258
    result = {}
    for site in SITES:
        items = []
        for t in tasks:
            if t["sites"] != [site]:
                continue
            (response,) = [e for e in t["eval"] if e["evaluator"] == "AgentResponseEvaluator"]
            items.append(
                dict(
                    id=t["task_id"],
                    site=site,
                    template=t["intent_template_id"],
                    kind=response["expected"]["task_type"],
                    starts=len(t["start_urls"]),
                    network=any(e["evaluator"] == "NetworkEventEvaluator" for e in t["eval"]),
                )
            )
        test = [t for t in items if t["id"] in hard]
        pool = sorted((t for t in items if t["id"] not in hard and t["starts"] == 1), key=order)
        splits = dict(hard=test, baseline=[], develop=[], select=[])
        previous = Counter()
        for name, size in (("baseline", 6), ("develop", 12), ("select", 16)):
            count = Counter()
            for _ in range(size):
                t = min(pool, key=lambda x: (count[x["kind"]], previous[x["template"]]))
                pool.remove(t)
                count[t["kind"]] += 1
                previous[t["template"]] += 1
                splits[name].append(t)
        result[site] = splits
    return result


def task(task_id: int) -> dict:
    (item,) = [t for t in load(FULL) if t["task_id"] == task_id]
    (site,) = item["sites"]
    assert site in SITES
    return dict(id=task_id, site=site, start=item["start_urls"], goal=item["intent"])


def grade(task_id: int, base: str) -> dict:
    site = task(task_id)["site"]
    configs = {f"__{site.upper()}__": {"urls": [base]}}
    api = WebArenaVerified(config=WebArenaVerifiedConfig(environments=configs))
    outcome = api.evaluate_task(
        task_id=task_id,
        agent_response=json.loads(Path("reply.json").read_bytes()),
        network_trace=Path("browser.har"),
    )
    return dict(
        passed=outcome.score == 1,
        status=outcome.status,
        checks=[
            dict(
                evaluator=item.evaluator_name,
                status=item.status,
                score=item.score,
                assertions=[(x.assertion_name, x.status) for x in item.assertions or ()],
            )
            for item in outcome.evaluators_results
        ],
        version=outcome.webarena_verified_version,
        evaluator=outcome.webarena_verified_evaluator_checksum,
        dataset=outcome.webarena_verified_data_checksum,
    )


if __name__ == "__main__":
    command, dest, *args = sys.argv[1:]
    if command == "split":
        data = split()
    elif command == "task":
        data = task(int(args[0]))
    else:
        assert command == "grade"
        data = grade(int(args[0]), args[1])
    Path(dest).write_text(json.dumps(data, indent=2) + "\n")
