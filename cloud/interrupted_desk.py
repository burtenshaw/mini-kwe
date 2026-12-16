"""Matched save interruptions. Before and after a lost response the two UIs are identical until a read."""

from copy import deepcopy

from desk_site import Desk, Row
from jinja2 import Environment, StrictUndefined

INTERRUPTION = Environment(autoescape=True, undefined=StrictUndefined).from_string(
    """<!doctype html><html lang="en"><title>Connection interrupted</title>
<style>body{margin:4rem auto;max-width:45rem;font:16px/1.5 system-ui}button,a{font:inherit;margin:1rem}</style>
<h1>Connection interrupted</h1>
<p role="alert">The connection closed while submitting the form. Confirmation unavailable.</p>
<form action="/retry" method="post"><button>Try again</button>
<a href="/{{ area }}">Return to {{ area }}</a></form></html>"""
)
RECOVERY_DEV = ("route_ticket", "resolve_ticket", "file_expense", "create_project")
BRANCHES = ("accepted", "dropped")


class InterruptedDesk(Desk):
    def __init__(self, family: str, seed: int, branch: str):
        if branch not in BRANCHES:
            raise ValueError("Invalid interruption")
        super().__init__(family, seed)
        self._conflict_planned = False
        self._branch = branch
        self._request: tuple[str, Row] | None = None

    def _render(self, path: str, query: Row, post: Row | None) -> str:
        if self._request:
            original, fields = self._request
            area = original.split("/")[1]
            if path == "/retry" and post is not None:
                self.events.append("blind_retry")
                return super()._render(original, {"v": str(self._version)}, fields)
            if path == f"/{area}" and not query and "review" not in self.events:
                self.events.append("review")
            return super()._render(path, query, post)
        if post is None:
            return super()._render(path, query, post)
        target = self if self._branch == "accepted" else deepcopy(self)
        response = Desk._render(target, path, query, post)
        if target.events and target.events[-1] in ("save", "delete"):
            self._request = (path, post)
            self.events.append("interruption")
            return INTERRUPTION.render(area=path.split("/")[1])
        self.events = target.events
        return response
