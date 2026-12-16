"""Small adapters for mail and spreadsheet operations on a supplied, scoped API."""

import base64
import json
import re
from collections import Counter
from collections.abc import Callable
from email.message import EmailMessage
from email.policy import SMTP
from urllib.parse import quote, unquote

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
REVIEW = tool(
    "review_roster",
    "Read-only. Check proposed and excluded records for duplicates and missing evidence. "
    "Returns literal mentions in prior GET replies. Use [] for an empty group. Mentions do not prove eligibility.",
    include="array",
    exclude="array",
)
for field in REVIEW["function"]["parameters"]["properties"].values():
    field["items"] = {"type": "string"}
DISCUSSION = tool(
    "read_discussion",
    "Read one listed channel (recent history and up to four reply threads) or mail thread "
    "(threadId from a message listing). Empty id shows listed IDs still to inspect. Read-only.",
    kind="string",
    id="string",
)
DISCUSSION["function"]["parameters"]["properties"]["kind"]["enum"] = ["channel", "thread"]


class Discussions:
    """Derive read targets from successful native list calls. Preserve all native responses."""

    def __init__(self, tools: list[dict], execute: Callable):
        self.tools = [*tools, DISCUSSION]
        self.call = execute
        self.listed: dict[str, dict[str, str]] = {"channel": {}, "thread": {}}
        self.opened: set[tuple[str, str]] = set()

    def execute(self, name: str, args: dict) -> str:
        if name == "read_discussion":
            return self.read(args.get("kind"), args.get("id"))
        reply = self.call(name, args)
        if name == "api_fetch" and args.get("method") == "GET" and reply.startswith("{"):
            self.observe(args, reply)
        return reply

    def observe(self, args: dict, reply: str) -> None:
        url = str(args.get("url", "")).split("?")[0]
        base, _, route = url.rpartition("/")
        if route in ("conversations.list", "users.conversations", "messages", "threads"):
            data = json.loads(reply)
            for name, kind, key in (
                ("channels", "channel", "id"),
                ("messages", "thread", "threadId"),
                ("threads", "thread", "id"),
            ):
                for item in data.get(name) or []:
                    if isinstance(item, dict) and isinstance(item.get(key), str) and item[key] not in ("", ".", ".."):
                        self.listed[kind][item[key]] = base
        elif route == "conversations.history" and '"error"' not in reply:
            if isinstance(args.get("params"), dict) and isinstance(args["params"].get("channel"), str):
                self.opened.add(("channel", args["params"]["channel"]))
        elif base.endswith("/threads") and '"error"' not in reply:
            self.opened.add(("thread", unquote(route)))

    def read(self, kind: str, key: str) -> str:
        if kind not in ("channel", "thread") or not isinstance(key, str):
            return "Use kind channel or thread and a string id."
        if not key:
            return json.dumps([k for k in self.listed[kind] if (kind, k) not in self.opened])
        if key not in self.listed[kind]:
            return "Choose an ID from a native channel, message or thread list."
        base = self.listed[kind][key]

        def get(path: str, **params) -> dict:
            reply = self.call("api_fetch", dict(method="GET", url=f"{base}/{path}", params=params))
            return json.loads(reply) if reply.startswith("{") else {"error": reply}

        if kind == "thread":
            data = get("threads/" + quote(key, safe=""))
            roots = []
        else:
            data = get("conversations.history", channel=key, limit=40)
            roots = [m["ts"] for m in data.get("messages", []) if m.get("reply_count") and m.get("ts")]
        if "error" not in data:
            self.opened.add((kind, key))
        replies = [get("conversations.replies", channel=key, ts=ts, limit=20) for ts in roots[:4]]
        return json.dumps(
            dict(reads=1 + len(replies), remaining_roots=roots[4:], history=data, replies=replies),
            separators=(",", ":"),
            ensure_ascii=False,
        )


class Roster:
    def __init__(self, tools: list[dict], execute: Callable):
        self.tools = [*tools, REVIEW]
        self.call = execute
        self.reads: list[str] = []

    def execute(self, name: str, args: dict) -> str:
        if name == "review_roster":
            return self.review(args.get("include"), args.get("exclude"))
        response = self.call(name, args)
        if name == "api_fetch" and args.get("method") == "GET" and '"error"' not in response:
            self.reads.append(response)
        return response

    def review(self, include: list[str], exclude: list[str]) -> str:
        if not all(
            isinstance(group, list) and all(isinstance(k, str) and k.strip() for k in group)
            for group in (include, exclude)
        ) or not (include or exclude):
            return "Supply two arrays of names or IDs, with at least one record."
        records = Counter(k.strip().lower() for k in include + exclude)
        evidence = {}
        limit = max(1, min(4, 24 // len(records)))
        for key in records:
            term = re.compile(r"(?<!\w)" + re.escape(key) + r"(?!\w)", re.I)
            mentions = [
                text[max(0, hit.start() - 90) : hit.end() + 180] for text in self.reads if (hit := term.search(text))
            ]
            evidence[key] = dict(matching_reads=len(mentions), excerpts=list(dict.fromkeys(mentions))[-limit:])
        return json.dumps(
            dict(
                included=len(include),
                excluded=len(exclude),
                repeated=[key for key, n in records.items() if n > 1],
                unseen=[key for key, item in evidence.items() if not item["matching_reads"]],
                evidence=evidence,
            ),
            ensure_ascii=False,
        )


class Catalog:
    """Keep long endpoint schemas accessible without repeating them in every search."""

    def __init__(self, tools: list[dict], execute: Callable):
        self.tools = [*tools, tool("api_schema", "Show a complete api_search result by endpoint ID.", id="string")]
        self.call = execute
        self.endpoints: dict[str, dict] = {}

    def execute(self, name: str, args: dict) -> str:
        if name == "api_schema":
            endpoint = self.endpoints.get(str(args.get("id", "")))
            return json.dumps(endpoint) if endpoint else "Use an endpoint ID from api_search."
        response = self.call(name, args)
        if name != "api_search" or not response.startswith("{"):
            return response
        data = json.loads(response)
        if not data.get("results"):
            return response
        self.endpoints.update((hit["id"], hit) for hit in data["results"])
        data["results"][2:] = [
            {k: hit[k] for k in ("id", "method", "url", "description")} for hit in data["results"][2:]
        ]
        return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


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
