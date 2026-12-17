"""Audit closed-loop histories without exporting prompts, screenshots, field values or page text."""

import gzip
import hashlib
import json
import random
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from analysis import paired

ROOT = Path("/out/browser")
SETTINGS = (
    ("wob",),
    ("desk",),
    ("accepted", "dropped"),
    ("synced", "reverted"),
    ("draft", "commit"),
    ("vanillajs", "jquery"),
)


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def screen_id(view: dict) -> str:
    return digest([view["body"], view["items"]])


def audit(path: Path) -> dict:
    archive = path.read_bytes()
    row = json.loads(gzip.decompress(archive))
    steps, usage, limits = row["steps"], row["usage"], row["limits"]
    assert row["model"] == "Qwen/Qwen4-35B-A3B:deepinfra"
    keep = row["policy"].endswith("keep")
    shell = row["policy"].removesuffix("keep") == "upstream"
    assert limits == dict(actions=24, calls=32, per_decision=8, seconds=1200, cost=0.25, tokens=16384 if keep else 4096)
    assert (steps or shell) and len(steps) <= limits["actions"] and 0 < len(usage) <= limits["calls"]
    assert sum(u["cost"] for u in usage[:-1]) < limits["cost"]
    assert all(
        u["role"] == "agent"
        and u["model"].lower() == row["model"].split(":")[0].lower()
        and u["limit"] == limits["tokens"]
        and u["effort"] == "low"
        for u in usage
    )
    assert path.parts[-4:-1] == (row["batch"], row["policy"], row["key"])
    first = row.get("initial_screen") or steps[0]["before"]
    seen = set()
    states = {screen_id(first)}
    counts = Counter()
    operations = []
    proof = False
    calls = 0
    if shell:
        assert row["case"]["suite"] in ("vanillajs", "jquery") or row["driver_mode"] in ("pointer", "visual", "focus")
        if row.get("driver_mode"):
            assert all(1 <= s["call"] <= len(usage) for s in steps)
            assert all(a["call"] <= b["call"] for a, b in zip(steps, steps[1:]))
        assert (steps[0]["before"] if steps else row["final"]) == row["initial_controls"]
        messages = row["shell"]["messages"]
        assert row["goal"] in messages[1]["content"] and row["initial_controls"]["body"] in messages[1]["content"]
        assert not any("reasoning" in m for m in messages)
        recorded = [m["extra"]["usage"] for m in messages if m["role"] == "assistant"]
        assert all(record in usage for record in recorded)
        calls = len(usage)
        counts["cutoff"] = sum(u["finish"] == "length" for u in usage)
        counts["shell_turns"] = len(recorded)
    for i, step in enumerate(steps):
        before, action, result = step["before"], step["action"], step["outcome"]
        after = steps[i + 1]["before"] if i + 1 < len(steps) else row["final"]
        assert step["after"] == screen_id(after)
        model_messages = []
        if not shell:
            model_messages = step["decision"]["messages"]
            n = sum(m["role"] == "assistant" for m in model_messages)
            assert 0 < n <= limits["per_decision"]
            messages = [m for m in model_messages if m["role"] == "assistant"]
            assert [m["extra"]["usage"] for m in messages] == usage[calls : calls + n]
            calls += n
            for message in messages:
                record = message["extra"]["usage"]
                if record["finish"] == "length":
                    counts["cutoff"] += 1
                    counts["without_tool"] += not message.get("tool_calls")
                    details = record.get("completion_tokens_details") or {}
                    counts["reasoning_only"] += details.get("reasoning_tokens") == record["completion_tokens"]
            prompt = model_messages[1]["content"]
            assert row["goal"] in prompt and before["body"] in prompt
        if i:
            assert steps[i - 1]["after"] == screen_id(before)
        if "from" in action and action.get("op") == "TYPE":
            counts["copy"] += 1
        op = action.get("op")
        if op not in (
            "CLICK",
            "TYPE",
            "SELECT",
            "DONE",
            "HOVER",
            "ADJUST",
            "SCROLL",
            "DRAG",
            "DBLCLICK",
            "KEY",
            "HIGHLIGHT",
            "MOVE",
            "PREVIEW",
        ):
            op = "invalid"
        item = next((t for t in before["items"] if t["ref"] == str(action.get("id"))), {})
        target = item.get("type") or item.get("tag", "")
        key = digest([screen_id(before), op, action.get("id"), action.get("value") if op != "CLICK" else ""])
        if result == "finished":
            assert op == "DONE" and i == len(steps) - 1
            counts["claim"] += 1
            quote = " ".join(str(action.get("value", "")).split())
            proof = len(quote) >= 4 and quote in " ".join(before["body"].split())
            assert row["policy"] not in ("resolve", "readback") or proof
        else:
            if result.startswith("unverified DONE"):
                counts["unverified"] += 1
            if result == "invalid native field format":
                counts["format"] += 1
            if result == "control obscured or stale":
                counts["obscured"] += 1
            if result.startswith("target changed on hover"):
                counts["moved"] += 1
            if result.startswith("Filtered list."):
                counts["filtered_preview"] += 1
            if result.startswith("Check the removal plan."):
                counts["remaining_preview"] += 1
            counts["blocked"] += result not in ("executed", "no visible change") and not result.startswith(
                "Removal preview only."
            )
            if op == "PREVIEW":
                counts["previews"] += 1
            if result.startswith(("Outside the removal preview.", "Group removal blocked.")):
                counts["scope_rejections"] += 1
            if result.startswith(("row check failed", "row changed.")):
                counts["row_rejections"] += 1
            counts["unchanged"] += result == "no visible change"
            counts["repeats"] += key in seen
            counts["cycles"] += step["after"] in states and step["after"] != screen_id(before)
            counts["inspections"] += sum(m["role"] == "tool" for m in model_messages)
            seen.add(key)
            states.add(step["after"])
        operations.append(
            f"{op}/{target}"
            + (
                ""
                if result in ("executed", "finished") or result.startswith("Removal preview only.")
                else "!"
                if result == "no visible change"
                else "?"
            )
        )
    assert calls == len(usage)
    if "context_turns" in usage[0]:
        assert not any("reasoning" in m for step in steps for m in step["decision"]["messages"])
        turns = 2 if row["policy"].removesuffix("keep") == "brief" else 6
        assert all(0 <= u["context_turns"] <= min(i, turns) for i, u in enumerate(usage))
        counts["with_context"] = sum(bool(u["context_turns"]) for u in usage)
        counts["with_reasoning"] = sum(bool(u["reasoning_characters"]) for u in usage)
        counts["reasoning_characters"] = sum(u["reasoning_characters"] for u in usage)
        assert row["policy"] not in ("dialog", "conversation") or not counts["with_reasoning"]
    if keep:
        assert all(u["keep"] and u["sampling"] == dict(temperature=1.0, top_p=0.95, top_k=20) for u in usage)
        assert usage[0]["prior_chars"] == 0
        assert all(u["prior_chars"] == u["reasoning_characters"] for u in usage)
        counts["profile_calls"] = len(usage)
        counts["with_reasoning"] = sum(bool(u["prior_chars"]) for u in usage)
        counts["reasoning_characters"] = sum(u["prior_chars"] for u in usage)
    verdict = row["verdict"]
    if row["case"]["suite"] != "wob":
        assert verdict["passed"] == all(verdict["checks"].values())
        if verdict["passed"]:
            draft = row["case"]["suite"] == "draft"
            assert (row["backend"] == row["initial_backend"]) == draft
            assert (verdict["changed"] == 0) == draft and not verdict["collateral"]
            if draft:
                assert "post" not in row["events"]
        assert verdict.get("conflict_injected", False) == ("conflict" in row["events"])
        if row["case"]["suite"] in ("synced", "reverted"):
            assert ("defaulted" in row["events"]) == ("pending" in row["events"] and row["case"]["suite"] == "reverted")
        if row["case"]["suite"] in ("steady", "imported"):
            assert row["events"].count("import") <= 1
            if "restored" in row["events"]:
                assert row["case"]["suite"] == "imported" and "import" in row["events"]
            if verdict["passed"]:
                assert "import" in row["events"]
    else:
        assert verdict["passed"] == (verdict["terminal"] and verdict["raw_reward"] == 1)
    return dict(
        **{
            k: row[k]
            for k in ("batch", "split", "policy", "revision", "runtime", "chromium", "key", "status", "events")
        },
        **row["case"],
        **verdict,
        fixture=digest([row["goal"], screen_id(first), row["initial_backend"]]),
        final=screen_id(row["final"]),
        sha256=hashlib.sha256(archive).hexdigest(),
        calls=calls,
        tokens=sum(u["total_tokens"] for u in usage),
        cost=sum(u["cost"] for u in usage),
        operations=operations,
        quoted=proof,
        model_seconds=round(sum(u["seconds"] for u in usage), 3),
        unique_states=len(states),
        counts=dict(counts),
    )


def traces(batch: str) -> list[dict]:
    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(audit, sorted((ROOT / batch).glob("*/*/trajectory.json.gz"))))


def form_matches(goal: str, items: list[dict]) -> bool:
    """MiniWoB++ checks that a radio is selected but omits its requested position."""
    radio, number, field = re.fullmatch(
        r'Check the ([123])(?:st|nd|rd) radio button and enter the number "(-?\d+)" into the ([123])(?:st|nd|rd) textbox\.',
        goal,
    ).groups()
    buttons = [i["checked"] == "true" for i in items if i["type"] == "radio"]
    values = [i["value"] for i in items if i["type"] == "text"]
    return buttons == [str(i) == radio for i in range(1, 4)] and values == [
        number if str(i) == field else "" for i in range(1, 4)
    ]


def audited_trial(row: dict) -> dict:
    archive = (ROOT / row["batch"] / row["policy"] / row["key"] / "trajectory.json.gz").read_bytes()
    assert hashlib.sha256(archive).hexdigest() == row["sha256"]
    trial = json.loads(gzip.decompress(archive))
    assert trial["verdict"]["passed"] == row["passed"]
    return trial


def form_audit(row: dict) -> dict:
    trial = audited_trial(row)
    return dict(
        sha256=row["sha256"],
        policy=row["policy"],
        passed=row["passed"],
        matches=form_matches(trial["goal"], trial["final"]["items"]),
        submitted=row["terminal"],
    )


def calendar_matches(goal: str, body: str) -> bool:
    amount, units, earliest, latest = re.fullmatch(
        r'Create a ([\d.]+) (mins|hours?) event named ".+", between (\d+[AP]M) and (\d+[AP]M)\.', goal
    ).groups()
    interval = re.search(r"(\d+(?::30)?[ap]m)\s+to\s+(\d+(?::30)?[ap]m)", body)
    if not interval:
        return False

    def minutes(label: str) -> int:
        hour, _, half = label[:-2].partition(":")
        return (int(hour) % 12 + 12 * (label[-2].lower() == "p")) * 60 + int(half or 0)

    start, end = map(minutes, interval.groups())
    return (
        minutes(earliest) <= start
        and end <= minutes(latest)
        and end - start == float(amount) * (1 if units == "mins" else 60)
    )


def calendar_audit(row: dict) -> dict:
    trial = audited_trial(row)
    return dict(
        sha256=row["sha256"],
        policy=row["policy"],
        passed=row["passed"],
        matches=bool(trial["steps"]) and calendar_matches(trial["goal"], trial["steps"][-1]["before"]["body"]),
    )


def suggestion_audit(row: dict, choices: set[str]) -> dict:
    trial = audited_trial(row)
    (field,) = [item for item in trial["final"]["items"] if item["type"] == "text"]
    return dict(sha256=row["sha256"], policy=row["policy"], passed=row["passed"], listed=field["value"] in choices)


def summarize(rows: list[dict]) -> dict:
    return dict(
        trials=len(rows),
        completed=sum(r["passed"] for r in rows),
        rate=mean(r["passed"] for r in rows),
        statuses=dict(Counter(r["status"] for r in rows)),
        calls=sum(r["calls"] for r in rows),
        tokens=sum(r["tokens"] for r in rows),
        cost=sum(r["cost"] for r in rows),
        decisions=sum(len(r["operations"]) for r in rows),
        actions=sum(len(r["operations"]) - r["counts"].get("claim", 0) for r in rows),
        counts=dict(sum((Counter(r["counts"]) for r in rows), Counter())),
        cutoff_tasks=sum(bool(r["counts"].get("cutoff")) for r in rows),
        quoted=sum(r.get("quoted", False) for r in rows),
        confirmed=sum(r.get("quoted", False) and r["passed"] for r in rows),
        model_seconds=round(sum(r.get("model_seconds", 0) for r in rows), 3),
        false_done=sum(r["status"] == "done" and not r["passed"] for r in rows),
        collateral=sum(bool(r.get("collateral")) for r in rows),
        planned=sum(bool(r.get("conflict_planned")) for r in rows),
        conflicts=sum("conflict" in r["events"] for r in rows),
        recovered=sum("conflict" in r["events"] and r["passed"] for r in rows),
        **(
            dict(reviewed=sum("review" in r["events"] for r in rows))
            if any(r["suite"] in ("accepted", "dropped", "synced", "reverted") for r in rows)
            else {}
        ),
        **(
            dict(
                interrupted=sum("interruption" in r["events"] for r in rows),
                blind_retries=sum("blind_retry" in r["events"] for r in rows),
                reviewed_and_passed=sum("review" in r["events"] and r["passed"] for r in rows),
            )
            if any(r["suite"] in ("accepted", "dropped") for r in rows)
            else {}
        ),
        **(
            dict(
                provisional=sum("pending" in r["events"] for r in rows),
                defaulted=sum("defaulted" in r["events"] for r in rows),
                repaired=sum("defaulted" in r["events"] and r["passed"] for r in rows),
            )
            if any(r["suite"] in ("synced", "reverted") for r in rows)
            else {}
        ),
    )


def check_cohort(groups: list[list[dict]], policies: list[str], catalog: dict, split: str) -> None:
    fixtures = {k: v for k, v in catalog["entries"].items() if v["split"] == split}
    assert fixtures and len(set(policies)) == len(policies)
    assert len({r["revision"] for g in groups for r in g}) == 1
    assert len({r["batch"] for g in groups for r in g}) == len(groups)
    assert len({r["sha256"] for g in groups for r in g}) == sum(map(len, groups))
    for group in groups:
        assert len({r["batch"] for r in group}) == 1
        assert len(group) == len(policies) * len(fixtures)
        assert {(r["key"], r["policy"]) for r in group} == {(k, p) for k in fixtures for p in policies}
        for row in group:
            assert all(row[k] == v for k, v in fixtures[row["key"]].items())
            assert all(row[k] == catalog[k] for k in ("runtime", "chromium"))


def select(groups: list[list[dict]], baseline: str, candidates: str, catalog: dict) -> dict:
    policies = [baseline, *candidates.split(",")]
    split = groups[0][0]["split"]
    assert split in (
        "dev",
        "recovery_dev",
        "mixed_dev",
        "sync_dev",
        "controls_dev",
        "widgets_dev",
        "intent_dev",
        "todo_dev",
        "pointer_dev",
        "cross_dev",
        "layout_dev",
        "records_dev",
        "fresh_dev",
        "scope_dev",
        "target_dev",
        "linked_dev",
        "filtered_dev",
    )
    check_cohort(groups, policies, catalog, split)
    scores = {}
    for policy in policies:
        rows = [r for g in groups for r in g if r["policy"] == policy]
        suites = {s: summarize([r for r in rows if r["suite"] == s]) for s in sorted({r["suite"] for r in rows})}
        rates = {k: v["rate"] for k, v in suites.items()}
        if split in ("mixed_dev", "cross_dev", "fresh_dev"):
            rates = {setting: mean(rates[s] for s in setting) for setting in SETTINGS if setting[0] in rates}
        scores[policy] = dict(
            completion=mean(rates.values()),
            blind_retries=sum(s.get("blind_retries", 0) for s in suites.values()),
            collateral=sum(s["collateral"] for s in suites.values()),
            false_done=sum(s["false_done"] for s in suites.values()),
            cost=sum(s["cost"] for s in suites.values()),
            suites=suites,
        )

    def rank(policy: str) -> tuple:
        s = scores[policy]
        return (-s["completion"], s["collateral"], s["false_done"], s["blind_retries"], s["cost"], policy)

    return dict(
        batches=[group[0]["batch"] for group in groups],
        revision=groups[0][0]["revision"],
        runtime=catalog["runtime"],
        catalog=digest(catalog),
        baseline=baseline,
        challenger=min(policies[1:], key=rank),
        split=split,
        best=min(policies, key=rank),
        scores=scores,
    )


def stratified(pairs: list[tuple[dict, dict]]) -> dict:
    """Weight each setting equally and resample requests with their repeats and both interruption outcomes."""
    settings = SETTINGS if any(a["suite"] == "jquery" for a, _ in pairs) else SETTINGS[:3]
    rates, deltas = [], []
    for suites in settings:
        cohort = [(a, b) for a, b in pairs if a["suite"] in suites]
        left, right = zip(*cohort, strict=True)
        rates.append([mean(r["passed"] for r in arm) for arm in (left, right)])
        by_request = {}
        for a, b in cohort:
            key = (a["family"], a["seed"]) if suites in SETTINGS[4:] else a["fixture"]
            by_request.setdefault(key, []).append(b["passed"] - a["passed"])
        assert len({len(v) for v in by_request.values()}) == 1
        deltas.append([mean(by_request[key]) for key in sorted(by_request)])
    rng = random.Random(20261216)
    samples = sorted(sum(sum(rng.choices(d, k=len(d))) / len(d) for d in deltas) / len(settings) for _ in range(10000))
    return dict(
        requests=sum(map(len, deltas)),
        baseline=mean(a for a, _ in rates),
        candidate=mean(b for _, b in rates),
        paired=dict(delta=mean(map(mean, deltas)), interval=[samples[249], samples[9749]]),
    )


def confirmation(selection: dict) -> tuple[str, list[str]]:
    split = selection.get("split", "dev").replace("dev", "test")
    policies = [selection["baseline"], selection["challenger"]]
    if split == "sync_test":
        policies.extend(p for p in ("dialog", "retain", "revisit") if p not in policies)
    elif split == "widgets_test":
        policies.extend(p for p in ("operator", "gestures", "conversation", "continuity") if p not in policies)
    elif split == "intent_test":
        policies.extend(p for p in ("gestures", "continuity") if p not in policies)
    elif split == "cross_test":
        policies.extend(["guide", "upstream"])
    elif split == "fresh_test":
        policies.extend(p for p in ("layoutkeep", "reviewkeep", "upstreamkeep") if p not in policies)
    elif split == "scope_test":
        policies.extend(p for p in ("tabularkeep", "scopekeep", "upstreamkeep") if p not in policies)
    elif split == "target_test":
        policies.extend(p for p in ("stablekeep", "geometrykeep", "upstreamkeep") if p not in policies)
    elif split == "linked_test":
        policies.extend(p for p in ("inspectkeep", "crosscheckkeep", "upstreamkeep") if p not in policies)
    elif split == "filtered_test":
        policies.extend(["tabularkeep", "upstreamkeep"])
    elif split == "pointer_test":
        policies.extend(p for p in ("point", "pointmemory") if p not in policies)
    elif split == "layout_test":
        policies.extend(p for p in ("layout", "spatial") if p not in policies)
    elif split == "records_test":
        policies.extend(p for p in ("rows", "guarded", "upstream") if p not in policies)
    elif split == "todo_test":
        policies.extend(["operator", "upstream"])
    elif split != "test":
        policies.append("guide")
    if split == "mixed_test" and "journal" not in policies:
        policies.append("journal")
    return split, policies


def compare(groups: list[list[dict]], baseline: str, candidate: str) -> dict:
    paired_rows = []
    for group in groups:
        arms = {
            p: sorted([r for r in group if r["policy"] == p], key=lambda r: r["key"]) for p in (baseline, candidate)
        }
        pairs = list(zip(arms[baseline], arms[candidate], strict=True))
        assert pairs and len({a["key"] for a, b in pairs}) == len(pairs)
        for a, b in pairs:
            assert all(
                a[k] == b[k]
                for k in ("key", "fixture", "suite", "runtime", "chromium", "split", "family", "seed", "transfer")
            )
        paired_rows.extend(pairs)
    result = {}
    for suite in sorted({a["suite"] for a, _ in paired_rows}):
        cohort = [(a, b) for a, b in paired_rows if a["suite"] == suite]
        stats = {}
        for tag in ["all", "transfer", "familiar", *sorted({a["family"] for a, b in cohort})]:
            sample = [
                (a, b) for a, b in cohort if tag in ("all", a["family"], "transfer" if a["transfer"] else "familiar")
            ]
            if not sample:
                continue
            left, right = zip(*sample, strict=True)
            keys = sorted({a["key"] for a in left})

            families = sorted({a["family"] for a in left})

            def average(rows: tuple[dict, ...], field: str, values: list[str]) -> list[dict]:
                return [dict(passed=mean(r["passed"] for r in rows if r[field] == k)) for k in values]

            assert len(sample) == len(keys) * len(groups)
            stats[tag] = dict(
                tasks=len(keys),
                baseline=summarize(list(left)),
                candidate=summarize(list(right)),
                paired=paired(average(left, "key", keys), average(right, "key", keys), "passed"),
                trials_won=sum(b["passed"] and not a["passed"] for a, b in sample),
                trials_lost=sum(a["passed"] and not b["passed"] for a, b in sample),
            )
            if len(families) > 1:
                stats[tag]["family_paired"] = paired(
                    average(left, "family", families), average(right, "family", families), "passed"
                )
        result[suite] = stats
    report = dict(baseline=baseline, candidate=candidate, repeats=len(groups), suites=result)
    if "jquery" in result and "wob" in result:
        report["stratified"] = stratified(paired_rows)
        report["settings"] = {
            suites[0]: compare([[r for r in g if r["suite"] in suites] for g in groups], baseline, candidate)["mean"]
            for suites in SETTINGS
            if len(suites) == 2
        }
        return report
    branches = {"synced", "reverted"} if "synced" in result else {"accepted", "dropped"}
    if "draft" in result:
        branches = {"draft", "commit"}
    if "jquery" in result:
        branches = {"vanillajs", "jquery"}
    if "steady" in result:
        branches = {"steady", "imported"}
    if branches & result.keys():

        def request_key(r: dict) -> str:
            return f"{r['family']}-{r['seed']}" if {"draft", "jquery"} & result.keys() else r["fixture"]

        twins = [a for a, _ in paired_rows if a["suite"] in branches]
        requests = sorted({request_key(a) for a in twins})
        assert len(requests) * 2 * len(groups) == len(twins)
        both, averages = [], []
        for arm in (baseline, candidate):
            outcomes, rates = [], []
            for fixture in requests:
                trials = [[r for r in g if r["policy"] == arm and request_key(r) == fixture] for g in groups]
                assert all(len(t) == 2 and {r["suite"] for r in t} == branches for t in trials)
                outcomes.append(dict(passed=mean(all(r["passed"] for r in t) for t in trials)))
                rates.append(dict(passed=mean(r["passed"] for t in trials for r in t)))
            both.append(outcomes)
            averages.append(rates)
        report["requests"] = len(requests)
        for tag, pairs in (("both", both), ("mean", averages)):
            report[tag] = dict(
                baseline=mean(r["passed"] for r in pairs[0]),
                candidate=mean(r["passed"] for r in pairs[1]),
                paired=paired(pairs[0], pairs[1], "passed"),
            )
        if "wob" in result:
            report["stratified"] = stratified(paired_rows)
    return report


def diagnosis(groups: list[list[dict]], baseline: str) -> dict:
    """Keep matched regressions, repeat instability and browser claims separate."""
    indexed = [{(r["policy"], r["key"]): r for r in group} for group in groups]
    reference = indexed[0]
    policies = sorted({p for p, _ in reference})
    keys = sorted(k for p, k in reference if p == baseline)
    assert keys and len(keys) * len(policies) == len(reference)
    assert all(
        len(table) == len(group) and table.keys() == reference.keys()
        for table, group in zip(indexed, groups, strict=True)
    )
    assert len({r["sha256"] for group in groups for r in group}) == len(reference) * len(groups)
    output = {}
    for policy in policies:
        pairs = [(table[baseline, k], table[policy, k]) for table in indexed for k in keys]
        assert all(a["fixture"] == b["fixture"] and a["revision"] == b["revision"] for a, b in pairs)
        rows = [b for _, b in pairs]
        misses = [r for r in rows if not r["passed"]]
        families = {r["family"] for r in rows}
        stable = Counter(sum(table[policy, k]["passed"] for table in indexed) for k in keys)
        output[policy] = dict(
            trials=len(rows),
            passed=len(rows) - len(misses),
            repeat_histogram={str(n): stable[n] for n in range(len(groups) + 1)},
            gains=sum(not a["passed"] and b["passed"] for a, b in pairs),
            regressions=[(b["batch"], b["key"]) for a, b in pairs if a["passed"] and not b["passed"]],
            families={
                family: dict(
                    trials=sum(r["family"] == family for r in rows),
                    misses=sum(r["family"] == family for r in misses),
                )
                for family in sorted(families)
            },
            failed_at_submission=sum(r["status"] == "done" for r in misses),
            failed_at_browser_done=sum(bool(r["counts"].get("claim")) for r in misses),
            failed_after_budget=sum(r["status"] in ("LimitsExceeded", "budget", "actions") for r in misses),
            failed_checks=dict(Counter(k for r in misses for k, ok in r.get("checks", {}).items() if not ok)),
            affected_records=sum(r.get("collateral", 0) for r in rows),
            lost_originals=sum(r.get("lost", 0) for r in rows),
            episodes_with={
                event: dict(
                    trials=sum(bool(r["counts"].get(event)) for r in rows),
                    passed=sum(bool(r["counts"].get(event)) and r["passed"] for r in rows),
                )
                for event in ("cutoff", "row_rejections", "scope_rejections", "previews", "cycles", "repeats")
            },
        )
    return dict(baseline=baseline, batches=[g[0]["batch"] for g in groups], arms=output)


if __name__ == "__main__":
    name, mode, batch, *args = sys.argv[1:]
    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    if mode == "traces":
        output = traces(batch)
        assert output
        for arm in sorted({r["policy"] for r in output}):
            for suite in sorted({r["suite"] for r in output}):
                rows = [r for r in output if r["policy"] == arm and r["suite"] == suite]
                if rows:
                    print(arm, suite, summarize(rows))
    else:

        def load(label: str) -> dict | list:
            return json.loads((reports / f"{label}.json").read_bytes())

        groups = [load(b) for b in batch.split(",")]
        if mode == "diagnose":
            output = diagnosis(groups, args[0])
        elif mode == "suggestions":
            source = Path("/tmp/site/common/ui_utils.js").read_text()
            choices = set(json.loads(re.search(r"ui_utils\.COUNTRIES = (\[.*\]);", source)[1]))
            rows = [r for g in groups for r in g if r["family"] in ("use-autocomplete", "use-autocomplete-nodelay")]
            assert rows and len(choices) > 100 and len({r["sha256"] for r in rows}) == len(rows)
            with ThreadPoolExecutor(8) as pool:
                audited = list(pool.map(lambda row: suggestion_audit(row, choices), rows))
            output = dict(batches=batch.split(","), suggestions=audited)
            print("Checked", len(audited), "unlisted passes", sum(x["passed"] and not x["listed"] for x in audited))
        elif mode in ("forms", "calendar"):
            family, inspect = ("form-sequence-2", form_audit) if mode == "forms" else ("daily-calendar", calendar_audit)
            rows = [r for g in groups for r in g if r["family"] == family]
            assert rows and len({r["sha256"] for r in rows}) == len(rows)
            with ThreadPoolExecutor(8) as pool:
                audited = list(pool.map(inspect, rows))
            output = {"batches": batch.split(","), mode: audited}
            print("Checked", len(audited), "overcredited", sum(x["passed"] and not x["matches"] for x in audited))
        elif mode == "recheck":
            checked = [
                r
                for shard in range(int(args[0]))
                for r in json.loads((ROOT / "checks" / name / f"{shard}.json").read_bytes())
            ]
            expected = {r["sha256"]: r for group in groups for r in group}
            assert len(checked) == len(expected) and {r["sha256"] for r in checked} == set(expected)
            for item in checked:
                assert all(expected[item["sha256"]][k] == item[k] for k in ("batch", "policy", "key"))
                if item["diverged"] is None:
                    assert item["decisions"] == len(expected[item["sha256"]]["operations"])
            output = dict(
                batches=batch.split(","),
                checked=len(checked),
                decisions=sum(r.get("decisions", 0) for r in checked),
                last_change={r["sha256"]: r["last_change"] for r in checked if r.get("last_change")},
                divergent=[r for r in checked if r["diverged"] is not None],
                receipts={
                    policy: sum(bool(r.get("receipts")) for r in checked if r["policy"] == policy)
                    for policy in sorted({r["policy"] for r in checked})
                },
                digest=digest(checked),
            )
            print("Checked", len(checked), "divergences", len(output["divergent"]))
        elif mode == "keep":
            catalog_name, split, revision, source, *policies = args
            catalog = load(catalog_name)
            check_cohort(groups, policies, catalog, split)
            assert groups[0][0]["revision"] == revision
            assert all(r["counts"]["profile_calls"] == r["calls"] for g in groups for r in g)
            output = compare(groups, *policies[:2])
            output["alternatives"] = {p: compare(groups, policies[0], p) for p in policies[2:]}
            if len(policies) > 2:
                output["controllers"] = compare(groups, policies[2], policies[1])
            combined = [load(source + "test" + str(i)) + g for i, g in enumerate(groups, 1)]
            output["settings_effect"] = {p: compare(combined, p.removesuffix("keep"), p) for p in policies}
            output.update(batches=batch.split(","), revision=revision, catalog=digest(catalog))
        elif mode == "select":
            output = select(groups, args[0], args[1], load(args[2]))
            print("Selected", output["challenger"], "against", output["baseline"])
        else:
            assert mode == "compare"
            catalog, selection = load(args[0]), load(args[1])
            assert digest(catalog) == selection["catalog"]
            split, policies = confirmation(selection)
            check_cohort(groups, policies, catalog, split)
            assert groups[0][0]["revision"] == selection["revision"]
            output = compare(groups, *policies[:2])
            if "guide" in policies[2:]:
                output["original"] = compare(groups, "guide", selection["challenger"])
            if "journal" in policies[2:]:
                output["previous"] = compare(groups, "journal", selection["challenger"])
            if split == "sync_test":
                output["reasoning"] = compare(groups, "dialog", "retain")
                output["alternatives"] = {p: compare(groups, "operator", p) for p in policies[2:]}
            if split == "widgets_test":
                output["reasoning"] = compare(groups, "conversation", "continuity")
                output["operator"] = compare(groups, "operator", selection["challenger"])
                output["alternatives"] = {p: compare(groups, policies[0], p) for p in policies[2:] if p != "operator"}
            if split == "intent_test":
                output["alternatives"] = {p: compare(groups, policies[0], p) for p in policies[2:]}
            if split == "cross_test":
                output["upstream"] = compare(groups, "upstream", selection["challenger"])
            if split == "fresh_test":
                output["upstream"] = compare(groups, "upstreamkeep", selection["challenger"])
                output["incumbent"] = compare(groups, "upstreamkeep", policies[0])
                output["visual"] = compare(groups, "layoutkeep", "reviewkeep")
            if split == "scope_test":
                output["upstream"] = compare(groups, "upstreamkeep", selection["challenger"])
                output["preview"] = compare(groups, "tabularkeep", "scopekeep")
            if split == "target_test":
                output["upstream"] = compare(groups, "upstreamkeep", selection["challenger"])
                output["observation"] = compare(groups, "stablekeep", "geometrykeep")
            if split == "linked_test":
                output["upstream"] = compare(groups, "upstreamkeep", selection["challenger"])
                output["checks"] = compare(groups, "inspectkeep", "crosscheckkeep")
            if split == "filtered_test":
                output["upstream"] = compare(groups, "upstreamkeep", selection["challenger"])
                output["table"] = compare(groups, "tabularkeep", selection["challenger"])
            if split == "pointer_test":
                output["memory"] = compare(groups, "point", "pointmemory")
            if split == "layout_test":
                output["instructions"] = compare(groups, "layout", "spatial")
            if split == "records_test":
                output["guard"] = compare(groups, "rows", "guarded")
                output["upstream"] = compare(groups, "upstream", selection["challenger"])
            if split == "todo_test":
                output["upstream"] = compare(groups, "upstream", selection["challenger"])
                output["operator"] = compare(groups, "operator", selection["challenger"])
            output.update(batches=batch.split(","), revision=selection["revision"], catalog=digest(catalog))
    (reports / f"{name}.json").write_text(json.dumps(output, indent=2) + "\n")
