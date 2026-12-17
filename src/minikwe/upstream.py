"""Frozen mini-SWE-agent baseline with a shell interface to the same benchmark fixtures."""

import json
import os
import platform
import select
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from types import SimpleNamespace
from urllib.parse import unquote

from minikwe.agent import Router, ScopedTools, ToolModel
from minisweagent.agents.default import DefaultAgent
from minisweagent.environments.local import LocalEnvironment
from minisweagent.models.utils.actions_toolcall import (
    BASH_TOOL,
    format_toolcall_observation_messages,
    parse_toolcall_actions,
)

BENCH = r"""#!/usr/bin/env python3
import fcntl, os, sys, time
from pathlib import Path
from urllib.parse import quote
with open(__file__) as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    token = os.urandom(16).hex()
    request = (token, quote(sys.argv[1]), quote(sys.argv[2] if len(sys.argv)>2 else "{}"))
    Path("/dev/request").write_text("\t".join(request) + "\n")
    while True:
        reply = Path("/dev/response").read_text()
        if reply.startswith(token):
            print(reply[len(token):])
            break
        time.sleep(0.005)
"""


class ShellModel(ToolModel):
    def __init__(self, router: Router, config: dict, policy: str = "upstream"):
        super().__init__(router, [BASH_TOOL], 16384 if router.keep else 4096, policy)
        self.config = config

    def query(self, messages: list[dict]) -> dict:
        # A shell format error adds feedback without retaining that assistant message.
        del self.reasoning[sum(m["role"] == "assistant" for m in messages) :]
        msg = super().query(messages)
        calls = [
            SimpleNamespace(id=c["id"], function=SimpleNamespace(**c["function"])) for c in msg.get("tool_calls", [])
        ]
        msg["extra"]["actions"] = parse_toolcall_actions(
            calls,
            format_error_template=self.config["format_error_template"],
            template_kwargs={"finish_reason": msg["extra"]["usage"]["finish"]},
        )
        return msg

    def format_observation_messages(self, message: dict, outputs: list[dict], template_vars: dict) -> list[dict]:
        return format_toolcall_observation_messages(
            actions=message["extra"]["actions"],
            outputs=outputs,
            observation_template=self.config["observation_template"],
            template_vars=template_vars,
        )


class Shell(LocalEnvironment):
    def __init__(self, root: Path, bridge: ScopedTools):
        super().__init__(cwd="/work")
        self.root, self.bridge = root, bridge
        subprocess.run(["cp", "-a", "/usr", str(root / "usr")], check=True)
        for link in ["bin", "lib", "lib64", "sbin"]:
            if Path("/", link).exists():
                (root / link).symlink_to("usr/" + link)
        for folder in ["work", "outputs", "tmp"]:
            (root / folder).mkdir()
            os.chown(root / folder, 65534, 65534)
        (root / "etc").mkdir()
        for name in ("alternatives", "ld.so.cache"):
            subprocess.run(["cp", "-a", "/etc/" + name, str(root / "etc")], check=True)
        if Path("/tmp/extra/lib").exists():
            shutil.copytree("/tmp/extra/lib", root / "extras")
        (root / "dev").mkdir()
        os.mkfifo(root / "dev/request")
        (root / "dev/request").chmod(0o622)
        (root / "dev/response").touch()
        (root / "dev/null").touch(mode=0o666)
        (root / "dev/null").chmod(0o666)
        helper = root / "usr/local/bin/bench"
        helper.write_text(BENCH)
        helper.chmod(0o755)
        root.chmod(0o755)

    def get_template_vars(self) -> dict:
        return platform.uname()._asdict()

    def execute(self, action: dict, cwd: str = "") -> dict:
        command = action["command"]
        if not isinstance(command, str) or len(command.encode()) > 120000 or "\x00" in command:
            return dict(output="Invalid shell command", returncode=1, exception_info="")
        dev = self.root / "dev"
        with (
            TemporaryFile() as output,
            (dev / "request").open("r+b", buffering=0) as pipe,
            subprocess.Popen(
                [
                    "timeout",
                    "-k",
                    "2",
                    "30",
                    sys.executable,
                    "-I",
                    "/tmp/cloud/swe_child.py",
                    str(self.root),
                    command,
                ],
                env={"PATH": "/usr/local/bin:/usr/bin:/bin"},
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            ) as process,
        ):
            # A named pipe survives Python subprocesses that close inherited file descriptors.
            pending = b""
            while process.poll() is None:
                if select.select([pipe], [], [], 0.02)[0]:
                    pending += pipe.read(131072)
                    if len(pending) > 1024 * 1024:
                        raise ValueError("Oversized benchmark request")
                    while b"\n" in pending:
                        line, pending = pending.split(b"\n", 1)
                        parts = line.decode("ascii", errors="replace").split("\t")
                        if len(parts) != 3 or len(parts[0]) != 32 or not all(c in "0123456789abcdef" for c in parts[0]):
                            continue
                        token, name, arguments = parts
                        request = dict(name=unquote(name), arguments=unquote(arguments))
                        (dev / "reply").write_text(token + self.bridge.execute(request))
                        (dev / "reply").replace(dev / "response")
            output.seek(0)
            result = dict(
                output=output.read(1_000_000).decode(errors="replace"), returncode=process.returncode, exception_info=""
            )
        self._check_finished(result)
        return result


def solve(
    prompt: str,
    tools: list[dict],
    execute: Callable,
    *,
    router: Router,
    trace: Path,
    suite: str,
    steps: int,
    policy: str = "upstream",
) -> str:
    config = json.loads(Path("/tmp/mini.json").read_bytes())
    router.effort = "none" if suite == "automation" and policy == "upstream" else "low"
    router.card = router.keep = policy == "upstreamkeep"
    with TemporaryDirectory() as work:
        root = Path(work)
        env = Shell(root, ScopedTools([] if suite == "office" else tools, execute))
        if suite == "office":
            ws = execute.__self__
            shutil.copytree(ws.inputs, root / "inputs")
            subprocess.run(["cp", "-a", "/tmp/lib", str(root / "packages")], check=True)
            prompt += "\nWorkspace: read reference files in /inputs. Save only final deliverables in /outputs. Use /work for scratch files. Python has openpyxl, pypdf, python-docx, reportlab, pandas, numpy and duckdb."
        else:
            prompt += (
                "\nThe benchmark functions are available via the command: bench FUNCTION_NAME 'JSON_OBJECT'. Schemas: "
                + json.dumps(tools)
            )
            if suite in ("web", "replay", "arena"):
                prompt += "\nSave the requested JSON in /outputs/answer.json before submitting."
        agent = DefaultAgent(
            ShellModel(router, config["model"], policy),
            env,
            **(
                config["agent"]
                | dict(cost_limit=0.25, step_limit=steps, wall_time_limit_seconds=1200, output_path=trace)
            ),
        )
        submission = agent.run(prompt)["submission"]
        for path in (root / "outputs").iterdir():
            if path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1:
                if suite == "office":
                    shutil.copyfile(path, ws.outputs / path.name)
                elif path.name == "answer.json":
                    return path.read_text(errors="replace")
        return submission
