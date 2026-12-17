"""Use the published WorkArena lifecycle. Only visible frame contents reach mini-kwe."""

import json
import os
import re
import sys
import traceback
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import quote, urlsplit

import browser_upstream
from browsergym.workarena import ATOMIC_TASKS, TASK_CATEGORY_MAP
from browsergym.workarena.instance import SNowInstance
from browsergym.workarena.tasks.base import AbstractServiceNowTask
from playwright.sync_api import Error as PageError
from playwright.sync_api import JSHandle, Page, Route, sync_playwright

from minikwe.agent import MODEL
from minikwe.browser import Browser, Screen, interact
from minikwe.web import prediction_from

TASKS = {cls.get_task_id(): cls for cls in ATOMIC_TASKS if TASK_CATEGORY_MAP[cls.get_task_id()] != "menu"}
FINISH = '\nFinish with {"op":"DONE","value":"..."}. For a question, value is only the answer. Otherwise it is a short note.'
MOVED = ("executed", "no visible change", "finished")
SECRETS: list[str] = []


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
        for attempt in range(4):
            self.element = self.page.wait_for_selector('iframe[name="gsft_main"]:visible')
            frame = self.element.content_frame()
            if not frame:
                raise RuntimeError("Missing WorkArena frame")
            try:
                frame.wait_for_load_state("load")
                handle = frame.wait_for_function(expression, arg=arg)
                break
            except PageError:
                # A navigation can replace the frame or its document while it is being read.
                if attempt == 3:
                    raise
                self.page.wait_for_timeout(1500)
        self.check(json.dumps(handle.evaluate("s => s.view"), ensure_ascii=False))
        return handle


class ServiceNowBrowser(Browser):
    """ServiceNow forms can reload their frame after a read. Reread, and reject an action that lost its page."""

    def observe(self) -> Screen:
        for attempt in range(3):
            try:
                return super().observe()
            except PageError:
                if attempt == 2:
                    raise
                self.tab.wait_for_timeout(1500)

    def perform(self, action: dict) -> str:
        try:
            return super().perform(action)
        except PageError as error:
            if "context was destroyed" not in str(error) and "detached" not in str(error):
                raise
            return "the page changed before the action. Check the current page"


def reply(trajectory: dict) -> str:
    """The accepted DONE value as message text. The shell may instead save a DONE object or plain text."""
    done = [s["action"] for s in trajectory["steps"] if s["outcome"] == "finished"]
    text = trajectory.get("answer") or ""
    if done:
        value = done[-1].get("value", "")
    elif (saved := prediction_from(text)).get("op") == "DONE":
        value = saved.get("value", "")
    else:
        value = text
    return value.strip() if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def labels(trajectory: dict) -> dict:
    """Counts over fixed vocabularies only. Values, page text and model output never leave the job."""
    steps = trajectory["steps"]
    return dict(
        outcomes=Counter(s["outcome"] if s["outcome"] in MOVED else "rejected" for s in steps),
        ops=Counter(op if re.fullmatch("[A-Z]{1,12}", op := str(s["action"].get("op"))) else "other" for s in steps),
    )


def run(task_id: str, seed: int, policy: str, state: dict) -> None:
    cls = TASKS[task_id]
    instance = SNowInstance()
    SECRETS.extend([instance.snow_url, *instance.snow_credentials, os.environ["HF_TOKEN"]])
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
            state["stage"] = "episode"
            driver = ServiceNowBrowser(frame)
            if policy == "upstreamkeep":
                trace = browser_upstream.run(frame, goal + FINISH, Path(work), policy=policy, driver=driver, suite="arena")
            else:
                trace = interact(frame, goal + FINISH, policy, Path(work), driver=driver)
            state["stage"] = "validate"
            answer = reply(trace)
            reward, terminal, _, _ = task.validate(page, [{"role": "assistant", "message": answer}] if answer else [])
            state.update(
                status=trace["status"],
                passed=bool(terminal and reward == 1),
                answered=bool(answer),
                actions=len(trace["steps"]),
                calls=len(trace["usage"]),
                cost=sum(turn["cost"] for turn in trace["usage"]),
                tokens=sum(turn["total_tokens"] for turn in trace["usage"]),
                stage="teardown",
                **labels(trace),
            )
    state["stage"] = "done"


if __name__ == "__main__":
    task_id, seed, policy = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    state = dict(task=task_id, seed=seed, policy=policy, model=MODEL, stage="setup")
    try:
        run(task_id, seed, policy, state)
    except Exception as error:  # Only the class and code location are kept. Messages can name the instance.
        state["error"] = type(error).__name__
        frames = traceback.extract_tb(error.__traceback__)
        ours = [f for f in frames if "/tmp/cloud/" in f.filename or "/tmp/src/" in f.filename]
        state["where"] = [f"{Path(f.filename).name}:{f.lineno}:{f.name}" for f in ours[-3:] + frames[-1:]]
        detail = str(error)
        for secret in SECRETS:
            detail = detail.replace(secret, "<redacted>") if secret else detail
        # Printed in this job's log for diagnosis only. The study runner never stores it.
        state["detail"] = re.sub(r"https?://\S+", "<url>", detail)[:300]
    Path("/tmp/summary.json").write_text(json.dumps(state))
