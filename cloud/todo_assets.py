"""Build the two original TodoMVC applications from exactly the referenced static assets."""

import hashlib
import io
import json
import re
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

REVISION = "2cda67b20c555f76a67dc596f06d1721f2dd4816"
APPS = ("vanillajs", "jquery")
CHECKSUM = "993ea082a283fa1166987f7827c8fa9f09251d22ff52ba3636e8c932bc8fc289"


def download(path: str) -> bytes:
    assert re.fullmatch(r"[a-zA-Z0-9_./-]+", path) and ".." not in path
    url = f"https://raw.githubusercontent.com/tastejs/todomvc/{REVISION}/examples/{path}"
    return urlopen(url, timeout=60).read()


def build() -> None:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive, ThreadPoolExecutor(4) as pool:
        for app in APPS:
            html = download(f"{app}/index.html")
            assets = sorted(set(re.findall(r'<(?:link|script) [^>]*(?:src|href)="([^"]+\.(?:js|css))"', html.decode())))
            assert len(assets) >= 7
            archive.writestr(zipfile.ZipInfo(f"{app}/index.html"), html)
            for name, body in zip(assets, pool.map(download, [f"{app}/{a}" for a in assets]), strict=True):
                archive.writestr(zipfile.ZipInfo(f"{app}/{name}"), body)
            print(app, len(assets), flush=True)
    checksum = hashlib.sha256(data.getvalue()).hexdigest()
    assert not CHECKSUM or checksum == CHECKSUM
    Path(f"/out/browser/runtime/{checksum}.zip").write_bytes(data.getvalue())
    print("Digest", checksum)


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    build()
elif __name__ == "__main__":
    import huggingface_hub as hf
    from browser_jobs import private, volume, wait

    private()
    job = hf.run_job(
        image="python:3.13-slim",
        command=["python", "-c", Path(__file__).read_text(), "--worker"],
        name="kwe-todomvc-assets",
        timeout="6m",
        flavor="cpu-basic",
        volumes=[volume(True)],
    )
    (digest,) = [line.split()[1] for line in wait(job.id) if line.startswith("Digest ")]
    Path("results/todo_runtime.json").write_text(
        json.dumps(dict(job=job.id, revision=REVISION, sha256=digest), indent=2) + "\n"
    )
