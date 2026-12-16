"""Find compatible JobBench Main tasks without reading their rubrics."""

import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools_study import DEV

SUPPORTED = {".csv", ".xlsx", ".txt", ".md", ".pdf", ".docx", ".xml", ".json", ".html", ".htm"}


def task_words(path: str) -> set[str]:
    from minikwe.jobbench import _download

    return set(re.findall(r"\w+", _download(path + "/task_folder/TASK_INSTRUCTIONS.txt").read_text().lower()))


def fixtures() -> dict:
    from minikwe.jobbench import REVISION, SPLITS, _manifest, _select

    files = _manifest()
    easy = [_select(files, "easy", i) for i in range(SPLITS["easy"][1])]
    with ThreadPoolExecutor(5) as pool:
        words = list(pool.map(task_words, easy))
    aux, counts = [], dict(search=0, unsupported=0)
    for index in range(SPLITS["main"][1]):
        folder = _select(files, "main", index)
        if any(p.startswith(folder + "/files_required_to_search/") for p in files):
            counts["search"] += 1
            continue
        if any(Path(p).suffix.lower() not in SUPPORTED for p in files if p.startswith(folder + "/task_folder/")):
            counts["unsupported"] += 1
            continue
        main = task_words(folder)
        overlap = max(len(main & w) / len(main | w) for w in words)
        aux.append(dict(index=index, easy_id=folder.replace("dataset/", "dataset_easy/", 1) in easy, overlap=overlap))
    return dict(
        dataset_revision=REVISION,
        development=sorted(DEV["office"]),
        retest=sorted(set(range(len(easy))) - set(DEV["office"])),
        excluded_main=counts,
        compatible_main=aux,
        auxiliary=[r["index"] for r in aux if r["overlap"] < 0.6],
    )


if __name__ == "__main__":
    subprocess.run(["tar", "xzf", "/out/office-v2.tgz"], check=True)
    sys.path[:0] = ["lib", "src"]
    config = json.loads(sys.argv[1])
    Path("/out", config["output"]).write_text(json.dumps(fixtures(), indent=2) + "\n")
