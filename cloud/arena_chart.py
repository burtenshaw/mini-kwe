"""Render the WebArena-Verified Hard comparisons as a self-contained chart page."""

import json
from pathlib import Path

import typer
from jinja2 import Environment, FileSystemLoader, StrictUndefined

ROOT = Path("results/arena")
ARMS = {"reviewkeep": "reviewkeep (selected)", "sitekeep": "sitekeep", "upstreamkeep": "Original mini-SWE-agent"}
SITES = {"shopping_admin": "Admin", "shopping": "Storefront", "reddit": "Forum", "all": "All sites"}


def panel(title: str, name: str) -> dict:
    """One run as rows of sites, each holding the arms' pass counts in a fixed color order."""
    report = json.loads((ROOT / f"{name}.json").read_bytes())
    if report["baseline"] != "upstreamkeep":
        raise ValueError("Use a comparison against the original shell")
    rows = []
    for site, label in SITES.items():
        total = report["tasks"] if site == "all" else report["sites"][site]
        bars = []
        for slot, arm in enumerate(ARMS, 1):
            policy = report["policies"][arm]
            passed = policy["passed"] if site == "all" else policy["sites"][site]
            bars.append(dict(slot=slot, arm=ARMS[arm], passed=round(passed), total=total, rate=passed / total))
        rows.append(dict(label=label, total=total, bars=bars))
    primary = report["policies"]["reviewkeep"]
    return dict(title=title, rows=rows, difference=primary["difference"], interval=primary["interval"])


def main(
    runs: str = "Preregistered:avHard1cmp,Corrected:avHard2cmp", out: Path = ROOT / "webarena.html", embed: bool = False
) -> None:
    panels = [panel(*run.split(":")) for run in runs.split(",")]
    env = Environment(loader=FileSystemLoader("cloud"), undefined=StrictUndefined, autoescape=True)
    out.write_text(env.get_template("arena_chart.html").render(panels=panels, arms=list(ARMS.values()), embed=embed))


if __name__ == "__main__":
    typer.run(main)
