"""Format the saved HF comparisons as a self-contained, interactive report."""

import json
from pathlib import Path

from jinja2 import Environment, StrictUndefined

ROOT = Path("results")


def load(name: str) -> dict:
    return json.loads((ROOT / f"{name}.json").read_bytes())


def row(title: str, report: dict, subtitle: str = "") -> dict:
    a, b = report["baseline"], report["candidate"]
    return dict(
        title=title,
        subtitle=subtitle or f"{report['tasks']} tasks • {a['trials']} runs per agent",
        labels=[f"{group['completed']}/{group['trials']}" for group in (a, b)],
        rates=[a["rate"], b["rate"]],
        paired=report["paired"],
    )


def work(title: str, name: str, incumbent: str, metric: str, subtitle: str, challenger: str = "") -> dict:
    report = load(name)
    challenger = challenger or next(iter(report["contrasts"]))
    arms = [report["stats"][p] for p in (incumbent, challenger)]
    rates = [x["score"] if metric == "score" else x["pass_count"] / sum(x["statuses"].values()) for x in arms]
    estimate = report["contrasts"][challenger][metric]
    assert abs(rates[1] - rates[0] - estimate["delta"]) < 1e-10
    labels = ["" if metric == "score" else f"{x['pass_count']}/{sum(x['statuses'].values())}" for x in arms]
    return dict(
        title=title,
        subtitle=subtitle,
        rates=rates,
        paired=estimate,
        labels=labels,
        arms=[p.removesuffix("keep") for p in (incumbent, challenger)],
    )


def outcomes(report: dict, branches: tuple[str, str], title: str) -> dict:
    parts = [report["suites"][k]["all"] for k in branches]
    trials = sum(s["baseline"]["trials"] for s in parts)
    labels = [sum(s[p]["completed"] for s in parts) for p in ("baseline", "candidate")]
    return dict(
        title=title,
        subtitle=f"{parts[0]['tasks']} requests • {trials} runs per agent",
        rates=[v / trials for v in labels],
        labels=[f"{v}/{trials}" for v in labels],
        paired=(report["settings"][branches[0]] if "settings" in report else report["mean"])["paired"],
    )


def label(arm: str) -> str:
    name = arm.removesuffix("keep")
    return "mini-SWE" if name == "upstream" else name.capitalize()


def across(views: dict, title: str, report: dict, note: str) -> None:
    arms = [label(report[key]) for key in ("baseline", "candidate")]
    views[f"{title} · {arms[0]} → {arms[1]}"] = dict(
        arms=arms,
        summary=report["stratified"],
        rows=[
            row("MiniWoB++", report["suites"]["wob"]["all"]),
            row("Operations desk", report["suites"]["desk"]["all"]),
            outcomes(report, ("accepted", "dropped"), "Interrupted writes"),
            outcomes(report, ("synced", "reverted"), "Provisional receipts"),
            outcomes(report, ("draft", "commit"), "Draft or submit"),
            outcomes(report, ("vanillajs", "jquery"), "TodoMVC"),
        ],
        note=note + " Each setting gets equal weight. Both runs and both variants of a request stay together.",
    )


def checklist(views: dict, title: str, report: dict, note: str) -> None:
    arms = [label(report[key]) for key in ("baseline", "candidate")]
    views[f"{title} · {arms[0]} → {arms[1]}"] = dict(
        arms=arms,
        rows=[
            outcomes(report, ("vanillajs", "jquery"), "Across both implementations"),
            row("Vanilla JS", report["suites"]["vanillajs"]["all"]),
            row("jQuery", report["suites"]["jquery"]["all"]),
        ],
        note=note + " Scoring checks saved identities, the final screen and an independent reload.",
    )


def study_row(title: str, report: dict, arms: list[str], subtitle: str, score: bool = False) -> dict:
    sides = [report[k] for k in ("baseline", "candidate")]
    key = "score" if score else "rate"
    rates = [side[key] for side in sides]
    estimate = report["paired" if score else "strict"]
    assert abs(rates[1] - rates[0] - estimate["delta"]) < 1e-10
    labels = ["" if score else f"{s['completed']}/{s['trials']}" for s in sides]
    return dict(title=title, subtitle=subtitle, rates=rates, paired=estimate, labels=labels, arms=arms)


def retest_row(title: str, report: dict, control: str, candidate: str, score: bool = False) -> dict:
    adapted = {}
    for key, name in (("baseline", control), ("candidate", candidate)):
        stats = report[name] if name in report else report["candidate"]
        n = stats["tasks"] * 2
        adapted[key] = dict(trials=n, completed=stats["pass_count"], rate=stats["pass_count"] / n, score=stats["score"])
    return study_row(
        title, report | adapted, [label(control), label(candidate)], f"{n // 2} tasks • two repeats", score
    )


def render() -> None:
    primary, recovery, mixed, sync, controls = (load(f"b{i}comparison") for i in range(5, 10))
    sections = {name: {} for name in ("New browser tasks", "Browser retests", "Office and workflows", "Earlier runs")}
    views = sections["New browser tasks"]
    if (ROOT / "b17comparison.json").exists():
        fresh = load("b17comparison")
        for source in (fresh, fresh["upstream"], fresh["visual"], fresh["incumbent"]):
            across(
                views,
                "Fresh · 16K",
                source,
                "116 held-out request groups. Both agents used low effort, 16K responses and retained reasoning.",
            )
        for source in (fresh, fresh["upstream"]):
            arms = [label(source[key]) for key in ("baseline", "candidate")]
            if (ROOT / "browserverified.json").exists():
                audit = load("browserverified")["b17"]
                views[f"Stricter verification · vs {arms[0]}"] = dict(
                    arms=arms,
                    rows=[
                        dict(
                            title=title,
                            subtitle=explanation,
                            rates=[rates["baseline"], rates["candidate"]],
                            labels=["", ""],
                            paired=rates["paired"],
                        )
                        for title, explanation, rates in (
                            ("Live completion", "Primary measure", source["stratified"]),
                            (
                                "Extra checks on native rewards",
                                "Exclude incorrect forms and unlisted suggestions",
                                audit["strict_weighted"][source["baseline"]],
                            ),
                            (
                                "Also require later evidence and stable outcomes",
                                "Exclude unseen final writes and successes lost on paced reconstruction",
                                audit["conservative_weighted"][source["baseline"]],
                            ),
                        )
                    ],
                    note="The same 116 request groups and six equally weighted settings. Extra checks are sensitivity analyses. They cover selected failure modes only.",
                )
            views[f"Fresh MiniWoB++ · vs {arms[0]}"] = dict(
                arms=arms,
                rows=[
                    row(name, source["suites"]["wob"][tag])
                    for name, tag in (
                        ("All 20 families", "all"),
                        ("Twelve development families", "familiar"),
                        ("Eight new families", "transfer"),
                    )
                ],
                note="Each family has three new tasks with two attempts each. Only terminal success earns completion.",
            )
    if (ROOT / "b18comparison.json").exists():
        scope = load("b18comparison")
        for source in (scope, scope["upstream"], scope["preview"]):
            checklist(
                views,
                "Conditional edits · 16K",
                source,
                "48 held-out requests, including 30 from five new workflows. Each ran twice in each app.",
            )
    if (ROOT / "b21comparison.json").exists():
        filtered = load("b21comparison")
        for source in (filtered, filtered["upstream"], filtered["table"]):
            checklist(
                views,
                "Filtered edits · 16K",
                source,
                "24 new requests start with a filter active. Each ran twice in each app. The workflows were familiar.",
            )
    if (ROOT / "b20comparison.json").exists():
        linked = load("b20comparison")
        for source in (linked, linked["upstream"], linked["checks"]):
            arms = [label(source[key]) for key in ("baseline", "candidate")]
            entries = [
                outcomes(source, ("steady", "imported"), "Exact saved state"),
                row("Earlier edits persist", source["suites"]["steady"]["all"]),
                row("An earlier field can revert", source["suites"]["imported"]["all"]),
            ]
            if (ROOT / "browserverified.json").exists() and source["candidate"] == linked["candidate"]:
                strict = load("browserverified")["b20"]["fresh_readback"][source["baseline"]]
                rates = [strict[key] for key in ("baseline", "candidate")]
                n = source["requests"] * source["repeats"] * 2
                entries.append(
                    dict(
                        title="Exact state and fresh verification",
                        subtitle="All affected records seen again after the last change",
                        labels=[f"{round(rate * n)}/{n}" for rate in rates],
                        rates=rates,
                        paired=strict["paired"],
                    )
                )
            views[f"Linked edits · {arms[0]} → {arms[1]}"] = dict(
                arms=arms,
                rows=entries,
                note="40 new requests. The second edit can undo part of the first one. Each condition ran twice per agent.",
            )
    if (ROOT / "b19rcomparison.json").exists():
        targeting = load("b19rcomparison")
        for source in (targeting, targeting["upstream"], targeting["observation"]):
            arms = [label(source[key]) for key in ("baseline", "candidate")]
            views[f"Targeting · {arms[0]} → {arms[1]}"] = dict(
                arms=arms,
                rows=[
                    row(name, source["suites"]["wob"][tag])
                    for name, tag in (
                        ("All 20 families", "all"),
                        ("Fifteen development families", "familiar"),
                        ("Five new families", "transfer"),
                    )
                ],
                note="80 new MiniWoB++ tasks with two attempts each. Only full terminal reward counts.",
            )
    views = sections["Browser retests"]
    if (ROOT / "bk14comparison.json").exists():
        same = load("bk14comparison")
        for source in (same, same["alternatives"]["briefkeep"], same["controllers"]):
            across(
                views,
                "Retest · 16K",
                source,
                "90 previously tested requests. Both agents used the same 16K sampling settings.",
            )
    for name, title in (("bk12comparison", "TodoMVC"), ("bk16comparison", "Bulk edits")):
        if (ROOT / (name + ".json")).exists():
            same = load(name)
            checklist(views, title + " · 16K", same, "Retest with retained reasoning and the same sampling settings.")
            if "controllers" in same:
                checklist(
                    views,
                    title + " · 16K",
                    same["controllers"],
                    "Both controllers used retained reasoning and card sampling.",
                )
    views = sections["Office and workflows"]
    if (ROOT / "fairness.json").exists():
        fair = load("fairness")["comparisons"]
        views["Office and workflows · vs mini-SWE"] = dict(
            rows=[
                study_row(
                    "JobBench Easy",
                    fair["office"],
                    ["mini-SWE", "mini-kwe"],
                    "63 tasks • two runs per agent • mean rubric score",
                    True,
                ),
                study_row(
                    "AutomationBench",
                    fair["automation"],
                    ["mini-SWE", "deliberate"],
                    "30 public tasks • two runs • every check passed",
                ),
                study_row(
                    "AutomationBench with discussion lookup",
                    fair["discussion"],
                    ["mini-SWE", "discuss"],
                    "Same 30 tasks • two runs • every check passed",
                ),
            ],
            note="Matched 16K profiles from separate batches on previously used tasks. These scores are independent of browser completion. JobBench uses a model judge.",
        )
    views = sections["Earlier runs"]
    cross = load("b14comparison")
    for source in (cross["upstream"], cross["original"], cross):
        across(
            views,
            "Earlier · 4K",
            source,
            "90 requests. Temperature zero. The shell dropped prior reasoning and the memory policies retained it.",
        )
    for source in (mixed["original"], mixed, mixed["previous"]):
        stats = source["stratified"]
        views[f"Mixed test · vs {source['baseline']}"] = dict(
            arms=[source["baseline"], source["candidate"]],
            summary=stats,
            rows=[
                row("MiniWoB++", source["suites"]["wob"]["all"]),
                row("Operations desk", source["suites"]["desk"]["all"]),
                outcomes(source, ("accepted", "dropped"), "Interrupted writes"),
            ],
            note="201 distinct requests. Each setting gets equal weight. Repeats and both interruption outcomes stay together in the paired analysis.",
        )
    views["Mixed test · new families"] = dict(
        arms=["guide", mixed["candidate"]],
        rows=[
            row("Familiar MiniWoB++ families", mixed["original"]["suites"]["wob"]["familiar"]),
            row("Ten new MiniWoB++ families", mixed["original"]["suites"]["wob"]["transfer"]),
        ],
        note="The 20 earlier families use fresh tasks. Ten additional families were unseen during selection.",
    )
    widgets = load("b10comparison")
    for source in (widgets, widgets["operator"], widgets["reasoning"]):
        views[f"Widgets · vs {source['baseline']}"] = dict(
            arms=[source["baseline"], source["candidate"]],
            rows=[
                row("20 difficult widget families", source["suites"]["wob"]["all"]),
                row("Ten earlier families", source["suites"]["wob"]["familiar"]),
                row("Ten new families", source["suites"]["wob"]["transfer"]),
            ],
            note="Six fresh cases per family, each run twice. Conversation and continuity differ only in whether earlier provider reasoning is carried forward.",
        )
    intent = load("b11comparison")
    for source in (intent, *intent["alternatives"].values()):
        views[f"Draft or submit · {source['candidate']}"] = dict(
            arms=[source["baseline"], source["candidate"]],
            rows=[
                outcomes(source, ("draft", "commit"), "Combined completion"),
                row("Keep the completed draft open", source["suites"]["draft"]["all"]),
                row("Submit exactly once", source["suites"]["commit"]["all"]),
            ],
            note="Each request was tested with both instructions on the same initial form. Any unintended submission fails the draft task.",
        )
    for name, title, references in (
        ("b12comparison", "TodoMVC", ("upstream", "operator")),
        ("b16comparison", "Bulk edits", ("upstream", "guard")),
    ):
        study = load(name)
        for source in (study, *(study[r] for r in references)):
            checklist(views, title + " · 4K", source, "Temperature zero. The original shell dropped reasoning.")
    pointer = load("b13comparison")
    for source in (pointer, pointer["memory"]):
        views[f"Text and dragging · vs {source['baseline']}"] = dict(
            arms=[source["baseline"], source["candidate"]],
            rows=[
                row("All ten families", source["suites"]["wob"]["all"]),
                row("Five development families", source["suites"]["wob"]["familiar"]),
                row("Five additional families", source["suites"]["wob"]["transfer"]),
            ],
            note="Two runs on each fresh task. Point and pointmemory use the same physical mouse controls. Pointmemory adds the last six completed exchanges with provider reasoning.",
        )
    layout = load("b15comparison")
    for source in (layout, layout["instructions"]):
        views[f"Diagrams and grids · vs {source['baseline']}"] = dict(
            arms=[source["baseline"], source["candidate"]],
            rows=[
                row("All ten families", source["suites"]["wob"]["all"]),
                row("Five development families", source["suites"]["wob"]["familiar"]),
                row("Five additional families", source["suites"]["wob"]["transfer"]),
            ],
            note="The moving hover target lacks a terminal success callback. All 12 attempts per agent count as failures. Layout and spatial use the same rendered positions, labels and colors.",
        )
    for source in (controls, controls["original"]):
        views[f"40 families · vs {source['baseline']}"] = dict(
            arms=[source["baseline"], source["candidate"]],
            rows=[
                row("All 40 MiniWoB++ families", source["suites"]["wob"]["all"]),
                row("30 familiar families", source["suites"]["wob"]["familiar"]),
                row("Ten new families", source["suites"]["wob"]["transfer"]),
            ],
            note="Four distinct starting screens per family. Every task ran twice per policy. Only full terminal reward counted.",
        )
    for source in (sync, sync["reasoning"]):
        views[f"Provisional receipt · vs {source['baseline']}"] = dict(
            arms=[source["baseline"], source["candidate"]],
            rows=[
                outcomes(source, ("synced", "reverted"), "Both conditions combined"),
                row("All fields persisted", source["suites"]["synced"]["all"]),
                row("One field reverted", source["suites"]["reverted"]["all"]),
            ],
            note="Each request starts from the same state in both conditions. A provisional receipt shows the submitted values. A fresh read reveals the saved fields.",
        )
    for key, title in [
        ("all", "First test · all"),
        ("familiar", "First test · familiar"),
        ("transfer", "First test · new"),
    ]:
        views[title] = dict(
            arms=["guide", "direct"],
            rows=[
                row(title, primary["suites"][suite][key])
                for suite, title in (("wob", "MiniWoB++"), ("desk", "Operations desk"))
            ],
            note="Two runs per held-out task. Completion required full terminal reward or an exact match to the requested saved records.",
        )
    for source, title in [(recovery, "Recovery · vs direct"), (recovery["original"], "Recovery · vs guide")]:
        views[title] = dict(
            arms=[source["baseline"], "journal"],
            rows=[
                row(title, source["suites"][suite]["all"])
                for suite, title in (("accepted", "Write saved, reply lost"), ("dropped", "Write dropped, reply lost"))
            ],
            note="The same 54 requests ran in both conditions, twice each. A repeated creation produced a duplicate and failed verification.",
        )
    views = sections["Office and workflows"]
    evidence = load("weremaining")
    views["Discussion lookup · 16K"] = dict(
        rows=[
            retest_row(name, source, "deliberatekeep", "discusskeep")
            for name, source in (
                ("All public tasks", evidence["overall"]),
                ("Outside the pilot", evidence["comparison"]),
                ("Selected pilot", load("wepilot")["comparison"]),
            )
        ],
        note="All public tasks had already been used for development. The six pilot tasks were chosen after inspecting failures. A pass requires every check.",
    )
    views["JobBench Easy · table tools"] = dict(
        rows=[
            retest_row(name, load("otcomparison")["all"], "publisherkeep", "tableskeep", score)
            for name, score in (("Mean rubric score", True), ("Perfect submissions", False))
        ],
        note="Two repeats on each of 32 previously used tasks. The tables policy reduced tokens but lost three perfect submissions.",
    )
    views["JobBench Easy · table feedback"] = dict(
        rows=[
            retest_row(title, load(name), "publisherkeep", "tablespluskeep", True)
            for name, title in (("oxpilot", "Selected pilot"), ("oxremaining", "Other 28 tasks"))
        ],
        note="Mean rubric score on previously seen tasks. Tables Plus reduced cost on the other 28 tasks but scored lower.",
    )
    views["AutomationBench · keep"] = dict(
        rows=[
            work(
                f"Full passes vs {p}",
                "wkcomparison",
                "deliberatekeep",
                "passed",
                "30 public tasks • two repeats",
                p + "keep",
            )
            for p in ("reconcile", "catalog")
        ],
        note="All policies retained prior reasoning and used the same sampling settings. These public tasks were used in earlier development.",
    )
    views["JobBench Easy · keep"] = dict(
        rows=[
            work(f"Mean score vs {p}", "okcomparison", "publisherkeep", "score", "32 tasks • two repeats", p + "keep")
            for p in ("auditor", "surveyor")
        ],
        note="All policies retained prior reasoning and shared the same sampling settings. These are retests on previously seen tasks scored by a model judge.",
    )
    views["Workflow and office · original limits"] = dict(
        rows=[
            work("AutomationBench", "a4confirm", "deliberate", "passed", "24 tasks • 3 runs • all checks passed"),
            work("JobBench Easy", "o4retest", "publisher", "score", "51 tasks • 1 run • mean rubric score"),
        ],
        note="Retests on previously used tasks. These measures are separate from browser completion. JobBench scores use a model judge.",
    )
    env = Environment(autoescape=True, undefined=StrictUndefined)
    env.policies["json.dumps_kwargs"] = {"sort_keys": False}
    template = env.from_string(Path(__file__).with_suffix(".html").read_text())
    (ROOT / "browser.html").write_text(template.render(sections={k: v for k, v in sections.items() if v}))


if __name__ == "__main__":
    render()
