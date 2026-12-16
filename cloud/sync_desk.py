"""Both branches acknowledge the same submission. Only reopening the workspace reveals its stored values."""

from desk_site import _FIELDS, Desk, Row, _validate

SYNC = ("synced", "reverted")
NOTICE = "Sync pending. These are submitted values. Check the workspace for the saved record."


def defaulted(area: str, original: Row, saved: Row) -> Row | None:
    for name, options in _FIELDS[area].items():
        choices = [original[name]] if original else options
        for value in choices:
            changed = {**saved, name: value}
            if value != saved[name] and not _validate(area, changed):
                return changed
    return None


class SyncDesk(Desk):
    def __init__(self, family: str, seed: int, branch: str):
        if branch not in SYNC:
            raise ValueError("Invalid sync outcome")
        super().__init__(family, seed)
        self._conflict_planned = False
        self._branch = branch
        self._area = ""

    def _render(self, path: str, query: Row, post: Row | None) -> str:
        if self._area:
            if post is None and path == "/" + self._area and "review" not in self.events:
                self.events.append("review")
            return super()._render(path, query, post)
        if post is None:
            return super()._render(path, query, post)
        area, key = path.strip("/").split("/")[:2]
        if key == "new":
            key = f"{area[0].upper()}-{self._next}"
        previous = self._rows[area].get(key, {})
        page = super()._render(path, query, post)
        receipt = f'<p role="status">Saved {key}.</p>'
        if receipt not in page:
            return page
        replacement = defaulted(area, previous, self._rows[area][key])
        if replacement is None:
            return page
        self.events.append("pending")
        self._area = area
        if self._branch == "reverted":
            self._rows[area][key] = replacement
            self.events.append("defaulted")
        return page.replace(receipt, f'<p role="status">Submitted {key}. {NOTICE}</p>', 1)
