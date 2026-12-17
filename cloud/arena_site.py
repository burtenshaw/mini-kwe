"""The application lives in a separate private job with no evaluator, volumes or tokens."""

import os
import time
from dataclasses import dataclass
from urllib.parse import urljoin

from playwright.sync_api import Browser as Engine
from playwright.sync_api import BrowserContext, Page, Playwright, Request
from playwright.sync_api import Error as PageError

from minikwe.browser import Browser, Screen
from minikwe.web import prediction_from


@dataclass(frozen=True)
class Site:
    port: int
    home: str
    header: str
    fixture_user: str

    @property
    def origin(self) -> str:
        return f"http://localhost:{self.port}"

    @property
    def base(self) -> str:
        return self.origin + self.home

    def engine(self, pw: Playwright) -> Engine:
        app = os.environ.get("HF_NETWORK_GROUP_PREFIX", "") + "app"
        return pw.chromium.launch(
            args=[
                f"--host-resolver-rules=MAP localhost:{self.port} {app}:80,MAP * ~NOTFOUND",
                "--disable-background-networking",
            ]
        )

    def context(self, browser: Engine, *, record: bool = True) -> BrowserContext:
        ctx = browser.new_context(
            viewport=dict(width=1280, height=900),
            service_workers="block",
            accept_downloads=False,
            extra_http_headers={self.header: self.fixture_user},
            record_har_path="browser.har" if record else None,
            record_har_mode="full",
            record_har_content="embed",
        )
        ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(self.origin + "/") else r.abort())
        ctx.route_web_socket("**/*", lambda ws: ws.close())
        return ctx


# Public synthetic accounts distributed with WebArena-Verified.
SITES = {
    "shopping_admin": Site(7780, "/admin", "X-M2-Admin-Auto-Login", "admin:admin1234"),
    "shopping": Site(7770, "", "X-M2-Customer-Auto-Login", "emma.lopez@gmail.com:Password.123"),
    "reddit": Site(9999, "", "X-Postmill-Auto-Login", "MarvelsGrantMan136:test1234"),
}


# Magento renders forms and grids after the document loads and covers them until they are ready.
SETTLE = """deadline => Date.now() > deadline || ![...document.querySelectorAll(
  '.loading-mask,.admin__data-grid-loading-mask,.admin__form-loading-mask,[data-role="spinner"]')]
  .some(e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden')"""


STATUSES = {
    "SUCCESS",
    "NOT_FOUND_ERROR",
    "ACTION_NOT_ALLOWED_ERROR",
    "PERMISSION_DENIED_ERROR",
    "DATA_VALIDATION_ERROR",
    "UNKNOWN_ERROR",
}


def response(action: dict) -> object:
    """The response object in DONE, also when the model encoded it as a JSON string."""
    value = action if "task_type" in action else action.get("value")
    return prediction_from(value) or value if isinstance(value, str) else value


class ArenaBrowser(Browser):
    """Wait for navigation and app requests without exposing their contents to the policy."""

    def __init__(self, tab: Page, origin: str):
        super().__init__(tab)
        self.origin = origin
        self.pending: set[Request] = set()
        self.pages: list[dict] = []
        self.new_tab: Page | None = None
        tab.context.on("request", self.request)
        tab.context.on("requestfinished", lambda req: self.pending.discard(req))
        tab.context.on("requestfailed", lambda req: self.pending.discard(req))
        tab.context.on("page", self.opened)

    def opened(self, tab: Page) -> None:
        self.new_tab = tab

    def request(self, req: Request) -> None:
        if req.resource_type in ("document", "xhr", "fetch"):
            self.pending.add(req)

    def observe(self) -> Screen:
        if self.new_tab is not None:
            self.tab = self.new_tab
            self.new_tab = None
        if self.tab.is_closed():
            pages = self.tab.context.pages
            self.tab = pages[-1] if pages else self.tab.context.new_page()
        tab = self.tab
        until = time.monotonic() + 10
        while self.pending and time.monotonic() < until:
            tab.wait_for_timeout(120)
        tab.wait_for_load_state("domcontentloaded")
        tab.wait_for_function(SETTLE, arg=time.time() * 1000 + 20000, polling=250, timeout=60000)
        screen = super().observe()
        tabs = tab.context.pages
        if len(tabs) > 1:
            names = [f"[{i}] {'current ' if page == tab else ''}{page.title()[:80]}" for i, page in enumerate(tabs, 1)]
            screen.body = 'Tabs ({"op":"SWITCH","id":"number"}): ' + " | ".join(names) + "\n" + screen.body
        self.pages.append(dict(url=tab.url, title=tab.title(), fingerprint=screen.fingerprint))
        return screen

    def perform(self, action: dict) -> str:
        if action.get("op") == "DONE":
            value = response(action)
            if not isinstance(value, dict):
                return "invalid final response. Put the RESPONSE JSON object in value"
            if value.get("status") not in STATUSES:
                return "invalid status. Use one of " + ", ".join(sorted(STATUSES))
            if str(value.get("task_type")).upper() not in ("RETRIEVE", "MUTATE", "NAVIGATE"):
                return "invalid task_type. Use RETRIEVE, MUTATE or NAVIGATE"
        if action.get("op") == "GOTO":
            url = urljoin(self.tab.url, str(action.get("value") or action.get("url") or ""))
            if url != self.origin and not url.startswith(self.origin + "/"):
                return "choose a URL on this site"
            self.tab.goto(url, wait_until="domcontentloaded", timeout=90000)
            return "executed"
        if action.get("op") == "BACK":
            return "executed" if self.tab.go_back(wait_until="domcontentloaded", timeout=90000) else "no earlier page"
        if action.get("op") == "SWITCH":
            for i, tab in enumerate(self.tab.context.pages, 1):
                if str(action.get("id")) == str(i):
                    self.tab = tab
                    tab.bring_to_front()
                    return "executed"
            return "invalid tab"
        try:
            return super().perform(action)
        except PageError:
            # A click can close its own tab. Any other browser failure still ends the trial.
            if not self.tab.is_closed():
                raise
            return "executed"
