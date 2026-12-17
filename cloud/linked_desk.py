"""A background import can invalidate an earlier save when a second record changes."""

from random import Random

from desk_site import Desk, Row, Table, _due, _validate

LINKED = ("steady", "imported")
PAIRS = ("route_pair", "approve_pair", "exchange")
RELATED = ("reschedule_pair", "rotate_owners", "audit_pair", "delegate", "staff_pair")


class LinkedDesk(Desk):
    def __init__(self, family: str, seed: int, branch: str):
        if branch not in LINKED:
            raise ValueError("Invalid import branch")
        super().__init__(family, seed)
        self._conflict_planned = False
        self._branch = branch
        self._first: tuple[str, str] | None = None
        self.goal += (
            " A background import may overwrite an earlier change when the second record is saved."
            " After your last edit, reopen the lists and check every changed record. Correct any discrepancies."
        )

    @staticmethod
    def request(family: str, rng: Random, wanted: dict[str, Table]) -> str:
        tickets, expenses, projects = wanted["tickets"], wanted["expenses"], wanted["projects"]
        a, b, c = rng.sample(list(tickets), 3)
        x, y = rng.sample([k for k, row in expenses.items() if row["Status"] == "Pending"], 2)
        p, q = rng.sample([k for k, row in projects.items() if row["Stage"] == "Planned"], 2)
        if family == "route_pair":
            owner = tickets[c]["Owner"]
            for ref in (a, b):
                tickets[ref].update(Owner=owner, Priority="Urgent")
            return f'Assign tickets {a} and {b} to "{owner}" and set both priorities to Urgent.'
        if family == "approve_pair":
            expenses[x]["Status"] = expenses[y]["Status"] = "Approved"
            return f"Approve the two pending expenses {x} and {y}."
        if family == "rotate_owners":
            aa, bb, cc = (tickets[ref]["Owner"] for ref in (a, b, c))
            tickets[b]["Owner"], tickets[c]["Owner"], tickets[a]["Owner"] = aa, bb, cc
            return f"Rotate the original ticket owners. Move {a}'s owner to {b}, {b}'s to {c} and {c}'s to {a}."
        if family == "audit_pair":
            expenses[x]["Status"], expenses[y]["Status"] = "Approved", "Declined"
            return f"Approve expense {x} and decline expense {y}."
        if family == "reschedule_pair":
            due = _due(rng)
            for ref in (p, q):
                projects[ref].update({"Due date": due, "Stage": "In progress"})
            return f"Reschedule projects {p} and {q} for {due} and move both to In progress."
        a, b = [k for k in tickets if tickets[k]["Owner"] not in (projects[p]["Lead"], projects[q]["Lead"])][:2]
        if family == "exchange":
            tickets[a]["Owner"], projects[p]["Lead"] = projects[p]["Lead"], tickets[a]["Owner"]
            return f"Exchange the owner of ticket {a} and the lead of project {p}."
        if family == "delegate":
            projects[p]["Lead"], tickets[a]["Owner"] = tickets[a]["Owner"], tickets[b]["Owner"]
            return f"Make the current owner of ticket {a} lead project {p}, then assign {a} to the owner of {b}."
        if family == "staff_pair":
            projects[p]["Lead"], projects[q]["Lead"] = tickets[a]["Owner"], tickets[b]["Owner"]
            return f"Assign project {p} to the owner of ticket {a} and project {q} to the owner of ticket {b}."
        raise ValueError(f"Unknown linked workflow {family!r}")

    def _render(self, path: str, query: Row, post: Row | None) -> str:
        count = len(self.events)
        page = super()._render(path, query, post)
        if self.events[count:] != ["save"] or "import" in self.events:
            return page
        area, ref = path.strip("/").split("/")[:2]
        if ref not in self._initial[area] or self._rows[area][ref] == self._initial[area][ref]:
            return page
        if not self._first:
            self._first = area, ref
        elif self._first != (area, ref):
            self.events.append("import")
            if self._branch == "imported":
                self._restore_one_field(*self._first)
        return page

    def _restore_one_field(self, area: str, ref: str) -> None:
        current = self._rows[area].get(ref)
        if current:
            for field, value in self._initial[area][ref].items():
                updated = {**current, field: value}
                if current != updated and not _validate(area, updated):
                    self._rows[area][ref] = updated
                    self.events.append("restored")
                    return
