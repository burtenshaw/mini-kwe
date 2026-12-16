"""Run both frozen table-tool repeats on the same 32 Easy tasks."""

from pathlib import Path

import typer
from office_keep import checked_exports, indices, schedule
from office_round import archive, check
from tool_report import analyze

app = typer.Typer()
ARMS = ("publisherkeep", "tableskeep")
FOCUS = (24, 28, 36, 48)


@app.command()
def fixtures(prefix: str) -> None:
    check(prefix)
    analyze(prefix + "fixtures", dict(indices=FOCUS, verify=True), worker="office_tables_check")
    analyze(prefix + "coverage", dict(indices=indices(), verify=True), worker="office_tables_check")


@app.command()
def run(prefix: str, revision: str = "") -> None:
    check(prefix)
    rev = archive(Path(f"results/{prefix}1.jsonl"), revision)
    schedule([prefix + "1", prefix + "2"], ARMS, sorted(indices(), key=lambda i: i not in FOCUS), rev, slots=16)


@app.command()
def report(prefix: str) -> None:
    config = checked_exports(prefix, ARMS)
    analyze(prefix + "comparison", dict(config, focus=FOCUS), worker="office_tables_report")
    analyze(prefix + "losses", dict(focus=FOCUS, exports=config["exports"]), worker="office_tables_losses")


if __name__ == "__main__":
    app()
