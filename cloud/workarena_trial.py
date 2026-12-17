"""Use the published WorkArena lifecycle. Only visible frame contents reach mini-kwe."""

import json
import os
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import quote, urlsplit

from browsergym.workarena import ATOMIC_TASKS, TASK_CATEGORY_MAP
from browsergym.workarena.instance import SNowInstance
from browsergym.workarena.tasks.base import AbstractServiceNowTask
from playwright.sync_api import JSHandle, Page, Route, sync_playwright

from minikwe.agent import MODEL
from minikwe.browser import interact

TASKS = {cls.get_task_id(): cls for cls in ATOMIC_TASKS if TASK_CATEGORY_MAP[cls.get_task_id()] != "menu"}


class ServiceNowFrame:
    """Observe the visible main frame and translate its coordinates to page input events."""

    def __init__(self, page: Page, secrets: tuple[str, ...]):
        self.page = page
        self.secrets = {
            form for s in secrets for form in (s, quote(s), json.dumps(s, ensure_ascii=False)[1:-1]) if form
        }
        self.keyboard, self.evaluate = page.keyboard, page.evaluate
        self.wait_for_load_state, self.wait_for_timeout = page.wait_for_load_state, page.wait_for_timeout
        self.mouse = SimpleNamespace(
            move=lambda x, y, **kw: page.mouse.move(*self.point(x, y), **kw),
            click=lambda x, y: page.mouse.click(*self.point(x, y)),
            dblclick=lambda x, y: page.mouse.dblclick(*self.point(x, y)),
            down=page.mouse.down,
            up=page.mouse.up,
            wheel=page.mouse.wheel,
        )

    def point(self, x: float, y: float) -> tuple[float, float]:
        box = self.element.bounding_box()
        if not box:
            raise RuntimeError("The active frame is no longer visible")
        dx, dy = self.element.evaluate("e => [e.clientLeft, e.clientTop]")
        return x + box["x"] + dx, y + box["y"] + dy

    def screenshot(self, clip: dict) -> bytes:
        x, y = self.point(clip["x"], clip["y"])
        return self.page.screenshot(clip={**clip, "x": x, "y": y})

    def check(self, text: str) -> None:
        if any(secret in text for secret in self.secrets):
            raise ValueError("A credential appeared in task content")

    def wait_for_function(self, expression: str, *, arg: str | bool) -> JSHandle:
        self.element = self.page.wait_for_selector('iframe[name="gsft_main"]:visible')
        frame = self.element.content_frame()
        if not frame:
            raise RuntimeError("Missing WorkArena frame")
        handle = frame.wait_for_function(expression, arg=arg)
        self.check(json.dumps(handle.evaluate("s => s.view"), ensure_ascii=False))
        return handle


def messages(trajectory: dict) -> list[dict]:
    if trajectory["status"] == "done" and trajectory["steps"][-1]["action"].get("op") == "DONE":
        answer = trajectory["steps"][-1]["action"].get("value")
        if isinstance(answer, str) and answer.strip():
            return [{"role": "assistant", "message": answer}]
    return []


def run(task_id: str, seed: int, policy: str) -> dict:
    cls = TASKS[task_id]
    instance = SNowInstance()
    task = cls(seed=seed, instance=instance)

    def restrict(route: Route) -> None:
        if urlsplit(route.request.url)[:2] == urlsplit(instance.snow_url)[:2]:
            route.continue_()
        else:
            route.abort()

    with sync_playwright() as pw, pw.chromium.launch() as engine, TemporaryDirectory() as work:
        context = engine.new_context(viewport=task.viewport, accept_downloads=False, service_workers="block")
        context.route("**/*", restrict)
        page = context.new_page()
        with ExitStack() as cleanup:
            # Form and catalog overrides in 0.5.3 remove records but omit the base user cleanup.
            if TASK_CATEGORY_MAP[task_id] in ("form", "service catalog"):
                cleanup.callback(AbstractServiceNowTask.teardown, task)
            cleanup.callback(task.teardown)
            goal, _ = task.setup(page)
            frame = ServiceNowFrame(
                page, (instance.snow_credentials[1], task.instance.snow_credentials[1], os.environ["HF_TOKEN"])
            )
            frame.check(goal)
            trace = interact(frame, goal + "\nFor questions, give the answer in DONE.value.", policy, Path(work))
            reward, terminal, _, _ = task.validate(page, messages(trace))
            return dict(
                task=task_id,
                seed=seed,
                policy=policy,
                model=MODEL,
                status=trace["status"],
                passed=bool(terminal and reward == 1),
                actions=len(trace["steps"]),
                calls=len(trace["usage"]),
                cost=sum(turn["cost"] for turn in trace["usage"]),
                unchanged=sum(step["outcome"] == "no visible change" for step in trace["steps"]),
            )


if __name__ == "__main__":
    Path("/tmp/summary.json").write_text(json.dumps(run(sys.argv[1], int(sys.argv[2]), sys.argv[3])))
