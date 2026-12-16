"""Small adapters for mail and spreadsheet operations on a supplied, scoped API."""

import base64
import json
import re
from collections import Counter
from collections.abc import Callable
from email.message import EmailMessage
from email.policy import SMTP
from urllib.parse import quote

from minikwe.agent import tool

MAIL = tool(
    "send_email",
    "Send a plain-text Gmail message once. Use exact addresses (comma-separated), no encoding. Use api_fetch for threads or attachments.",
    to="string",
    subject="string",
    body="string",
)
CELLS = tool(
    "write_cells",
    "Update a rectangular range with literal values in Google Sheets. Read first. Supply a spreadsheet id, tab name, top-left cell (A1), and 2D array of rows.",
    spreadsheet="string",
    tab="string",
    start="string",
    rows="array",
)
CELLS["function"]["parameters"]["properties"]["rows"]["items"] = {"type": "array", "items": {}}
RECALL = tool(
    "recall",
    "Find a literal string across earlier API responses, even truncated parts. Returns numbered excerpts. Blank term lists requests. Offset starts at zero.",
    term="string",
    offset="integer",
)


def mail(args: dict) -> dict:
    msg = EmailMessage(policy=SMTP)
    msg["To"] = args["to"]
    msg["Subject"] = args["subject"]
    msg.set_content(args["body"], cte="8bit")
    return dict(
        method="POST",
        url="https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
        body={"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()},
    )


class Workflow:
    def __init__(self, tools: list[dict], execute: Callable, *, ledger: bool, guard: bool = False, watch: bool = False):
        self.tools = [*tools, MAIL, CELLS] + ([RECALL] if ledger else [])
        if guard:
            self.tools.append(
                tool(
                    "changes",
                    "List earlier attempted updates and their API receipts, including failures. Verify actual state with a read.",
                )
            )
        self.watch = watch
        self.reads: Counter[str] = Counter()
        self.searches = 0
        self.guard = guard
        self.errors: set[str] = set()
        self.changes: list[str] = []
        self.call = execute
        self.ledger = ledger
        self.responses: list[tuple[str, str]] = []
        self.sent: set[str] = set()

    def recall(self, term: str, offset: int) -> str:
        if not isinstance(term, str) or not isinstance(offset, int) or offset < 0:
            return "Use a string and nonnegative integer offset."
        hits = []
        for i, (request, response) in enumerate(self.responses, 1):
            if not term:
                hits.append(f"{i} {request}")
                continue
            for match in re.finditer(re.escape(term), response, re.I):
                hits.append(f"{i} …{response[max(0, match.start() - 150) : match.end() + 260]}…")
                if len(hits) >= offset + 25:
                    break
            if len(hits) >= offset + 25:
                break
        return "\n".join(hits[offset : offset + 25]) or "No matches."

    def cycling(self, name: str, args: dict) -> bool:
        if name == "api_search":
            self.searches += 1
        elif name == "api_fetch":
            self.searches = 0
            if str(args.get("method", "GET")).upper() not in ("GET", "HEAD"):
                self.reads.clear()
                return False
        else:
            if name in ("write_cells", "send_email"):
                self.reads.clear()
                self.searches = 0
            return False
        key = json.dumps([name, args], sort_keys=True)
        self.reads[key] += 1
        return self.reads[key] >= 3 or self.searches > 12

    def execute(self, name: str, args: dict) -> str:
        if self.watch and self.cycling(name, args):
            return "Repeated lookup paused. Use earlier records or recall. Recheck the documented path, change the filter, or address the next pending item."
        if name == "changes":
            return "\n".join(self.changes) or "No changes attempted."
        if name == "recall":
            return self.recall(args.get("term", ""), args.get("offset", 0))
        if name == "send_email":
            if any(not isinstance(args.get(k), str) or not args[k].strip() for k in ("to", "subject", "body")):
                return "Supply recipients, subject and body."
            if not re.fullmatch(r"[^\s,<>@]+@[^\s,<>@]+(?:, *[^\s,<>@]+@[^\s,<>@]+)*", args["to"]) or re.search(
                r"[\r\n]", args["subject"]
            ):
                return "Use bare email addresses and a single-line subject."
            args = mail(args)
            name = "api_fetch"
        if name == "write_cells":
            sheet, tab, start, rows = (args.get(k) for k in ("spreadsheet", "tab", "start", "rows"))
            if not all(isinstance(s, str) and s for s in (sheet, tab, start)) or not re.fullmatch(
                "[A-Za-z]+[1-9][0-9]*", start
            ):
                return "Use a sheet ID, tab and A1 start cell."
            if (
                not isinstance(rows, list)
                or not rows
                or not all(
                    isinstance(r, list)
                    and r
                    and len(r) == len(rows[0])
                    and all(isinstance(x, (str, bool, int, float)) for x in r)
                    for r in rows
                )
            ):
                return "Use a rectangular 2D array of literal cell values."
            area = f"{tab}!{start.upper()}"
            args = dict(
                method="PUT",
                url=f"https://sheets.googleapis.com/v4/spreadsheets/{quote(sheet, safe='')}/values/{quote(area, safe='!')}",
                params={"valueInputOption": "RAW"},
                body=dict(range=area, majorDimension="ROWS", values=rows),
            )
            name = "api_fetch"
        if name != "api_fetch":
            return self.call(name, args)
        request = f"{args.get('method', 'GET')} {args.get('url', '')}"
        key = json.dumps(args, sort_keys=True)
        if key in self.sent:
            return "This message was already sent. Inspect the sent messages before any new action."
        if self.guard and key in self.errors:
            return "Repeated failed request blocked. Use api_search to check the endpoint. Resolve the ID from source records or move on."
        response = self.call(name, args)
        if self.guard:
            if '"error"' in response:
                self.errors.add(key)
            if args.get("method", "GET") not in ("GET", "HEAD"):
                self.changes.append(f"{request} {response[:320]}")
                if '"error"' not in response:
                    self.errors.clear()
        if request.endswith("/messages/send") and '"id"' in response and '"error"' not in response:
            self.sent.add(key)
        if not self.ledger:
            return response
        self.responses.append((request, response))
        return f"Record {len(self.responses)}\n{response}"
