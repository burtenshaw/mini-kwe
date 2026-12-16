"""Integration check for the original shell baseline inside a disposable HF job."""

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from minikwe.agent import ScopedTools
from minikwe.office import Workspace
from minikwe.upstream import Shell

with TemporaryDirectory() as work:
    root = Path(work)
    inputs = root / "inputs"
    inputs.mkdir()
    (inputs / "data.csv").write_text("client,amount\nA,2\n")
    workspace = Workspace(inputs, root / "files")
    env = Shell(root, ScopedTools(workspace.tools, workspace.execute))
    env_root = root / "packages"
    shutil.copytree("/tmp/lib", env_root)
    command = """set -eu
test "$(id -u)" = 65534
test -z "${HF_TOKEN:-}"
test ! -e /out
test ! -e /proc
test ! -e /tmp/mini.json
test ! -w /inputs/data.csv
which python >/dev/null
test "$(echo 123 | awk '{print $1}')" = 123
python -c 'import openpyxl,pypdf,docx,duckdb,pandas,numpy,reportlab'
python -c 'import subprocess,json;assert json.loads(subprocess.check_output(["bench","inventory","{}"]))["tables"]["t1"]["rows"] == 1'
if python -c "import socket; socket.socket()" 2>/work/error; then exit 1; fi
grep -q PermissionError /work/error
bench inventory '{}' | python -c 'import sys,json;print(json.load(sys.stdin)["tables"]["t1"]["rows"])'
"""
    result = env.execute({"command": command})
    print(result)
    assert result["returncode"] == 0 and result["output"].strip() == "1"
