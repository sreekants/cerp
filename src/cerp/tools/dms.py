"""Project references and notes, read tools: ``dms.*`` (MPC001-287, refining MPC001-231).

A *reference* is a row of ``dms.resources``, the project's reference library (webos model ``Resource``); a
*note* is a row of ``dms.notes`` (model ``Note``). Both are records about documents; file bytes are not
read here (MPC001-229).

* Reads need ``Project.View`` and ``Resource.View`` / ``Note.View``. Neither model declares an
  ``AccessPrivilege``, so cerp requires the model's own rights, stricter than webos (WOS-BUG-033).
* Deleted rows (``status = -1``) are hidden (MPC001-163); a deleted record reads as not found.
* A note with a non-zero ``private`` is visible to its owner only, administrators included, until
  MPC001-203 defines the flag.
* Every single record carries ``version``, its concurrency token (MPC001-163 requirement 3), which the
  write tools (:mod:`cerp.tools.dms_write`) require.
* dms is read by naming the ``dms`` datasource, never through webos's object router (MPC001-207
  requirement 5).
"""

from __future__ import annotations

from typing import Any, Final

from pydantic import BaseModel, Field

from cerp.auth.authorize import Caller
from cerp.data.records import concurrency_token
from cerp.protocol.args import HandleText, ShortText
from cerp.protocol.errors import NotFound
from cerp.tools.context import CursorText, Guard, Reads, Registrar, ToolContext, handle, like, record_id
from cerp.tools.labels import PROJECT_STAGE, REFERENCE_TYPE, label, with_labels
from cerp.tools.pm import PROJECT

REFERENCE: Final = Guard("references", model_key="objects/projects/resource")
NOTE: Final = Guard("notes", model_key="objects/projects/note")
GUARDS: Final = (PROJECT, REFERENCE, NOTE)
DELETED: Final = -1

# The web UI's colour choices (js/app.js getColor) and the codes it stores.
COLORS: Final = {
    "black": "#EEE",
    "red": "#F66",
    "green": "#2D8",
    "orange": "#F97",
    "yellow": "#FF9",
    "blue": "#7DF",
}
COLOR_NAMES: Final = {v.upper(): k for k, v in COLORS.items()}

RESOURCE_COLUMNS: Final = (
    "id", "project_id", "owner_id", "owner", "creation_date", "url", "title", "description", "type",
    "category", "color", "rating", "status", "comments",
)  # fmt: skip
NOTE_COLUMNS: Final = (
    "id", "project_id", "owner_id", "owner", "title", "description", "creation_time", "category", "private",
    "page_num", "color", "rating", "status", "comments",
)  # fmt: skip
READS: Final[Reads] = {
    ("pm", "projects"): ("id",),
    ("dms", "resources"): RESOURCE_COLUMNS,
    ("dms", "notes"): NOTE_COLUMNS,
}

# Values of ``notes.private`` that mean "not private" (BOOLEAN column; webos writes 1/0, some rows text).
NOT_PRIVATE: Final = frozenset({"", "0", "n", "no", "false", "null"})

# ---------------------------------------------------------------- SQL (constant; values bound)

_PROJECT_EXISTS = "SELECT 1 FROM projects WHERE id = ?"
RESOURCE_ROW = """
SELECT id, project_id, owner_id, owner, creation_date, url, title, description, type, category, color,
       rating, status, comments
FROM resources WHERE id = ?
"""
NOTE_ROW = """
SELECT id, project_id, owner_id, owner, title, description, creation_time, category, private, page_num,
       color, rating, status, comments
FROM notes WHERE id = ?
"""
_LIST_RESOURCES = """
SELECT id, project_id, owner_id, owner, creation_date, url, title, description, type, category, color,
       rating, status, comments
FROM resources
WHERE project_id = :project_id AND IFNULL(status, 0) <> -1
  AND (:type IS NULL OR type = :type)
  AND (:category IS NULL OR category = :category)
  AND (:text IS NULL OR title LIKE :text ESCAPE '\\' OR description LIKE :text ESCAPE '\\'
       OR url LIKE :text ESCAPE '\\')
ORDER BY id DESC
LIMIT :limit OFFSET :offset
"""
_LIST_NOTES = """
SELECT id, project_id, owner_id, owner, title, description, creation_time, category, private, page_num,
       color, rating, status, comments
FROM notes
WHERE project_id = :project_id AND IFNULL(status, 0) <> -1
  AND (owner_id = :me OR private IS NULL
       OR lower(trim(CAST(private AS TEXT))) IN ('', '0', 'n', 'no', 'false', 'null'))
  AND (:category IS NULL OR category = :category)
  AND (:text IS NULL OR title LIKE :text ESCAPE '\\' OR description LIKE :text ESCAPE '\\')
ORDER BY id DESC
LIMIT :limit OFFSET :offset
"""


class ReferencePage(BaseModel):
    references: list[dict[str, Any]]
    next_cursor: str | None = Field(description="Pass to the same call for the next page; null at the end")


class ReferenceResult(BaseModel):
    reference: dict[str, Any] = Field(description="The reference; `version` is needed to change it")


class NotePage(BaseModel):
    notes: list[dict[str, Any]]
    next_cursor: str | None = Field(description="Pass to the same call for the next page; null at the end")


class NoteResult(BaseModel):
    note: dict[str, Any] = Field(description="The note; `version` is needed to change it")


# ---------------------------------------------------------------- shared with dms_write


def as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def is_private(value: Any) -> bool:
    return value is not None and str(value).strip().lower() not in NOT_PRIVATE


def readable(row: dict[str, Any] | None, caller: Caller) -> bool:
    """The row exists, is not deleted and, if it is a private note, belongs to the caller."""
    if row is None or as_int(row.get("status")) == DELETED:
        return False
    return not ("private" in row and is_private(row["private"]) and as_int(row["owner_id"]) != caller.user_id)


def reference_out(row: dict[str, Any], *, version: bool = False) -> dict[str, Any]:
    out = dict(row)
    if version:
        out["version"] = concurrency_token(row)
    out["handle"] = handle("dms", "resource", out["id"])
    out["project"] = handle("pm", "project", out.pop("project_id", None))
    out.pop("owner_id", None)
    out["color"] = COLOR_NAMES.get(str(out.get("color") or "").upper(), out.get("color"))
    out = with_labels(out, status=PROJECT_STAGE)
    out["type_label"] = label(REFERENCE_TYPE, out.get("type"))
    return out


def note_out(row: dict[str, Any], *, version: bool = False) -> dict[str, Any]:
    out = dict(row)
    if version:
        out["version"] = concurrency_token(row)
    out["handle"] = handle("dms", "note", out["id"])
    out["project"] = handle("pm", "project", out.pop("project_id", None))
    out.pop("owner_id", None)
    out["private"] = is_private(out.get("private"))
    out["color"] = COLOR_NAMES.get(str(out.get("color") or "").upper(), out.get("color"))
    return with_labels(out, status=PROJECT_STAGE)


def project_id(ctx: ToolContext, project: str) -> int:
    pid = record_id(project, "pm", "project", "project")
    if ctx.one("pm", _PROJECT_EXISTS, (pid,)) is None:
        raise NotFound(f"project {project} not found")
    return pid


# ---------------------------------------------------------------- tools


def register(reg: Registrar, ctx: ToolContext) -> None:
    def list_references(
        project: HandleText,
        *,
        text: ShortText | None = None,
        type: int | None = None,
        category: ShortText | None = None,
        limit: int = 25,
        cursor: CursorText | None = None,
    ) -> ReferencePage:
        """The reference library of a project (handle pm:project:<id>): saved web pages, articles, papers,
        books and documents, newest first. Filter by words in the title, description or URL, by type
        (1000 Web Page, 1002 Blog, 1003 Internet Article, 2004 Newspaper Article, 2008 Marketing
        Literature, 2010 Brochures, 2106/2107 Research Paper (Public/Commercial), 2109 Competitive
        Research, 2201 Book, 3010 Spreadsheet, 3011 Document, 3012/3013 Software (Free/Commercial)) or
        category. Page with `cursor` (limit 1-100)."""
        caller = ctx.caller()
        ctx.require(caller, PROJECT)
        ctx.require(caller, REFERENCE)
        pid = project_id(ctx, project)
        args = {"project": project, "text": text, "type": type, "category": category, "limit": limit}
        size = ctx.page_size(limit)
        offset = ctx.offset("dms.list_references", args, caller, cursor)
        rows = ctx.rows(
            "dms",
            _LIST_RESOURCES,
            {
                "project_id": pid,
                "type": type,
                "category": category,
                "text": like(text) if text else None,
                "limit": size + 1,
                "offset": offset,
            },
        )
        return ReferencePage(
            references=[reference_out(r) for r in rows[:size]],
            next_cursor=ctx.next_cursor(
                "dms.list_references", args, caller, offset=offset, limit=size, fetched=len(rows)
            ),
        )

    reg(list_references, "dms.list_references", "List a project's references")

    def get_reference(reference: HandleText) -> ReferenceResult:
        """One reference (handle dms:resource:<id>) with its `version`, which dms.update_reference and
        dms.delete_reference need."""
        caller = ctx.caller()
        what = f"reference {reference}"
        ctx.require_record(caller, PROJECT, what)
        ctx.require_record(caller, REFERENCE, what)
        rid = record_id(reference, "dms", "resource", "reference")
        row = ctx.one("dms", RESOURCE_ROW, (rid,))
        if row is None or not readable(row, caller):
            raise NotFound(f"{what} not found")
        return ReferenceResult(reference=reference_out(row, version=True))

    reg(get_reference, "dms.get_reference", "Get a reference")

    def list_notes(
        project: HandleText,
        *,
        text: ShortText | None = None,
        category: ShortText | None = None,
        limit: int = 25,
        cursor: CursorText | None = None,
    ) -> NotePage:
        """The notes of a project (handle pm:project:<id>), newest first, filtered by words in the title
        or text, or by category. Private notes are shown to their owner only. Page with `cursor`
        (limit 1-100)."""
        caller = ctx.caller()
        ctx.require(caller, PROJECT)
        ctx.require(caller, NOTE)
        pid = project_id(ctx, project)
        args = {"project": project, "text": text, "category": category, "limit": limit}
        size = ctx.page_size(limit)
        offset = ctx.offset("dms.list_notes", args, caller, cursor)
        rows = ctx.rows(
            "dms",
            _LIST_NOTES,
            {
                "project_id": pid,
                "me": caller.user_id,
                "category": category,
                "text": like(text) if text else None,
                "limit": size + 1,
                "offset": offset,
            },
        )
        return NotePage(
            notes=[note_out(r) for r in rows[:size]],
            next_cursor=ctx.next_cursor(
                "dms.list_notes", args, caller, offset=offset, limit=size, fetched=len(rows)
            ),
        )

    reg(list_notes, "dms.list_notes", "List a project's notes")

    def get_note(note: HandleText) -> NoteResult:
        """One note (handle dms:note:<id>) with its `version`, which dms.update_note and dms.delete_note
        need. A private note is found by its owner only."""
        caller = ctx.caller()
        what = f"note {note}"
        ctx.require_record(caller, PROJECT, what)
        ctx.require_record(caller, NOTE, what)
        nid = record_id(note, "dms", "note", "note")
        row = ctx.one("dms", NOTE_ROW, (nid,))
        if row is None or not readable(row, caller):
            raise NotFound(f"{what} not found")
        return NoteResult(note=note_out(row, version=True))

    reg(get_note, "dms.get_note", "Get a note")
