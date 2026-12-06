"""Incident service read tools: ``im.*`` (MPC001-174, MPC001-175 requirement 1; guardrails MPC001-169).

Procedures and codes: ``docs/webos/im/im.md`` §3 and §8, ``docs/webos/im/im.INSTRUCTIONS.md``.

* Tickets and their comments need the webos ``Ticket`` right (``TicketComment`` is guarded by ``Ticket``);
  product and component names are shown only with ``ReleasedProduct`` / ``ProductComponent`` view rights,
  otherwise only their handles (MPC001-061: equal to or stricter than webos).
* The workflow (types, states, categories, transitions) is the MPC001-171 decision of 2026-12-06, recorded in
  ``im.md`` §3. A ticket whose type is not one of the five, or whose status is not a state of its type, has
  no transitions: nothing is guessed (``im.md`` §8 rule 6).
* Built on today's schema (MPC001-172 not yet migrated): no impact, urgency, category, group, caller,
  channel, SLA or comment visibility. Full-text search (requirement 3) needs an FTS5 table, a schema
  change, so ``text`` is a substring match and :func:`similarity` ranks by shared words.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, Field

from cerp.auth.authorize import Caller
from cerp.protocol.args import FreeText, HandleText, ShortText
from cerp.protocol.errors import NotFound
from cerp.tools.context import (
    CursorText,
    DateText,
    Guard,
    Reads,
    Registrar,
    ToolContext,
    handle,
    like,
    record_id,
)
from cerp.tools.labels import (
    PRIORITY,
    TICKET_CLOSED,
    TICKET_SEVERITY,
    TICKET_STATUS,
    TICKET_TYPE,
    with_labels,
)

TICKET: Final = Guard("tickets", model_key="objects/support/ticket")
COMMENT: Final = Guard("ticket comments", model_key="objects/support/ticket_comment")
PRODUCT: Final = Guard("released products", model_key="objects/support/released_product")
COMPONENT: Final = Guard("product components", model_key="objects/support/product_component")
WATCHERS: Final = Guard("ticket watchers", privilege="Ticket")  # ticket_subscribers has no model of its own

TICKET_COLUMNS: Final = (
    "id",
    "short_name",
    "description",
    "creation_time",
    "modification_time",
    "status",
    "type",
    "priority",
    "severity",
    "due_date",
    "released_product_id",
    "product_component_id",
    "owner_id",
    "owner",
    "entered_by_id",
    "entered_by",
    "account_id",
)
READS: Final[Reads] = {
    ("im", "tickets"): TICKET_COLUMNS,
    ("im", "released_products"): ("id", "name", "status"),
    ("im", "product_components"): ("id", "name", "released_product_id"),
    ("im", "ticket_comments"): ("id", "ticket_id", "creation_time", "owner_id", "owner", "body", "source"),
    ("im", "ticket_links"): ("id", "link_type", "linked_from", "linked_to"),
    ("im", "ticket_subscribers"): ("id", "ticket_id", "email"),
}
GUARDS: Final = (TICKET, COMMENT, PRODUCT, COMPONENT)

LINK_CONTAINS: Final = 1  # ticket_links.link_type: umbrella contains child (im.md §3.6)
SECTION: Final = 200
SIMILAR_SCAN: Final = 2000  # most recent open tickets compared by find_similar
DUPLICATE_SCORE: Final = 0.5  # create_ticket stops for a candidate at least this similar

# ---------------------------------------------------------------- workflow (MPC001-171, decided 2026-12-06)

OPEN, IN_PROGRESS, ON_HOLD, RESOLVED, CLOSED = "open", "in progress", "on hold", "resolved", "closed"
CATEGORIES: Final = (OPEN, IN_PROGRESS, ON_HOLD, RESOLVED, CLOSED)
CATEGORY: Final[Mapping[int, str]] = {
    1000: OPEN,
    1500: IN_PROGRESS,
    2000: IN_PROGRESS,
    3000: IN_PROGRESS,
    1700: ON_HOLD,
    4000: RESOLVED,
    4500: RESOLVED,
    5000: CLOSED,
}
LADDER_TYPES: Final = frozenset({100, 200})  # Defect, Enhancement
SERVICE_TYPES: Final = frozenset({300, 400, 500})  # Incident, Service Request, Problem


@dataclass(frozen=True)
class Workflow:
    names: Mapping[int, str]
    moves: Mapping[int, tuple[int, ...]]


LADDER: Final = Workflow(
    names={1000: "Open", 2000: "Fixed", 3000: "Reviewed", 4000: "Tested", 5000: "Closed"},
    # Forward, steps may be skipped (im.md §3.1); back to Open when a fix fails. Closed is terminal.
    moves={
        1000: (2000, 3000, 4000, 5000),
        2000: (1000, 3000, 4000, 5000),
        3000: (1000, 4000, 5000),
        4000: (1000, 5000),
        5000: (),
    },
)
SERVICE: Final = Workflow(
    names={1000: "New", 1500: "In Progress", 1700: "On Hold", 4500: "Resolved", 5000: "Closed"},
    moves={
        1000: (1500, 1700, 4500, 5000),
        1500: (1700, 4500, 5000),
        1700: (1500, 4500, 5000),
        4500: (1500, 5000),  # reopen, or close
        5000: (),
    },
)


def workflow(ticket_type: Any) -> Workflow | None:
    t = as_int(ticket_type)
    if t in LADDER_TYPES:
        return LADDER
    if t in SERVICE_TYPES:
        return SERVICE
    return None


def state_name(ticket_type: Any, status: Any) -> str | None:
    wf = workflow(ticket_type)
    return wf.names.get(as_int(status)) if wf else None


def needs(target: int, current: int) -> list[str]:
    """What a move to ``target`` requires (MPC001-175 requirement 2)."""
    out: list[str] = []
    if CATEGORY.get(target) == ON_HOLD:
        out.append("reason")
    if CATEGORY.get(target) == RESOLVED:
        out.append("resolution")
    if target == TICKET_CLOSED:
        out.append("confirm_token")
        if CATEGORY.get(current) != RESOLVED:
            out.append("resolution")  # closing an unresolved ticket records why
    return out


def transitions(ticket_type: Any, status: Any) -> list[dict[str, Any]]:
    """The states a ticket may move to from its current one, with what each move requires."""
    wf = workflow(ticket_type)
    current = as_int(status)
    if wf is None or current not in wf.moves:
        return []
    return [
        {
            "status": s,
            "state": wf.names[s],
            "category": CATEGORY[s],
            "requires": needs(s, current),
            **(
                {"warning": "the ticket is not resolved"}
                if s == TICKET_CLOSED and CATEGORY.get(current) != RESOLVED
                else {}
            ),
        }
        for s in wf.moves[current]
    ]


def category_states(category: str) -> list[int]:
    return sorted(s for s, c in CATEGORY.items() if c == category)


# ---------------------------------------------------------------- similarity (MPC001-174 requirement 4)

_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_STOP: Final = frozenset(
    [
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "when",
        "not",
        "are",
        "was",
        "can",
        "cannot",
        "does",
        "into",
        "after",
        "before",
        "over",
        "under",
        "has",
        "have",
        "had",
        "but",
        "all",
        "any",
        "its",
        "our",
        "you",
        "your",
        "their",
        "there",
        "them",
        "then",
        "than",
        "will",
        "would",
        "should",
        "could",
        "som",
        "det",
        "den",
        "der",
        "ikke",
        "med",
        "til",
        "fra",
    ]
)
_MIN_WORD: Final = 3


def words(text: str | None) -> frozenset[str]:
    """Significant words: lower-cased letters and digits, at least three characters, no stop words."""
    if not text:
        return frozenset()
    return frozenset(w for w in _WORD.findall(text.casefold()) if len(w) >= _MIN_WORD and w not in _STOP)


def _dice(a: frozenset[str], b: frozenset[str]) -> float:
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def similarity(
    title: str, description: str | None, other_title: str | None, other_description: str | None
) -> tuple[float, list[str]]:
    """A score in [0, 1] and the shared words. An identical title (ignoring case and spacing) scores 1."""
    if " ".join(title.casefold().split()) == " ".join((other_title or "").casefold().split()):
        return 1.0, sorted(words(title))
    mine, theirs = words(title), words(other_title)
    score = _dice(mine, theirs)
    shared = mine & theirs
    body = words(description)
    if body:
        their_all = theirs | words(other_description)
        score = 0.75 * score + 0.25 * _dice(mine | body, their_all)
        shared |= (mine | body) & their_all
    return round(min(score, 1.0), 3), sorted(shared)


# ---------------------------------------------------------------- SQL (constant; values bound)

TICKET_ROW: Final = """
SELECT id, short_name, description, creation_time, modification_time, status, type, priority, severity,
       due_date, released_product_id, product_component_id, owner_id, owner, entered_by_id, entered_by,
       account_id
FROM tickets WHERE id = ?
"""
_PRODUCT = "SELECT id, name FROM released_products WHERE id = ?"
_COMPONENT = "SELECT id, name FROM product_components WHERE id = ?"
_COMMENTS = """
SELECT id, creation_time, owner_id, owner, body, source
FROM ticket_comments WHERE ticket_id = ? ORDER BY creation_time, id LIMIT ?
"""
_PARENTS = """
SELECT t.id, t.short_name, t.status, t.type FROM ticket_links l JOIN tickets t ON t.id = l.linked_from
WHERE l.linked_to = ? AND l.link_type = 1 ORDER BY t.id LIMIT ?
"""
_CHILDREN = """
SELECT t.id, t.short_name, t.status, t.type FROM ticket_links l JOIN tickets t ON t.id = l.linked_to
WHERE l.linked_from = ? AND l.link_type = 1 ORDER BY t.id LIMIT ?
"""
_WATCHERS = "SELECT email FROM ticket_subscribers WHERE ticket_id = ? ORDER BY id LIMIT ?"
_SEARCH = """
SELECT id, short_name, status, type, priority, severity, due_date, released_product_id, product_component_id,
       owner_id, owner, account_id, creation_time, modification_time
FROM tickets
WHERE (:type IS NULL OR type = :type)
  AND (:status IS NULL OR status = :status)
  AND (:states IS NULL OR status IN (SELECT value FROM json_each(:states)))
  AND (:open_only = 0 OR IFNULL(status, 0) <> 5000)
  AND (:priority IS NULL OR priority = :priority)
  AND (:severity IS NULL OR severity = :severity)
  AND (:product_id IS NULL OR released_product_id = :product_id)
  AND (:component_id IS NULL OR product_component_id = :component_id)
  AND (:owner_id IS NULL OR owner_id = :owner_id)
  AND (:reporter_id IS NULL OR entered_by_id = :reporter_id)
  AND (:account_id IS NULL OR account_id = :account_id)
  AND (:text IS NULL OR short_name LIKE :text ESCAPE '\\' OR description LIKE :text ESCAPE '\\')
  AND (:created_from IS NULL OR substr(creation_time, 1, 10) >= :created_from)
  AND (:created_to IS NULL OR substr(creation_time, 1, 10) <= :created_to)
  AND (:updated_from IS NULL OR substr(IFNULL(modification_time, creation_time), 1, 10) >= :updated_from)
  AND (:updated_to IS NULL OR substr(IFNULL(modification_time, creation_time), 1, 10) <= :updated_to)
ORDER BY
  CASE WHEN :sort = 'due' THEN IFNULL(due_date, '9999') END,
  CASE WHEN :sort = 'priority' THEN IFNULL(priority, 0) END DESC,
  CASE WHEN :sort = 'updated' THEN IFNULL(modification_time, creation_time) END DESC,
  CASE WHEN :sort = 'created' THEN creation_time END DESC,
  id DESC
LIMIT :limit OFFSET :offset
"""
SIMILAR_CANDIDATES: Final = """
SELECT id, short_name, description, status, type, released_product_id
FROM tickets
WHERE IFNULL(status, 0) <> 5000 AND (:product_id IS NULL OR released_product_id = :product_id)
ORDER BY id DESC LIMIT :limit
"""


# ---------------------------------------------------------------- results


class TicketPage(BaseModel):
    tickets: list[dict[str, Any]]
    next_cursor: str | None = Field(description="Pass to the same call for the next page; null at the end")


class TicketDetail(BaseModel):
    ticket: dict[str, Any]
    comments: list[dict[str, Any]] = Field(default_factory=list)
    parents: list[dict[str, Any]] = Field(default_factory=list, description="Umbrella tickets containing it")
    children: list[dict[str, Any]] = Field(default_factory=list, description="Tickets it contains")
    watchers: list[str] = Field(default_factory=list, description="Subscribed e-mail addresses")
    transitions: list[dict[str, Any]] = Field(default_factory=list)


class Similar(BaseModel):
    ticket: dict[str, Any]
    score: float = Field(description="0 to 1; 1 is an identical title")
    reason: str


class SimilarResult(BaseModel):
    similar: list[Similar]


class TransitionList(BaseModel):
    ticket: dict[str, Any]
    transitions: list[dict[str, Any]] = Field(
        description="Allowed moves: status code, state name, category and what the move requires"
    )
    message: str | None = None


# ---------------------------------------------------------------- shared helpers (also used by im_write)


def as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def summary(row: Mapping[str, Any]) -> dict[str, Any]:
    """A ticket row with its handle, labels, state and category; foreign keys as handles."""
    out = dict(row)
    out["handle"] = handle("im", "ticket", out["id"])
    if "released_product_id" in out:
        out["product"] = handle("im", "released_product", out.pop("released_product_id"))
    if "product_component_id" in out:
        out["component"] = handle("im", "product_component", out.pop("product_component_id"))
    if "account_id" in out:
        out["account"] = handle("crm", "account", out.pop("account_id"))
    if "status" in out:
        out["state"] = state_name(out.get("type"), out["status"])
        out["category"] = CATEGORY.get(as_int(out["status"]))
    return with_labels(
        out, status=TICKET_STATUS, type=TICKET_TYPE, priority=PRIORITY, severity=TICKET_SEVERITY
    )


def load_ticket(ctx: ToolContext, caller: Caller, ticket: str, *, field: str = "ticket") -> dict[str, Any]:
    """The ticket row; a missing right reads as a missing ticket (MPC001-087)."""
    ctx.require_record(caller, TICKET, f"ticket {ticket}")
    row = ctx.one("im", TICKET_ROW, (record_id(ticket, "im", "ticket", field),))
    if row is None:
        raise NotFound(f"ticket {ticket} not found")
    return row


def with_names(
    ctx: ToolContext, caller: Caller, out: dict[str, Any], raw: Mapping[str, Any]
) -> dict[str, Any]:
    """Add product and component names when the caller may read them."""
    pid, cid = as_int(raw.get("released_product_id")), as_int(raw.get("product_component_id"))
    if pid and ctx.allowed(caller, PRODUCT):
        found = ctx.one("im", _PRODUCT, (pid,))
        out["product_name"] = found["name"] if found else None
    if cid and ctx.allowed(caller, COMPONENT):
        found = ctx.one("im", _COMPONENT, (cid,))
        out["component_name"] = found["name"] if found else None
    return out


def rank_similar(
    rows: Iterable[Mapping[str, Any]], title: str, description: str | None, *, floor: float, limit: int
) -> list[Similar]:
    scored = []
    for r in rows:
        score, shared = similarity(title, description, r.get("short_name"), r.get("description"))
        if score >= floor:
            reason = "same title" if score == 1.0 else "shares the words " + ", ".join(shared[:8])
            ticket = summary({k: v for k, v in r.items() if k != "description"})
            scored.append((score, as_int(r["id"]), Similar(ticket=ticket, score=score, reason=reason)))
    scored.sort(key=lambda s: (-s[0], -s[1]))
    return [s[2] for s in scored[:limit]]


def _optional_id(text: str | None, model: str, field: str) -> int | None:
    return record_id(text, "im", model, field) if text else None


# ---------------------------------------------------------------- tools

TypeCode = Literal[100, 200, 300, 400, 500]
Category = Literal["open", "in progress", "on hold", "resolved", "closed"]
Words = Annotated[str, Field(min_length=1, max_length=200)]


def register(reg: Registrar, ctx: ToolContext) -> None:
    def search_tickets(
        *,
        text: ShortText | None = None,
        type: TypeCode | None = None,
        status: int | None = None,
        category: Category | None = None,
        open_only: bool = False,
        priority: int | None = None,
        severity: int | None = None,
        product: HandleText | None = None,
        component: HandleText | None = None,
        assignee_id: int | None = None,
        reporter_id: int | None = None,
        account: HandleText | None = None,
        created_from: DateText | None = None,
        created_to: DateText | None = None,
        updated_from: DateText | None = None,
        updated_to: DateText | None = None,
        sort: Literal["created", "updated", "due", "priority"] = "created",
        limit: int = 25,
        cursor: CursorText | None = None,
    ) -> TicketPage:
        """Find tickets by words in the title or description, type (100 Defect, 200 Enhancement, 300
        Incident, 400 Service Request, 500 Problem), status code or state category (open, in progress, on
        hold, resolved, closed), priority (9 Critical, 7 High, 5 Medium, 1 Low), severity (100 Low to 500
        Blocker), product (im:released_product:<id>), component (im:product_component:<id>), assignee or
        reporter webos user id, customer account (crm:account:<id>) and created/updated date ranges
        (YYYY-MM-DD). open_only leaves out Closed. Page with `cursor` (limit 1-100)."""
        caller = ctx.caller()
        ctx.require(caller, TICKET)
        args = {
            "text": text, "type": type, "status": status, "category": category, "open_only": open_only,
            "priority": priority, "severity": severity, "product": product, "component": component,
            "assignee_id": assignee_id, "reporter_id": reporter_id, "account": account,
            "created_from": created_from, "created_to": created_to, "updated_from": updated_from,
            "updated_to": updated_to, "sort": sort, "limit": limit,
        }  # fmt: skip
        size = ctx.page_size(limit)
        offset = ctx.offset("im.search_tickets", args, caller, cursor)
        rows = ctx.rows(
            "im",
            _SEARCH,
            {
                "type": type,
                "status": status,
                "states": json.dumps(category_states(category)) if category else None,
                "open_only": int(open_only),
                "priority": priority,
                "severity": severity,
                "product_id": _optional_id(product, "released_product", "product"),
                "component_id": _optional_id(component, "product_component", "component"),
                "owner_id": assignee_id,
                "reporter_id": reporter_id,
                "account_id": record_id(account, "crm", "account", "account") if account else None,
                "text": like(text) if text else None,
                "created_from": created_from,
                "created_to": created_to,
                "updated_from": updated_from,
                "updated_to": updated_to,
                "sort": sort,
                "limit": size + 1,
                "offset": offset,
            },
        )
        return TicketPage(
            tickets=[summary(r) for r in rows[:size]],
            next_cursor=ctx.next_cursor(
                "im.search_tickets", args, caller, offset=offset, limit=size, fetched=len(rows)
            ),
        )

    reg(search_tickets, "im.search_tickets", "Search tickets")

    def get_ticket(ticket: HandleText) -> TicketDetail:
        """One ticket (handle im:ticket:<id>) with its description, labels, state and category, product and
        component, comment thread, umbrella parents and children, watchers, and the states it may move to
        next (use im.transition_ticket to move it)."""
        caller = ctx.caller()
        row = load_ticket(ctx, caller, ticket)
        tid = as_int(row["id"])
        out = TicketDetail(
            ticket=with_names(ctx, caller, summary(row), row),
            parents=[summary(r) for r in ctx.rows("im", _PARENTS, (tid, SECTION))],
            children=[summary(r) for r in ctx.rows("im", _CHILDREN, (tid, SECTION))],
            transitions=transitions(row.get("type"), row.get("status")),
        )
        if ctx.allowed(caller, COMMENT):
            out.comments = [
                {**c, "handle": handle("im", "ticket_comment", c["id"])}
                for c in ctx.rows("im", _COMMENTS, (tid, SECTION))
            ]
        if ctx.allowed(caller, WATCHERS):
            out.watchers = [str(r["email"]) for r in ctx.rows("im", _WATCHERS, (tid, SECTION)) if r["email"]]
        return out

    reg(get_ticket, "im.get_ticket", "Get a ticket")

    def find_similar(
        title: Words,
        *,
        description: FreeText | None = None,
        product: HandleText | None = None,
        limit: Annotated[int, Field(ge=1, le=25)] = 5,
    ) -> SimilarResult:
        """Likely duplicates of a ticket you are about to open: open tickets (optionally in one product,
        im:released_product:<id>) whose title and description share words with `title` and `description`,
        best first, each with a score from 0 to 1 and the reason. Call this before im.create_ticket."""
        caller = ctx.caller()
        ctx.require(caller, TICKET)
        rows = ctx.rows(
            "im",
            SIMILAR_CANDIDATES,
            {"product_id": _optional_id(product, "released_product", "product"), "limit": SIMILAR_SCAN},
        )
        return SimilarResult(similar=rank_similar(rows, title, description, floor=0.2, limit=limit))

    reg(find_similar, "im.find_similar", "Find similar tickets")

    def list_transitions(ticket: HandleText) -> TransitionList:
        """The states a ticket (handle im:ticket:<id>) may move to from its current state, by its type:
        Defect and Enhancement follow Open → Fixed → Reviewed → Tested → Closed; Incident, Service Request
        and Problem follow New → In Progress ⇄ On Hold → Resolved → Closed. Each move lists what
        im.transition_ticket needs: a reason (on hold), a resolution (resolved), a confirm_token (closing)."""
        caller = ctx.caller()
        row = load_ticket(ctx, caller, ticket)
        moves = transitions(row.get("type"), row.get("status"))
        message = None
        if not moves:
            wf = workflow(row.get("type"))
            if wf is None:
                message = "this ticket's type has no workflow; set a type (100-500) before moving it"
            elif as_int(row.get("status")) == TICKET_CLOSED:
                message = "the ticket is closed"
            else:
                message = "the ticket's status is not a state of its type; it cannot be moved by cerp"
        return TransitionList(
            ticket=summary({k: v for k, v in row.items() if k != "description"}),
            transitions=moves,
            message=message,
        )

    reg(list_transitions, "im.list_transitions", "List a ticket's next states")
