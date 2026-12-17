"""The shell and the browser exchange visible UI actions only, inside an HF job."""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from minikwe.agent import ScopedTools, tool
from minikwe.upstream import Shell

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or os.geteuid() != 0, reason="needs root on Linux, as in the HF job"
)


def test_isolated_browser_bridge() -> None:
    with TemporaryDirectory() as work:
        env = Shell(
            Path(work), ScopedTools([tool("browser", "Inspect control", op="string")], lambda name, a: name + a["op"])
        )
        result = env.execute(
            {
                "command": """set -eu
test "$(id -u)" = 65534
test -z "${HF_TOKEN:-}"
test ! -e /out
test ! -e /proc
test ! -e /tmp/mini.json
test ! -e /tmp/cloud
if python3 -c "import socket; socket.socket()" 2>/work/error; then exit 1; fi
grep -q PermissionError /work/error
echo invalid > /dev/request
echo > /dev/request
bench browser '{"op":"CLICK","id":"X"}'
bench browser '{"op":"①+20% / tests"}'
"""
            }
        )
        assert result["returncode"] == 0 and result["output"].splitlines() == ["browserCLICK", "browser①+20% / tests"]
