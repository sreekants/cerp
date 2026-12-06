"""Incident service write tools: ``im.*`` (MPC001-173, -175, -176, -178; guardrails MPC001-169).

Procedures: ``docs/webos/im/im.INSTRUCTIONS.md`` §2-§8 (create) and §12 (change, move, comment, watch);
codes: ``docs/webos/im/im.md`` §3 (lang.en, plus the MPC001-171 decision of 2026-12-06).

* Rights through the one authorization function (MPC001-061): ``Ticket.Add`` to create, ``Ticket.Edit`` to
  change, move or watch; comments are ``TicketComment``, guarded by ``Ticket``, so adding one needs
  ``Ticket.Add``. The reporter is always the caller (MPC001-207 requirement 3).
* Every write runs its pre-flight checks, then one ``BEGIN IMMEDIATE`` transaction, then reads the row back
  (``im.md`` §8). ``modification_time`` is touched on every ticket change; ``creation_time`` never. Deleted
  tickets (``status < 0``) read as not found.
* Write safety as for the other packs (CERP001-003): ``idempotency_key`` on every tool (added by the
  registrar), ``expected_version`` on changes and moves (the ``version`` from ``im.get_ticket``), free text
  returned as untrusted.
* Nothing is deleted (MPC001-169 requirement 3): a ticket created in error is closed with resolution
  "withdrawn". Removing a watcher would need a ``DELETE`` on ``ticket_subscribers`` and is not built.
* Confirmation (MPC001-169 requirement 6, MPC001-064): closing a ticket, and rewriting a description (there
  is no history table to keep the old text, ``im.md`` §8 rule 10), act only with a confirmation token.
* Built on today's schema, before the MPC001-172 migration: an on-hold reason or resolution code is recorded
  as a structured comment (``[On Hold: customer] …``, ``[Resolved: fixed] …``) in the same transaction; no
  impact, urgency, category, caller, channel, group, history row or comment visibility.
"""

from __future__ import annotations

import sqlite3
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, Field, StringConstraints

from cerp.auth.authorize import Caller
from cerp.data.records import clean_row, version_of
from cerp.data.security import SecurityUnavailable
from cerp.protocol.args import FREE_TEXT_MAX, HandleText
from cerp.protocol.errors import NotFound, ValidationError
from cerp.tools.context import (
    DESTRUCTIVE,
    IDEMPOTENT_WRITE,
    WRITE,
    DateText,
    Guard,
    Reads,
    Registrar,
    ToolContext,
    VersionText,
    record_id,
    require_version,
    stamp,
)
from cerp.tools.im import (
    CATEGORY,
    COMMENT,
    COMPONENT,
    DUPLICATE_SCORE,
    ON_HOLD,
    PRODUCT,
    RESOLVED,
    SIMILAR_CANDIDATES,
    SIMILAR_SCAN,
    TICKET,
    TICKET_VERSION,
    WATCHERS,
    Similar,
    as_int,
    needs,
    rank_similar,
    ticket_row,
    transitions,
    workflow,
)
from cerp.tools.labels import ON_HOLD_REASON, RESOLUTION, TICKET_CLOSED

SOURCE: Final = "claude-mcp"  # ticket_comments.source for comments written through cerp (INSTRUCTIONS §6)
NAME_MAX: Final = 128  # owner / entered_by: VARCHAR(128)
PREVIEW: Final = "Nothing changed yet. Show this to the user; call again with confirm_token to go ahead."

Title = Annotated[
    str, StringConstraints(min_length=1, max_length=80, strip_whitespace=True, pattern=r"^[^\r\n]*$")
]
"""``tickets.short_name``: one line, at most 80 characters (INSTRUCTIONS §2)."""
Body = Annotated[str, StringConstraints(min_length=1, max_length=FREE_TEXT_MAX)]
Description = Annotated[str, StringConstraints(max_length=FREE_TEXT_MAX)]
Note = Annotated[str, StringConstraints(max_length=4096)]
Email = Annotated[
    str, StringConstraints(max_length=128, strip_whitespace=True, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
]
ConfirmToken = Annotated[str, StringConstraints(max_length=512)]
TypeCode = Literal[100, 200, 250, 300, 350, 400, 500, 600]
ReasonCode = Literal[100, 200, 300, 400]
ResolutionCode = Literal[100, 200, 300, 400, 500, 600]

READS: Final[Reads] = {
    ("im", "tickets"): (
        *TICKET_VERSION, "creation_time", "modification_time", "owner", "entered_by_id", "entered_by",
        "reproducible", "release_id", "test_config_id", "case_id", "asset_id", "work_order_id",
    ),
    ("im", "released_products"): ("id", "name"),
    ("im", "product_components"): ("id", "name", "released_product_id"),
    ("im", "ticket_comments"): ("id", "ticket_id", "creation_time", "owner_id", "owner", "body", "source"),
    ("im", "ticket_links"): ("id", "link_type", "linked_from", "linked_to"),
    ("im", "ticket_subscribers"): ("id", "ticket_id", "email"),
    ("crm", "accounts"): ("id", "status"),
}  # fmt: skip
GUARDS: Final[tuple[Guard, ...]] = (TICKET, COMMENT, PRODUCT, COMPONENT)

# ---------------------------------------------------------------- SQL (constant; values bound)

TICKET_ROW: Final = """
SELECT id, short_name, description, creation_time, modification_time, status, type, priority, severity,
       due_date, released_product_id, product_component_id, owner_id, owner, entered_by_id, entered_by,
       account_id
FROM tickets WHERE id = ? AND IFNULL(status, 0) >= 0
"""
_PRODUCT = "SELECT id, name FROM released_products WHERE id = ?"
_PRODUCTS = "SELECT id, name FROM released_products ORDER BY id LIMIT 200"
_COMPONENT = "SELECT id, name FROM product_components WHERE id = ?"
_COMPONENT_OF = "SELECT released_product_id FROM product_components WHERE id = ?"
_COMPONENTS = "SELECT id, name FROM product_components WHERE released_product_id = ? ORDER BY name LIMIT 200"
_TICKET_EXISTS = "SELECT 1 FROM tickets WHERE id = ? AND IFNULL(status, 0) >= 0"
_ACCOUNT_LIVE = "SELECT 1 FROM accounts WHERE id = ? AND IFNULL(status, 0) <> -1"
_INSERT_TICKET = """
INSERT INTO tickets (
  short_name, description, creation_time, modification_time,
  status, type, priority, severity, reproducible,
  released_product_id, product_component_id,
  owner_id, owner, entered_by_id, entered_by, due_date,
  release_id, test_config_id, case_id, account_id, asset_id, work_order_id
) VALUES (
  :short_name, :description, :now, :now,
  1000, :type, 5, 100, 100,  -- Open/New; priority Medium; severity and reproducible fixed (INSTRUCTIONS §2)
  :product_id, :component_id,
  :owner_id, :owner, :entered_by_id, :entered_by, :due_date,
  0, 0, 0, :account_id, 0, 0
)
"""
_LINK_CHILD = """
INSERT INTO ticket_links (link_type, linked_from, linked_to)
SELECT 1, :parent, :child
WHERE NOT EXISTS (
  SELECT 1 FROM ticket_links WHERE linked_from = :parent AND linked_to = :child AND link_type = 1
)
"""
_UPDATE_TICKET = """
UPDATE tickets SET
  short_name = COALESCE(:short_name, short_name),
  description = CASE WHEN :set_description = 1 THEN :description ELSE description END,
  product_component_id = COALESCE(:component_id, product_component_id),
  due_date = COALESCE(:due_date, due_date),
  modification_time = :now
WHERE id = :id
"""
_SET_STATUS = "UPDATE tickets SET status = ?, modification_time = ? WHERE id = ?"
_TOUCH = "UPDATE tickets SET modification_time = ? WHERE id = ?"
_INSERT_COMMENT = """
INSERT INTO ticket_comments (ticket_id, creation_time, owner_id, owner, body, source)
VALUES (?, ?, ?, ?, ?, ?)
"""
_COMMENT_OUT = """
SELECT id, ticket_id, creation_time, owner_id, owner, body, source FROM ticket_comments WHERE id = ?
"""
_INSERT_WATCHER = """
INSERT INTO ticket_subscribers (ticket_id, email)
SELECT :ticket, :email
WHERE NOT EXISTS (SELECT 1 FROM ticket_subscribers WHERE ticket_id = :ticket AND lower(email) = lower(:email))
"""
_WATCHERS = "SELECT email FROM ticket_subscribers WHERE ticket_id = ? ORDER BY id LIMIT 200"


# ---------------------------------------------------------------- results


class Created(BaseModel):
    created: bool = False
    ticket: dict[str, Any] | None = Field(default=None, description="The new ticket as stored")
    duplicates: list[Similar] = Field(
        default_factory=list,
        description="Likely duplicates that stopped the create; show them, then call again with confirm=true",
    )


class Changed(BaseModel):
    changed: bool = Field(description="True once the change is made; false for a preview")
    ticket: dict[str, Any] = Field(description="The ticket as stored (after the change, if made)")
    comment: dict[str, Any] | None = Field(default=None, description="The comment written with the change")
    confirm_token: str | None = Field(
        default=None, description="Pass back to make the change; valid for one call by you, for ten minutes"
    )
    message: str | None = None


class CommentResult(BaseModel):
    comment: dict[str, Any]


class WatcherResult(BaseModel):
    added: bool = Field(description="False if the address was already watching")
    watchers: list[str]


# ---------------------------------------------------------------- helpers


def _name(caller: Caller) -> str:
    return (caller.display_name or caller.user_name)[:NAME_MAX]


def _one(con: sqlite3.Connection, statement: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
    row = con.execute(statement, params).fetchone()
    return clean_row(dict(row)) if row is not None else None


def _day(text: str | None) -> str | None:
    """A due date as webos timestamp text (``im.md`` §4)."""
    return f"{text} 00:00:00" if text else None


def _options(
    ctx: ToolContext, caller: Caller, guard: Guard, con: sqlite3.Connection, statement: str, *params: Any
) -> list[str] | None:
    """Valid choices for a refused value, if the caller may read them (INSTRUCTIONS §8)."""
    if not ctx.allowed(caller, guard):
        return None
    return [f"{r[0]} {r[1]}" for r in con.execute(statement, params).fetchall()]


def _check_component(
    ctx: ToolContext, caller: Caller, con: sqlite3.Connection, component_id: int, product_id: int
) -> None:
    row = con.execute(_COMPONENT_OF, (component_id,)).fetchone()
    if row is None or as_int(row[0]) != product_id:
        raise ValidationError(
            "the component does not belong to the ticket's product",
            field="component",
            allowed=_options(ctx, caller, COMPONENT, con, _COMPONENTS, product_id),
        )


def _assignee(ctx: ToolContext, caller: Caller, user_id: int | None) -> tuple[int, str]:
    """(id, display name) of the assignee: the caller by default, else a webos user (INSTRUCTIONS §4.3)."""
    if user_id is None or user_id == caller.user_id:
        return caller.user_id, _name(caller)
    try:
        user = ctx.users().user_by_id(user_id) if user_id > 0 else None
    except SecurityUnavailable:
        raise ValidationError("the user directory is unavailable", field="assignee_id") from None
    if user is None:
        raise ValidationError(f"no webos user with id {user_id}", field="assignee_id")
    return user_id, user.display_name[:NAME_MAX]


def _ticket(con: sqlite3.Connection, tid: int, what: str) -> dict[str, Any]:
    row = _one(con, TICKET_ROW, (tid,))
    if row is None:
        raise NotFound(f"{what} not found")
    return row


def _visible(ctx: ToolContext, caller: Caller, tid: int, what: str) -> dict[str, Any]:
    """The ticket on a read-only connection; without the view right it reads as not found (MPC001-087)."""
    ctx.require_record(caller, TICKET, what)
    row = ctx.one("im", TICKET_ROW, (tid,))
    if row is None:
        raise NotFound(f"{what} not found")
    return row


def _out(ctx: ToolContext, caller: Caller, row: dict[str, Any]) -> dict[str, Any]:
    """The ticket as returned: labels, state, version, product and component names (if readable), moves."""
    out = ticket_row(dict(row))
    out["version"] = version_of(row, TICKET_VERSION)
    product_id = as_int(row.get("released_product_id"))
    component_id = as_int(out.pop("product_component_id", 0))
    if product_id and ctx.allowed(caller, PRODUCT):
        found = ctx.one("im", _PRODUCT, (product_id,))
        out["product_name"] = found["name"] if found else None
    if component_id and ctx.allowed(caller, COMPONENT):
        found = ctx.one("im", _COMPONENT, (component_id,))
        out["component_name"] = found["name"] if found else None
    out["transitions"] = transitions(row.get("type"), row.get("status"))
    return out


def _comment(con: sqlite3.Connection, caller: Caller, tid: int, now: str, body: str) -> dict[str, Any]:
    cur = con.execute(_INSERT_COMMENT, (tid, now, caller.user_id, _name(caller), body, SOURCE))
    return _one(con, _COMMENT_OUT, (int(cur.lastrowid or 0),)) or {}


def _tag(target: int, state: str, reason: int | None, resolution: int | None) -> str:
    """The structured comment that records a reason or resolution until MPC001-172 adds columns."""
    if CATEGORY.get(target) == ON_HOLD and reason is not None:
        return f"[{state}: {ON_HOLD_REASON[reason]}]"
    if resolution is not None:
        return f"[{state}: {RESOLUTION[resolution]}]"
    return f"[{state}]"


def _check_move(row: dict[str, Any], target: int, reason: int | None, resolution: int | None) -> None:
    """Refuse a move that is not allowed from the ticket's state, or that lacks what it requires."""
    if workflow(row.get("type")) is None:
        raise ValidationError("this ticket's type has no workflow, so cerp cannot move it", field="ticket")
    current = as_int(row.get("status"))
    allowed = [m["status"] for m in transitions(row.get("type"), current)]
    if target not in allowed:
        raise ValidationError(
            "that move is not allowed from the ticket's state", field="to_status", allowed=allowed
        )
    required = needs(target, current)
    if "reason" in required and reason is None:
        raise ValidationError(
            "putting a ticket on hold needs a reason", field="reason", allowed=sorted(ON_HOLD_REASON)
        )
    if "resolution" in required and resolution is None:
        raise ValidationError(
            "this move needs a resolution code", field="resolution", allowed=sorted(RESOLUTION)
        )
    if "reason" not in required and reason is not None:
        raise ValidationError("a reason is only given when putting a ticket on hold", field="reason")
    if "resolution" not in required and resolution is not None:
        raise ValidationError("a resolution is only given when resolving or closing", field="resolution")


# ---------------------------------------------------------------- tools


def register(reg: Registrar, ctx: ToolContext) -> None:  # noqa: PLR0915 - one closure per tool
    def create_ticket(
        title: Title,
        type: TypeCode,
        product: HandleText,
        *,
        description: Description | None = None,
        component: HandleText | None = None,
        assignee_id: int | None = None,
        account: HandleText | None = None,
        due_date: DateText | None = None,
        parent: HandleText | None = None,
        confirm: bool = False,
    ) -> Created:
        """Open a ticket reported by you. `title`: one line, at most 80 characters (put detail in
        `description`). `type`: 100 Defect, 200 Feature Requirement, 250 Feature Request, 300 Nice to Have,
        350 Cosmetic, 400 Incident, 500 Service Request, 600 Problem. `product`: im:released_product:<id>;
        `component` (im:product_component:<id>) must belong to it. `assignee_id`: a webos user id, yourself
        by default. `account`: the customer, crm:account:<id>. `parent`: an umbrella ticket (im:ticket:<id>)
        that will contain it. The ticket starts Open (New) with priority 5 Medium and severity 100. If likely
        duplicates exist nothing is created and they are returned; call again with confirm=true to create."""
        caller = ctx.caller()
        ctx.require_to(caller, TICKET, "Add", "create tickets")
        pid = record_id(product, "im", "released_product", "product")
        cid = record_id(component, "im", "product_component", "component") if component else 0
        parent_id = record_id(parent, "im", "ticket", "parent") if parent else 0
        account_id = record_id(account, "crm", "account", "account") if account else 0
        owner_id, owner = _assignee(ctx, caller, assignee_id)
        if account_id and ctx.one("crm", _ACCOUNT_LIVE, (account_id,)) is None:
            raise NotFound(f"account {account} not found")
        if not confirm:  # INSTRUCTIONS §4.4: warn, do not block
            rows = ctx.rows("im", SIMILAR_CANDIDATES, {"product_id": pid, "limit": SIMILAR_SCAN})
            dups = rank_similar(rows, title, description, floor=DUPLICATE_SCORE, limit=5)
            if dups:
                return Created(duplicates=dups)
        with ctx.writer("im") as con:
            if con.execute(_PRODUCT, (pid,)).fetchone() is None:
                raise ValidationError(
                    f"product {product} does not exist",
                    field="product",
                    allowed=_options(ctx, caller, PRODUCT, con, _PRODUCTS),
                )
            if cid:
                _check_component(ctx, caller, con, cid, pid)
            if parent_id and con.execute(_TICKET_EXISTS, (parent_id,)).fetchone() is None:
                raise ValidationError(f"umbrella ticket {parent} does not exist", field="parent")
            cur = con.execute(
                _INSERT_TICKET,
                {
                    "short_name": title,
                    "description": description or None,
                    "now": stamp(ctx.now()),
                    "type": type,
                    "product_id": pid,
                    "component_id": cid,
                    "owner_id": owner_id,
                    "owner": owner,
                    "entered_by_id": caller.user_id,
                    "entered_by": _name(caller),
                    "due_date": _day(due_date),
                    "account_id": account_id,
                },
            )
            tid = int(cur.lastrowid or 0)
            if parent_id:
                con.execute(_LINK_CHILD, {"parent": parent_id, "child": tid})
            row = _ticket(con, tid, "the new ticket")
        return Created(created=True, ticket=_out(ctx, caller, row))

    reg(create_ticket, "im.create_ticket", "Open a ticket", WRITE)

    def update_ticket(
        ticket: HandleText,
        *,
        title: Title | None = None,
        description: Description | None = None,
        component: HandleText | None = None,
        due_date: DateText | None = None,
        expected_version: VersionText | None = None,
        confirm_token: ConfirmToken | None = None,
    ) -> Changed:
        """Change a ticket (handle im:ticket:<id>): its title (one line, at most 80 characters), component
        (im:product_component:<id> of the ticket's product) or due date (YYYY-MM-DD). Fields you leave out
        are unchanged; no other field can be changed here (use im.transition_ticket for the state). A new
        `description` replaces the old text, which is not kept: called without `confirm_token` nothing
        changes and you get a token; show the user, then call again with it. Pass the `version` you read
        as `expected_version`: if the ticket changed since, nothing is written (error `stale`)."""
        caller = ctx.caller()
        ctx.require_to(caller, TICKET, "Edit", "change tickets")
        tid = record_id(ticket, "im", "ticket", "ticket")
        what = f"ticket {ticket}"
        cid = record_id(component, "im", "product_component", "component") if component else None
        if title is None and description is None and cid is None and due_date is None:
            raise ValidationError("nothing to change", field="ticket")
        subject = f"im:ticket:{tid}"
        if description is not None and confirm_token is None:
            row = _visible(ctx, caller, tid, what)
            require_version(row, TICKET_VERSION, expected_version, what)
            return Changed(
                changed=False,
                ticket=_out(ctx, caller, row),
                confirm_token=ctx.confirms.issue(
                    principal=caller.principal, action="im.update_ticket", subject=subject,
                    version=version_of(row, TICKET_VERSION),
                ),
                message=PREVIEW + " The current description will be replaced and not kept.",
            )  # fmt: skip
        _visible(ctx, caller, tid, what)
        with ctx.writer("im") as con:
            row = _ticket(con, tid, what)
            require_version(row, TICKET_VERSION, expected_version, what)
            if confirm_token is not None:
                ctx.confirms.check(
                    confirm_token, principal=caller.principal, action="im.update_ticket", subject=subject,
                    version=version_of(row, TICKET_VERSION),
                )  # fmt: skip
            if cid is not None:
                _check_component(ctx, caller, con, cid, as_int(row.get("released_product_id")))
            con.execute(
                _UPDATE_TICKET,
                {
                    "id": tid,
                    "short_name": title,
                    "set_description": int(description is not None),
                    "description": description or None,
                    "component_id": cid,
                    "due_date": _day(due_date),
                    "now": stamp(ctx.now()),
                },
            )
            row = _ticket(con, tid, what)
        return Changed(changed=True, ticket=_out(ctx, caller, row))

    reg(update_ticket, "im.update_ticket", "Change a ticket", IDEMPOTENT_WRITE)

    def transition_ticket(
        ticket: HandleText,
        to_status: int,
        *,
        reason: ReasonCode | None = None,
        resolution: ResolutionCode | None = None,
        note: Note | None = None,
        expected_version: VersionText | None = None,
        confirm_token: ConfirmToken | None = None,
    ) -> Changed:
        """Move a ticket (handle im:ticket:<id>) to another state, only along an allowed move (see
        im.list_transitions). On Hold needs `reason`: 100 customer, 200 vendor, 300 change, 400 other.
        Resolved (and Tested) needs `resolution`: 100 fixed, 200 workaround, 300 duplicate, 400 cannot
        reproduce, 500 not a fault, 600 withdrawn; so does closing a ticket that is not resolved. The
        reason or resolution and your `note` are added to the ticket as a comment. Closing is final: called
        without `confirm_token` nothing changes and you get a token; show the user, then call again. Pass
        the `version` you read as `expected_version`: if the ticket changed since, nothing is written."""
        caller = ctx.caller()
        ctx.require_to(caller, TICKET, "Edit", "change tickets")
        tid = record_id(ticket, "im", "ticket", "ticket")
        what = f"ticket {ticket}"
        subject = f"im:ticket:{tid}"
        row = _visible(ctx, caller, tid, what)
        require_version(row, TICKET_VERSION, expected_version, what)
        _check_move(row, to_status, reason, resolution)
        if to_status == TICKET_CLOSED and confirm_token is None:
            unresolved = CATEGORY.get(as_int(row.get("status"))) != RESOLVED
            return Changed(
                changed=False,
                ticket=_out(ctx, caller, row),
                confirm_token=ctx.confirms.issue(
                    principal=caller.principal, action="im.transition_ticket", subject=subject,
                    version=version_of(row, TICKET_VERSION),
                ),
                message=PREVIEW + (" The ticket is not resolved." if unresolved else ""),
            )  # fmt: skip
        with ctx.writer("im") as con:
            current = _ticket(con, tid, what)
            require_version(current, TICKET_VERSION, expected_version, what)
            if to_status == TICKET_CLOSED and confirm_token is not None:
                ctx.confirms.check(
                    confirm_token, principal=caller.principal, action="im.transition_ticket",
                    subject=subject, version=version_of(current, TICKET_VERSION),
                )  # fmt: skip
            _check_move(current, to_status, reason, resolution)  # it may have moved since
            wf = workflow(current.get("type"))
            assert wf is not None  # noqa: S101 - _check_move refused a ticket with no workflow
            now = stamp(ctx.now())
            con.execute(_SET_STATUS, (to_status, now, tid))
            tag = _tag(to_status, wf.names[to_status], reason, resolution)
            text = f"{tag} {note.strip()}" if note and note.strip() else tag
            comment = _comment(con, caller, tid, now, text)
            row = _ticket(con, tid, what)
        return Changed(changed=True, ticket=_out(ctx, caller, row), comment=comment)

    reg(transition_ticket, "im.transition_ticket", "Move a ticket to another state", DESTRUCTIVE)

    def add_comment(ticket: HandleText, body: Body) -> CommentResult:
        """Add a comment to a ticket (handle im:ticket:<id>), written as you. Comments cannot yet be marked
        internal or public: treat every comment as visible to anyone who can read the ticket, and never
        write in one what the customer must not see."""
        caller = ctx.caller()
        ctx.require_to(caller, COMMENT, "Add", "comment on tickets")
        tid = record_id(ticket, "im", "ticket", "ticket")
        _visible(ctx, caller, tid, f"ticket {ticket}")
        with ctx.writer("im") as con:
            _ticket(con, tid, f"ticket {ticket}")
            now = stamp(ctx.now())
            comment = _comment(con, caller, tid, now, body)
            con.execute(_TOUCH, (now, tid))
        return CommentResult(comment=comment)

    reg(add_comment, "im.add_comment", "Comment on a ticket", WRITE)

    def add_watcher(ticket: HandleText, email: Email) -> WatcherResult:
        """Subscribe an e-mail address to a ticket (handle im:ticket:<id>) so it is told about changes.
        Adding an address that already watches changes nothing. Watchers cannot be removed through cerp."""
        caller = ctx.caller()
        ctx.require_to(caller, WATCHERS, "Edit", "change who watches tickets")
        tid = record_id(ticket, "im", "ticket", "ticket")
        _visible(ctx, caller, tid, f"ticket {ticket}")
        with ctx.writer("im") as con:
            _ticket(con, tid, f"ticket {ticket}")
            added = con.execute(_INSERT_WATCHER, {"ticket": tid, "email": email}).rowcount > 0
            if added:
                con.execute(_TOUCH, (stamp(ctx.now()), tid))
            watchers = [str(r[0]) for r in con.execute(_WATCHERS, (tid,)).fetchall() if r[0]]
        return WatcherResult(added=added, watchers=watchers)

    reg(add_watcher, "im.add_watcher", "Watch a ticket", IDEMPOTENT_WRITE)
