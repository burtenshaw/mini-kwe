"""Versioned Chromium runtime for offline HF browser experiments."""

import hashlib
import json
from pathlib import Path

import huggingface_hub as hf
import typer
from launch import BUCKET, upload

app = typer.Typer()
IMAGE = "mcr.microsoft.com/playwright/python:v1.56.0-noble"
WOB = "63ef788082fc5f51bd8f134ff8135831f6621457"
WOB_SHA = "c63ad37532010a44ab430f2de91642f5e90112d9d403839273fd7a26a73d26a3"
RUNTIME = Path("results/browser_runtime.json")
BOOT = """set -eu
cd /tmp
echo "$KWE_REV  /out/src/$KWE_REV.zip" | sha256sum -c -
python -m zipfile -e "/out/src/$KWE_REV.zip" .
cp "/out/browser/runtime/$RUNTIME.tgz" browser.tgz
echo "$RUNTIME  browser.tgz" | sha256sum -c -
tar xzf browser.tgz
export PYTHONPATH=/tmp/lib:/tmp/src:/tmp/cloud MSWEA_SILENT_STARTUP=1
"""
BUILD = """set -eu
cd /tmp
printf "%s" "$REQUIREMENTS" > requirements.txt
python -m pip install -q --disable-pip-version-check --only-binary=:all: -t lib -r requirements.txt
export PYTHONPATH=/tmp/lib
python - <<'PYBUILD'
import sys
from pathlib import Path
from urllib.request import urlretrieve
import os
from playwright.sync_api import sync_playwright
urlretrieve("https://codeload.github.com/Farama-Foundation/miniwob-plusplus/tar.gz/"+os.environ["WOB"], "site.tgz")
with sync_playwright() as pw:
    with pw.chromium.launch() as browser:
        print("Chromium", browser.version, "Python", sys.version.split()[0],flush=True)
        assert browser.new_page().evaluate("1+1")==2
PYBUILD
echo "$WOB_SHA  site.tgz" | sha256sum -c -
mkdir site
tar xzf site.tgz --strip-components=3 -C site "MiniWoB-plusplus-$WOB/miniwob/html"
test -f site/miniwob/click-button.html
tar czf browser.tgz lib site
digest=$(sha256sum browser.tgz | cut -d' ' -f1)
mkdir -p /out/browser/runtime
cp browser.tgz "/out/browser/runtime/$digest.tgz"
echo "Digest $digest"
"""


def private() -> None:
    if not hf.bucket_info(BUCKET).private:
        raise ValueError("A private HF bucket is required")


def volume(write: bool = False) -> hf.Volume:
    return hf.Volume(type="bucket", source=BUCKET, mount_path="/out", read_only=not write)


def wait(job: str) -> list[str]:
    print(job, flush=True)
    state = hf.wait_for_job(job, poll_interval=5).status.stage
    lines = list(hf.fetch_job_logs(job_id=job))
    for line in lines:
        print(line)
    if state != "COMPLETED":
        raise RuntimeError(f"Check hf jobs logs {job}")
    return lines


@app.command()
def build() -> None:
    """Build and smoke-test the browser, pinned Python packages and MiniWoB++ assets once."""
    private()
    requirements = "".join(Path(f"cloud/locks/{name}.txt").read_text() for name in ("base", "browser"))
    job = hf.run_job(
        image=IMAGE,
        command=["bash", "-ec", BUILD],
        env={"REQUIREMENTS": requirements, "WOB": WOB, "WOB_SHA": WOB_SHA},
        name="kwe-chromium-build",
        timeout="15m",
        flavor="cpu-basic",
        volumes=[volume(True)],
    )
    lines = wait(job.id)
    (digest,) = [line.split()[1] for line in lines if line.startswith("Digest ")]
    (version,) = [line.strip() for line in lines if line.startswith("Chromium ")]
    record = dict(
        image=IMAGE,
        version=version,
        assets=WOB,
        assets_sha256=WOB_SHA,
        requirements_sha256=hashlib.sha256(requirements.encode()).hexdigest(),
        runtime=digest,
        job=job.id,
    )
    RUNTIME.parent.mkdir(exist_ok=True)
    RUNTIME.write_text(json.dumps(record, indent=2) + "\n")


def runtime() -> str:
    record = json.loads(RUNTIME.read_bytes())
    if record["image"] != IMAGE or record["assets"] != WOB:
        raise ValueError("Run the matching browser build")
    return record["runtime"]


@app.command()
def check(target: str = "tests/browser") -> None:
    """Run offline tests against the same immutable runtime as model trials."""
    private()
    job = hf.run_job(
        image=IMAGE,
        command=["bash", "-ec", BOOT + 'python -m pytest -q --confcutdir=tests/browser "$1"', "_", target],
        env={"KWE_REV": upload(), "RUNTIME": runtime()},
        name="kwe-chromium-check",
        timeout="12m",
        flavor="cpu-basic",
        volumes=[volume()],
    )
    wait(job.id)


@app.command()
def preflight(
    name: str,
    recovery: bool = False,
    mixed: bool = False,
    sync: bool = False,
    controls: bool = False,
    widgets: bool = False,
    intent: bool = False,
    todo: bool = False,
    pointer: bool = False,
    cross: bool = False,
    layout: bool = False,
    records: bool = False,
    fresh: bool = False,
    scope: bool = False,
    target: bool = False,
    linked: bool = False,
    filtered: bool = False,
    previous: str = "",
) -> None:
    """Check all starting states and publish only their fingerprints."""
    private()
    path = Path(f"results/{name}.json")
    if not name.isalnum() or path.exists():
        raise ValueError("Choose a fresh preflight name")
    if (
        sum(
            (
                recovery,
                mixed,
                sync,
                controls,
                widgets,
                intent,
                todo,
                pointer,
                cross,
                layout,
                records,
                fresh,
                scope,
                target,
                linked,
                filtered,
            )
        )
        > 1
        or previous
        and any(not part.isalnum() for part in previous.split(","))
    ):
        raise ValueError("Choose one population and comma-separated earlier catalogs")
    revision = upload()
    job = hf.run_job(
        image=IMAGE,
        command=["bash", "-ec", BOOT + "mkdir -p /out/browser/reports\npython cloud/browser_preflight.py"],
        env={
            "KWE_REV": revision,
            "RUNTIME": runtime(),
            "REPORT": path.name,
            "RECOVERY": str(int(recovery)),
            "MIXED": str(int(mixed)),
            "SYNC": str(int(sync)),
            "CONTROLS": str(int(controls)),
            "WIDGETS": str(int(widgets)),
            "INTENT": str(int(intent)),
            "TODO": str(int(todo)),
            "POINTER": str(int(pointer)),
            "CROSS": str(int(cross)),
            "LAYOUT": str(int(layout)),
            "RECORDS": str(int(records)),
            "FRESH": str(int(fresh)),
            "SCOPE": str(int(scope)),
            "TARGET": str(int(target)),
            "LINKED": str(int(linked)),
            "FILTERED": str(int(filtered)),
            "PREVIOUS": previous,
        },
        name="kwe-browser-preflight",
        timeout="15m",
        flavor="cpu-basic",
        volumes=[volume(True)],
    )
    wait(job.id)
    hf.download_bucket_files(BUCKET, [(f"browser/reports/{path.name}", path)], raise_on_missing_files=True)
    path.with_name(name + "_run.json").write_text(json.dumps(dict(job=job.id, revision=revision), indent=2) + "\n")


if __name__ == "__main__":
    app()
