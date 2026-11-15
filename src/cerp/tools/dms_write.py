"""Project references and notes, write tools: ``dms.*`` (MPC001-287, refining MPC001-231).

Procedures: ``docs/webos/dms/dms.INSTRUCTIONS.md`` §8 and §8.1 (MPC001-207 requirement 6).

* **Rights**: ``Resource.Add`` / ``.Edit`` / ``.Delete`` and ``Note.Add`` / ``.Edit`` / ``.Delete`` through
  the authorization port (MPC001-061); neither model declares an ``AccessPrivilege``, so cerp requires the
  model's own rights, stricter than webos (WOS-BUG-033).
* **Members only**: only members of the project may create, update or delete its references and notes,
  whatever the project's stage (:mod:`cerp.tools.membership`). To anyone else the record is not found.
  A persona acts as the user who triggered it, so it has exactly that user's rights and memberships.
* **Private notes** are changed and deleted by their owner only (MPC001-203 interim rule).
* **Owner**: ``owner_id`` / ``owner`` come from the caller on create and are never changed by an update
  (MPC001-207 requirement 3; the web UI's own ``Update`` overwrites them, cerp does not).
* **Concurrency**: an update names the record's ``version`` (MPC001-163 requirement 3); a stale version is
  a conflict and nothing changes.
* **Ids**: ``resources.id`` has no ``AUTOINCREMENT``, so a new reference's id is ``MAX(id) + 1`` inside the
  write transaction (``dms.INSTRUCTIONS.md`` §2.1). Deleted rows stay, so an id is never handed out twice.
* **Delete** marks the row deleted (``status = -1``) and empties its content in one ``UPDATE``: title
  becomes ``''`` (``notes.title`` is NOT NULL), description, URL, category, comments, colour and rating
  become NULL; id, project, owner, creation time and type stay. No ``DELETE`` statement is issued. The
  content is gone and no copy is kept, so a delete cannot be undone; it acts only with a confirmation
  token (MPC001-064, :mod:`cerp.protocol.confirm`). Files uploaded to a reference are not touched. The space
  is reclaimed by ``cerp maintenance vacuum`` (:mod:`cerp.data.maintenance`).
"""

from __future__ import annotations

import sqlite3
from typing import Annotated, Any, Final, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, StringConstraints

from cerp.auth.authorize import Caller
from cerp.data.records import clean_row, concurrency_token
from cerp.protocol.args import HandleText
from cerp.protocol.errors import ConflictError, NotFound, ValidationError
from cerp.tools.context import (
    DESTRUCTIVE,
    IDEMPOTENT_WRITE,
    WRITE,
    Reads,
    Registrar,
    ToolContext,
    record_id,
    stamp,
)
from cerp.tools.dms import (
    COLORS,
    NOTE,
    NOTE_COLUMNS,
    NOTE_ROW,
    REFERENCE,
    RESOURCE_COLUMNS,
    RESOURCE_ROW,
    as_int,
    note_out,
    project_id,
    readable,
    reference_out,
)
from cerp.tools.membership import READS as MEMBERSHIP_READS
from cerp.tools.membership import require_member
from cerp.tools.pm import PROJECT

OWNER_MAX: Final = 80
NEW: Final = 100000  # OPTIONS.PROJECT.STATUS New: what the web UI writes for a new reference or note
DEFAULT_COLOR: Final = COLORS["black"]  # the web UI's colour when none is chosen (js/app.js getColor)
WEB_PAGE: Final = 1000
PREVIEW: Final = "Nothing deleted yet. Call again with confirm_token to delete; this cannot be undone."

ReferenceType = Literal[1000, 1002, 1003, 2004, 2008, 2010, 2106, 2107, 2109, 2201, 3010, 3011, 3012, 3013]
"""``OPTIONS.REFERENCE.TYPE`` (``dms.INSTRUCTIONS.md`` §4 rule 4): only listed codes are written."""
Status = Literal[100000, 110000, 200000, 500001, 600000, 610000, 700000, 900000]
"""``OPTIONS.PROJECT.STATUS``, the list ``resources.status`` and ``notes.status`` use."""
Color = Literal["black", "red", "green", "orange", "yellow", "blue"]

ReferenceTitle = Annotated[str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)]
NoteTitle = Annotated[str, StringConstraints(min_length=1, max_length=80, strip_whitespace=True)]
Url = Annotated[str, StringConstraints(min_length=1, max_length=256, strip_whitespace=True)]
ReferenceText = Annotated[str, StringConstraints(max_length=8192)]
NoteText = Annotated[str, StringConstraints(max_length=65536)]
Category = Annotated[str, StringConstraints(max_length=48, strip_whitespace=True)]
Comments = Annotated[str, StringConstraints(max_length=128)]
ConfirmToken = Annotated[str, StringConstraints(max_length=512)]

READS: Final[Reads] = {
    **MEMBERSHIP_READS,
    ("dms", "resources"): RESOURCE_COLUMNS,
    ("dms", "notes"): NOTE_COLUMNS,
}
GUARDS: Final = (PROJECT, REFERENCE, NOTE)

# ---------------------------------------------------------------- SQL (constant; values bound)

_INSERT_RESOURCE = """
INSERT INTO resources (
  id, project_id, owner_id, owner, creation_date, url, title, description, type, category, color, rating,
  status, comments
)
SELECT IFNULL((SELECT MAX(id) FROM resources), 0) + 1, :project_id, :owner_id, :owner, :now, :url, :title,
  :description, :type, :category, :color, NULL, 100000, :comments
"""
# An argument left out (NULL) keeps the column; an empty text clears it.
_UPDATE_RESOURCE = """
UPDATE resources SET
  title = COALESCE(:title, title),
  url = COALESCE(:url, url),
  description = CASE WHEN :description IS NULL THEN description ELSE NULLIF(:description, '') END,
  type = COALESCE(:type, type),
  category = CASE WHEN :category IS NULL THEN category ELSE NULLIF(:category, '') END,
  color = COALESCE(:color, color),
  comments = CASE WHEN :comments IS NULL THEN comments ELSE NULLIF(:comments, '') END,
  status = COALESCE(:status, status)
WHERE id = :id AND IFNULL(status, 0) <> -1
"""
_DELETE_RESOURCE = """
UPDATE resources SET
  status = -1, title = '', description = NULL, url = NULL, category = NULL, comments = NULL, color = NULL,
  rating = NULL
WHERE id = ? AND IFNULL(status, 0) <> -1
"""
# Note ModelDefaults: private=1, page_num=0, status=100000; color, rating and comments empty.
_INSERT_NOTE = """
INSERT INTO notes (
  project_id, owner_id, owner, title, description, creation_time, category, private, page_num, color, rating,
  status, comments
) VALUES (
  :project_id, :owner_id, :owner, :title, :description, :now, :category, :private, 0, :color, NULL, 100000,
  :comments
)
"""
_UPDATE_NOTE = """
UPDATE notes SET
  title = COALESCE(:title, title),
  description = CASE WHEN :description IS NULL THEN description ELSE NULLIF(:description, '') END,
  category = CASE WHEN :category IS NULL THEN category ELSE NULLIF(:category, '') END,
  private = COALESCE(:private, private),
  color = COALESCE(:color, color),
  comments = CASE WHEN :comments IS NULL THEN comments ELSE NULLIF(:comments, '') END,
  status = COALESCE(:status, status)
WHERE id = :id AND IFNULL(status, 0) <> -1
"""
_DELETE_NOTE = """
UPDATE notes SET
  status = -1, title = '', description = NULL, category = NULL, comments = NULL, color = NULL, rating = NULL
WHERE id = ? AND IFNULL(status, 0) <> -1
"""


class ReferenceResult(BaseModel):
    reference: dict[str, Any] = Field(description="The reference as stored after the change")


class NoteResult(BaseModel):
    note: dict[str, Any] = Field(description="The note as stored after the change")


class DeleteResult(BaseModel):
    deleted: bool = Field(description="True once the record is deleted; false for the preview")
    record: dict[str, Any] = Field(description="What is (or was) deleted")
    confirm_token: str | None = Field(
        default=None, description="Pass back to delete; valid for one call by you, for ten minutes"
    )
    message: str


# ---------------------------------------------------------------- helpers


def _owner_name(caller: Caller) -> str:
    return (caller.display_name or caller.user_name)[:OWNER_MAX]


def _row(con: sqlite3.Connection, statement: str, key: int) -> dict[str, Any] | None:
    found = con.execute(statement, (key,)).fetchone()
    return clean_row(dict(found)) if found is not None else None


def _check_url(url: str | None) -> None:
    if url is None:
        return
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc or any(c.isspace() for c in url):
        raise ValidationError("the URL must be an http or https address without spaces", field="url")


def _color(name: str | None) -> str | None:
    return COLORS[name] if name is not None else None


def _private(value: bool | None) -> int | None:
    return None if value is None else int(value)


# ---------------------------------------------------------------- tools


def register(reg: Registrar, ctx: ToolContext) -> None:  # noqa: PLR0915 - one closure per tool
    def open_record(caller: Caller, statement: str, key: int, what: str) -> dict[str, Any]:
        """The record if the caller may change it: it exists, is not deleted, is not someone else's private
        note, and the caller is a member of its project. Anything else is not found."""
        row = ctx.one("dms", statement, (key,))
        if row is None or not readable(row, caller):
            raise NotFound(f"{what} not found")
        require_member(ctx, caller, as_int(row["project_id"]), what)
        return row

    def locked(con: sqlite3.Connection, statement: str, key: int, what: str, version: str) -> None:
        """Inside the write transaction: the record is still there and unchanged since ``version``."""
        row = _row(con, statement, key)
        if row is None or as_int(row.get("status")) == -1:
            raise NotFound(f"{what} not found")
        if concurrency_token(row) != version:
            raise ConflictError(f"{what} changed since you read it; read it again and retry")

    # ------------------------------------------------------------ references

    def create_reference(
        project: HandleText,
        title: ReferenceTitle,
        url: Url,
        *,
        description: ReferenceText | None = None,
        type: ReferenceType = WEB_PAGE,
        category: Category | None = None,
        color: Color | None = None,
        comments: Comments | None = None,
    ) -> ReferenceResult:
        """Add a reference to a project's library (handle pm:project:<id>): a web page, article, paper,
        book or document with its http(s) URL. Title at most 64 characters, URL at most 256. Type: 1000 Web
        Page (default), 1002 Blog, 1003 Internet Article, 2004 Newspaper Article, 2008 Marketing
        Literature, 2010 Brochures, 2106/2107 Research Paper (Public/Commercial), 2109 Competitive
        Research, 2201 Book, 3010 Spreadsheet, 3011 Document, 3012/3013 Software (Free/Commercial). Only
        members of the project may add. It starts as New (100000) and you are its owner."""
        caller = ctx.caller()
        ctx.require_to(caller, REFERENCE, "Add", "add references")
        _check_url(url)
        pid = project_id(ctx, project)
        require_member(ctx, caller, pid, f"project {project}")
        with ctx.writer("dms") as con:
            cur = con.execute(
                _INSERT_RESOURCE,
                {
                    "project_id": pid,
                    "owner_id": caller.user_id,
                    "owner": _owner_name(caller),
                    "now": stamp(ctx.now()),
                    "url": url,
                    "title": title,
                    "description": description or None,
                    "type": type,
                    "category": category or None,
                    "color": _color(color) or DEFAULT_COLOR,
                    "comments": comments or None,
                },
            )
            row = _row(con, RESOURCE_ROW, int(cur.lastrowid or 0)) or {}
        return ReferenceResult(reference=reference_out(row, version=True))

    reg(create_reference, "dms.create_reference", "Add a reference", WRITE)

    def update_reference(
        reference: HandleText,
        version: Annotated[str, StringConstraints(min_length=1, max_length=64)],
        *,
        title: ReferenceTitle | None = None,
        url: Url | None = None,
        description: ReferenceText | None = None,
        type: ReferenceType | None = None,
        category: Category | None = None,
        color: Color | None = None,
        comments: Comments | None = None,
        status: Status | None = None,
    ) -> ReferenceResult:
        """Change a reference (handle dms:resource:<id>). `version` comes from dms.get_reference (or the
        last change); if the reference changed since, nothing is written and you must read it again.
        Fields you leave out are unchanged; an empty description, category or comment clears it. Status:
        100000 New, 110000 Not Started, 200000 In Progress, 500001 Planned, 600000 Deferred, 610000
        Cancelled, 700000 Completed, 900000 Closed. Only members of the project may change it; the owner
        stays as it is."""
        caller = ctx.caller()
        ctx.require_to(caller, REFERENCE, "Edit", "change references")
        _check_url(url)
        what = f"reference {reference}"
        rid = record_id(reference, "dms", "resource", "reference")
        open_record(caller, RESOURCE_ROW, rid, what)
        with ctx.writer("dms") as con:
            locked(con, RESOURCE_ROW, rid, what, version)
            con.execute(
                _UPDATE_RESOURCE,
                {
                    "id": rid,
                    "title": title,
                    "url": url,
                    "description": description,
                    "type": type,
                    "category": category,
                    "color": _color(color),
                    "comments": comments,
                    "status": status,
                },
            )
            row = _row(con, RESOURCE_ROW, rid) or {}
        return ReferenceResult(reference=reference_out(row, version=True))

    reg(update_reference, "dms.update_reference", "Change a reference", IDEMPOTENT_WRITE)

    def delete_reference(reference: HandleText, confirm_token: ConfirmToken | None = None) -> DeleteResult:
        """Delete a reference (handle dms:resource:<id>). Called without `confirm_token`, nothing changes:
        you get what would be deleted and a token. Show it to the user; called again with the token, the
        reference is deleted: marked deleted and its title, URL, description and other content erased.
        This cannot be undone. Files uploaded to it are kept. Only members of the project may delete."""
        caller = ctx.caller()
        ctx.require_to(caller, REFERENCE, "Delete", "delete references")
        what = f"reference {reference}"
        rid = record_id(reference, "dms", "resource", "reference")
        row = open_record(caller, RESOURCE_ROW, rid, what)
        subject = f"dms:resource:{rid}"
        if confirm_token is None:
            return DeleteResult(
                deleted=False,
                record=reference_out(row),
                confirm_token=ctx.confirms.issue(
                    principal=caller.principal,
                    action="dms.delete_reference",
                    subject=subject,
                    version=concurrency_token(row),
                ),
                message=PREVIEW,
            )
        with ctx.writer("dms") as con:
            current = _row(con, RESOURCE_ROW, rid)
            if current is None or as_int(current.get("status")) == -1:
                raise NotFound(f"{what} not found")
            ctx.confirms.check(
                confirm_token,
                principal=caller.principal,
                action="dms.delete_reference",
                subject=subject,
                version=concurrency_token(current),
            )
            con.execute(_DELETE_RESOURCE, (rid,))
        return DeleteResult(
            deleted=True,
            record=reference_out(current),
            message="The reference is deleted and its content erased.",
        )

    reg(delete_reference, "dms.delete_reference", "Delete a reference", DESTRUCTIVE)

    # ------------------------------------------------------------ notes

    def create_note(
        project: HandleText,
        title: NoteTitle,
        *,
        description: NoteText | None = None,
        category: Category | None = None,
        private: bool = True,
        color: Color | None = None,
        comments: Comments | None = None,
    ) -> NoteResult:
        """Add a note to a project (handle pm:project:<id>): a title (at most 80 characters) and its text.
        A note is private (seen only by you) unless private=false, as in the web UI. Only members of the
        project may add. It starts as New (100000) and you are its owner."""
        caller = ctx.caller()
        ctx.require_to(caller, NOTE, "Add", "add notes")
        pid = project_id(ctx, project)
        require_member(ctx, caller, pid, f"project {project}")
        with ctx.writer("dms") as con:
            cur = con.execute(
                _INSERT_NOTE,
                {
                    "project_id": pid,
                    "owner_id": caller.user_id,
                    "owner": _owner_name(caller),
                    "title": title,
                    "description": description or None,
                    "now": stamp(ctx.now()),
                    "category": category or None,
                    "private": int(private),
                    "color": _color(color) or DEFAULT_COLOR,
                    "comments": comments or None,
                },
            )
            row = _row(con, NOTE_ROW, int(cur.lastrowid or 0)) or {}
        return NoteResult(note=note_out(row, version=True))

    reg(create_note, "dms.create_note", "Add a note", WRITE)

    def update_note(
        note: HandleText,
        version: Annotated[str, StringConstraints(min_length=1, max_length=64)],
        *,
        title: NoteTitle | None = None,
        description: NoteText | None = None,
        category: Category | None = None,
        private: bool | None = None,
        color: Color | None = None,
        comments: Comments | None = None,
        status: Status | None = None,
    ) -> NoteResult:
        """Change a note (handle dms:note:<id>). `version` comes from dms.get_note (or the last change);
        if the note changed since, nothing is written and you must read it again. Fields you leave out are
        unchanged; an empty text, category or comment clears it. Status codes as for references. Only
        members of the project may change it, and only its owner if it is private; the owner stays."""
        caller = ctx.caller()
        ctx.require_to(caller, NOTE, "Edit", "change notes")
        what = f"note {note}"
        nid = record_id(note, "dms", "note", "note")
        open_record(caller, NOTE_ROW, nid, what)
        with ctx.writer("dms") as con:
            locked(con, NOTE_ROW, nid, what, version)
            con.execute(
                _UPDATE_NOTE,
                {
                    "id": nid,
                    "title": title,
                    "description": description,
                    "category": category,
                    "private": _private(private),
                    "color": _color(color),
                    "comments": comments,
                    "status": status,
                },
            )
            row = _row(con, NOTE_ROW, nid) or {}
        return NoteResult(note=note_out(row, version=True))

    reg(update_note, "dms.update_note", "Change a note", IDEMPOTENT_WRITE)

    def delete_note(note: HandleText, confirm_token: ConfirmToken | None = None) -> DeleteResult:
        """Delete a note (handle dms:note:<id>). Called without `confirm_token`, nothing changes: you get
        what would be deleted and a token. Show it to the user; called again with the token, the note is
        deleted: marked deleted and its title, text and other content erased. This cannot be undone. Only
        members of the project may delete, and only its owner if it is private."""
        caller = ctx.caller()
        ctx.require_to(caller, NOTE, "Delete", "delete notes")
        what = f"note {note}"
        nid = record_id(note, "dms", "note", "note")
        row = open_record(caller, NOTE_ROW, nid, what)
        subject = f"dms:note:{nid}"
        if confirm_token is None:
            return DeleteResult(
                deleted=False,
                record=note_out(row),
                confirm_token=ctx.confirms.issue(
                    principal=caller.principal,
                    action="dms.delete_note",
                    subject=subject,
                    version=concurrency_token(row),
                ),
                message=PREVIEW,
            )
        with ctx.writer("dms") as con:
            current = _row(con, NOTE_ROW, nid)
            if current is None or as_int(current.get("status")) == -1:
                raise NotFound(f"{what} not found")
            ctx.confirms.check(
                confirm_token,
                principal=caller.principal,
                action="dms.delete_note",
                subject=subject,
                version=concurrency_token(current),
            )
            con.execute(_DELETE_NOTE, (nid,))
        return DeleteResult(
            deleted=True, record=note_out(current), message="The note is deleted and its content erased."
        )

    reg(delete_note, "dms.delete_note", "Delete a note", DESTRUCTIVE)
