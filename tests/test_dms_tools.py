"""References and notes in dms (MPC001-287), end to end through the MCP client, and the vacuum job.

Covers the acceptance criteria: records written as the web UI writes them, validation before any write,
concurrency tokens, delete as mark-deleted-and-empty behind a confirmation token (MPC001-064), no id reuse,
project membership (team owner, team member, project owner; closed projects too), private notes and the
owner kept on update. Tenant: ``tests/mvp_tenant.py`` (``seed_dms``).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer

from cerp.app.config import Settings
from cerp.app.server import build_runtime
from cerp.cli import EXIT_STARTUP, main
from cerp.data.maintenance import vacuum
from cerp.protocol.confirm import ConfirmSigner
from cerp.protocol.errors import ConflictError, ValidationError
from tests.mvp_tenant import NOW
from tests.test_args import _strings_without_bound
from tests.test_readonly_tools import ALL_PACKS, call, error_code, mvp_registry, ok, server, tenant, tools
from tests.test_write_tools import SCHEMA, row

__all__ = ["mvp_registry", "server", "tenant"]  # fixtures used by name

READ_TOOLS = {"dms.list_references", "dms.get_reference", "dms.list_notes", "dms.get_note"}
WRITE_TOOLS = {
    "dms.create_reference", "dms.update_reference", "dms.delete_reference", "dms.create_note",
    "dms.update_note", "dms.delete_note",
}  # fmt: skip
DESTRUCTIVE_TOOLS = {"dms.delete_reference", "dms.delete_note"}
P1 = "pm:project:1"


@pytest.fixture
def dms(server: Callable[..., MCPServer]) -> Callable[..., MCPServer]:
    def make(user: str = "alice") -> MCPServer:
        return server(user, [*ALL_PACKS, "dms", "dms_write"])

    return make


def _count(dbroot: Path, table: str) -> int:
    # Test-only: the table name is a literal from this file.
    return int(row(dbroot, "dms", f"SELECT count(*) n FROM {table}", ())["n"])  # noqa: S608


def _delete(mcp: MCPServer, tool: str, key: str, handle: str) -> dict[str, Any]:
    preview = ok(mcp, tool, {key: handle})
    assert preview["deleted"] is False
    return dict(ok(mcp, tool, {key: handle, "confirm_token": preview["confirm_token"]}))


# ---------------------------------------------------------------- catalogue


def test_catalogue(server: Callable[..., MCPServer], dms: Callable[..., MCPServer]) -> None:
    listed = {t.name: t for t in tools(dms())}
    assert set(listed) >= READ_TOOLS | WRITE_TOOLS
    assert not {t.name for t in tools(server("alice", [*ALL_PACKS, "dms"]))} & WRITE_TOOLS
    for name in READ_TOOLS | WRITE_TOOLS:
        t = listed[name]
        assert t.annotations is not None
        assert t.annotations.read_only_hint is (name in READ_TOOLS), name
        assert t.annotations.destructive_hint is (name in DESTRUCTIVE_TOOLS), name
        assert list(_strings_without_bound(t.input_schema)) == [], name


# ---------------------------------------------------------------- reads


def test_list_and_get_references_hide_deleted(dms: Callable[..., MCPServer]) -> None:
    mcp = dms()
    refs = ok(mcp, "dms.list_references", {"project": P1})["references"]
    assert [r["id"] for r in refs] == [2, 1]
    assert refs[1]["color"] == "red"
    assert refs[0]["type_label"] == "Research Paper (Public)"
    assert [r["id"] for r in ok(mcp, "dms.list_references", {"project": P1, "type": 2106})["references"]] == [
        2
    ]
    assert [
        r["id"] for r in ok(mcp, "dms.list_references", {"project": P1, "text": "style"})["references"]
    ] == [1]
    got = ok(mcp, "dms.get_reference", {"reference": "dms:resource:1"})["reference"]
    assert got["version"]
    assert got["project"] == P1
    assert error_code(mcp, "dms.get_reference", {"reference": "dms:resource:3"}) == "not_found"
    assert error_code(dms("nobody"), "dms.get_reference", {"reference": "dms:resource:1"}) == "not_found"


def test_private_notes_are_their_owners_only(dms: Callable[..., MCPServer]) -> None:
    assert [n["id"] for n in ok(dms(), "dms.list_notes", {"project": P1})["notes"]] == [2, 1]
    assert [n["id"] for n in ok(dms("dave"), "dms.list_notes", {"project": P1})["notes"]] == [4, 1]
    alice = dms()
    assert error_code(alice, "dms.get_note", {"note": "dms:note:4"}) == "not_found"
    assert error_code(alice, "dms.update_note", {"note": "dms:note:4", "version": "x", "title": "y"}) == (
        "not_found"
    )
    assert error_code(alice, "dms.delete_note", {"note": "dms:note:4"}) == "not_found"
    assert error_code(alice, "dms.get_note", {"note": "dms:note:3"}) == "not_found"  # deleted


# ---------------------------------------------------------------- create


def test_create_reference_as_the_web_ui_does(dms: Callable[..., MCPServer], tenant: Path) -> None:
    out = ok(
        dms(),
        "dms.create_reference",
        {"project": P1, "title": "Supplier price list", "url": "https://parts.example/prices"},
    )["reference"]
    assert out["handle"] == "dms:resource:4"  # MAX(id) + 1, the deleted row 3 included
    assert (out["status"], out["status_label"], out["type"], out["color"]) == (100000, "New", 1000, "black")
    r = row(
        tenant,
        "dms",
        "SELECT owner_id, owner, creation_date, color, project_id FROM resources WHERE id = 4",
        (),
    )
    assert (r["owner_id"], r["owner"], r["color"], r["project_id"]) == (2, "Alice Andersen", "#EEE", 1)
    assert r["creation_date"] == "2026-11-04 10:00:00"


def test_create_note_is_private_by_default(dms: Callable[..., MCPServer], tenant: Path) -> None:
    out = ok(dms(), "dms.create_note", {"project": P1, "title": "Call notes", "description": "Talked"})[
        "note"
    ]
    assert out["private"] is True
    r = row(tenant, "dms", "SELECT private, page_num, status, owner_id FROM notes WHERE id = ?", (out["id"],))
    assert (r["private"], r["page_num"], r["status"], r["owner_id"]) == (1, 0, 100000, 2)
    assert out["id"] not in [n["id"] for n in ok(dms("dave"), "dms.list_notes", {"project": P1})["notes"]]


def test_invalid_input_writes_nothing(dms: Callable[..., MCPServer], tenant: Path) -> None:
    mcp = dms()
    before = _count(tenant, "resources")
    base = {"project": P1, "title": "x", "url": "https://ok.example/"}
    assert error_code(mcp, "dms.create_reference", base | {"url": "ftp://files.example/a"}) == "validation"
    assert error_code(mcp, "dms.create_reference", base | {"url": "javascript:alert(1)"}) == "validation"
    assert error_code(mcp, "dms.create_reference", base | {"type": 9999}) == SCHEMA
    assert error_code(mcp, "dms.create_reference", base | {"title": "t" * 65}) == SCHEMA
    assert error_code(mcp, "dms.create_reference", base | {"project": "pm:project:999"}) == "not_found"
    assert _count(tenant, "resources") == before


# ---------------------------------------------------------------- update


def test_update_needs_the_current_version_and_keeps_the_owner(
    dms: Callable[..., MCPServer], tenant: Path
) -> None:
    dave = dms("dave")  # a team member, not the owner
    version = ok(dave, "dms.get_reference", {"reference": "dms:resource:1"})["reference"]["version"]
    assert error_code(
        dave, "dms.update_reference", {"reference": "dms:resource:1", "version": "stale", "title": "New"}
    ) == ("conflict")
    assert row(tenant, "dms", "SELECT title FROM resources WHERE id = 1", ())["title"] == "Style guide"
    out = ok(
        dave,
        "dms.update_reference",
        {"reference": "dms:resource:1", "version": version, "title": "Style guide v2", "category": "",
         "status": 700000},
    )["reference"]  # fmt: skip
    assert (out["title"], out["category"], out["status_label"]) == ("Style guide v2", None, "Completed")
    assert out["version"] != version
    assert out["url"] == "https://example.org/style"  # untouched
    r = row(tenant, "dms", "SELECT owner_id, owner FROM resources WHERE id = 1", ())
    assert (r["owner_id"], r["owner"]) == (2, "Alice Andersen")
    # the old version is now stale
    assert error_code(
        dave, "dms.update_reference", {"reference": "dms:resource:1", "version": version, "title": "x"}
    ) == ("conflict")


def test_update_note(dms: Callable[..., MCPServer]) -> None:
    mcp = dms()
    version = ok(mcp, "dms.get_note", {"note": "dms:note:2"})["note"]["version"]
    out = ok(mcp, "dms.update_note", {"note": "dms:note:2", "version": version, "private": False})["note"]
    assert out["private"] is False
    assert 2 in [n["id"] for n in ok(dms("dave"), "dms.list_notes", {"project": P1})["notes"]]


# ---------------------------------------------------------------- delete


def test_delete_reference_marks_deleted_and_erases(dms: Callable[..., MCPServer], tenant: Path) -> None:
    mcp = dms()
    preview = ok(mcp, "dms.delete_reference", {"reference": "dms:resource:1"})
    assert preview["deleted"] is False
    assert preview["record"]["title"] == "Style guide"
    assert row(tenant, "dms", "SELECT status FROM resources WHERE id = 1", ())["status"] == 100000
    done = ok(
        mcp,
        "dms.delete_reference",
        {"reference": "dms:resource:1", "confirm_token": preview["confirm_token"]},
    )
    assert done["deleted"] is True
    r = row(
        tenant,
        "dms",
        "SELECT status, title, url, description, category, color, comments, owner_id, project_id, type,"
        " creation_date FROM resources WHERE id = 1",
        (),
    )
    assert (r["status"], r["title"], r["url"], r["description"], r["category"], r["color"]) == (
        -1, "", None, None, None, None,
    )  # fmt: skip
    assert (r["owner_id"], r["project_id"], r["type"], r["creation_date"]) == (
        2,
        1,
        1000,
        "2026-10-01 09:00:00",
    )
    assert error_code(mcp, "dms.get_reference", {"reference": "dms:resource:1"}) == "not_found"
    assert error_code(
        mcp,
        "dms.delete_reference",
        {"reference": "dms:resource:1", "confirm_token": preview["confirm_token"]},
    ) == ("not_found")
    assert error_code(
        mcp, "dms.update_reference", {"reference": "dms:resource:1", "version": "x", "title": "y"}
    ) == ("not_found")


def test_delete_note_marks_deleted_and_erases(dms: Callable[..., MCPServer], tenant: Path) -> None:
    assert _delete(dms(), "dms.delete_note", "note", "dms:note:1")["deleted"] is True
    r = row(tenant, "dms", "SELECT status, title, description, color FROM notes WHERE id = 1", ())
    assert (r["status"], r["title"], r["description"], r["color"]) == (-1, "", None, None)


def test_a_deleted_id_is_not_reused(dms: Callable[..., MCPServer]) -> None:
    mcp = dms()
    new = ok(mcp, "dms.create_reference", {"project": P1, "title": "Temp", "url": "https://t.example/"})
    assert new["reference"]["id"] == 4
    _delete(mcp, "dms.delete_reference", "reference", "dms:resource:4")
    again = ok(mcp, "dms.create_reference", {"project": P1, "title": "Next", "url": "https://n.example/"})
    assert again["reference"]["id"] == 5


def test_confirm_token_is_bound_to_user_and_record(dms: Callable[..., MCPServer]) -> None:
    alice, dave = dms(), dms("dave")
    token = ok(alice, "dms.delete_reference", {"reference": "dms:resource:1"})["confirm_token"]
    args = {"reference": "dms:resource:1", "confirm_token": token}
    assert error_code(dave, "dms.delete_reference", args) == "validation"  # another user
    assert error_code(alice, "dms.delete_reference", args | {"reference": "dms:resource:2"}) == "validation"
    assert error_code(alice, "dms.delete_reference", args | {"confirm_token": "garbage"}) == "validation"
    version = ok(alice, "dms.get_reference", {"reference": "dms:resource:1"})["reference"]["version"]
    ok(alice, "dms.update_reference", {"reference": "dms:resource:1", "version": version, "comments": "edit"})
    assert error_code(alice, "dms.delete_reference", args) == "conflict"  # changed since the preview


# ---------------------------------------------------------------- membership and rights


def test_only_project_members_may_write(dms: Callable[..., MCPServer]) -> None:
    create = {"project": P1, "title": "Member test", "url": "https://m.example/"}
    erin = dms("erin")  # every right, no membership
    assert error_code(erin, "dms.create_reference", create) == "not_found"
    assert error_code(erin, "dms.create_note", {"project": P1, "title": "x"}) == "not_found"
    assert error_code(erin, "dms.delete_reference", {"reference": "dms:resource:1"}) == "not_found"
    version = ok(erin, "dms.get_reference", {"reference": "dms:resource:1"})["reference"][
        "version"
    ]  # may read
    assert error_code(
        erin, "dms.update_reference", {"reference": "dms:resource:1", "version": version, "title": "x"}
    ) == ("not_found")
    ok(dms("dave"), "dms.create_reference", create)  # team member
    ok(dms("admin"), "dms.create_reference", create)  # team owner (and administrator)
    ok(dms(), "dms.create_reference", create)  # project owner


def test_members_may_write_on_a_closed_project(dms: Callable[..., MCPServer]) -> None:
    out = ok(dms(), "dms.create_note", {"project": "pm:project:2", "title": "Lessons learned"})
    assert out["note"]["project"] == "pm:project:2"


def test_rights_come_first(dms: Callable[..., MCPServer]) -> None:
    create = {"project": P1, "title": "x", "url": "https://x.example/"}
    assert error_code(dms("nobody"), "dms.create_reference", create) == "not_permitted"
    assert error_code(dms("bob"), "dms.delete_note", {"note": "dms:note:1"}) == "not_permitted"


def test_writes_kill_switch_hides_them(mvp_registry: Path, tenant: Path) -> None:
    settings = Settings.model_validate(
        {
            "registry": {"path": str(mvp_registry)},
            "data": {"dbroot": str(tenant)},
            "auth": {"local_user": "alice"},
            "tools": {"packs": [*ALL_PACKS, "dms", "dms_write"]},
            "kill_switches": {"writes": True},
        }
    )
    mcp, _ = build_runtime(settings, {}, clock=lambda: NOW)
    assert not {t.name for t in tools(mcp)} & WRITE_TOOLS
    assert error_code(mcp, "dms.delete_note", {"note": "dms:note:1"}) == "disabled"
    is_error, _ = call(mcp, "dms.list_references", {"project": P1})
    assert not is_error


# ---------------------------------------------------------------- confirmation tokens


def test_confirm_signer_expiry_and_version() -> None:
    now = [1000.0]
    s = ConfirmSigner(clock=lambda: now[0])
    t = s.issue(principal="p", action="a", subject="s", version="v1")
    s.check(t, principal="p", action="a", subject="s", version="v1")
    with pytest.raises(ConflictError):
        s.check(t, principal="p", action="a", subject="s", version="v2")
    now[0] += 601
    with pytest.raises(ValidationError):
        s.check(t, principal="p", action="a", subject="s", version="v1")
    with pytest.raises(ValidationError):
        ConfirmSigner().check(t, principal="p", action="a", subject="s", version="v1")  # another key


# ---------------------------------------------------------------- vacuum


def _bloated(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, description TEXT)")
    con.executemany("INSERT INTO notes (description) VALUES (?)", [("x" * 4000,) for _ in range(300)])
    con.commit()
    con.execute("UPDATE notes SET description = NULL")
    con.commit()
    con.close()


def test_vacuum_shrinks_the_file(tmp_path: Path) -> None:
    db = tmp_path / "dms.s3db"
    _bloated(db)
    r = vacuum(db)
    assert r.outcome == "vacuumed"
    assert r.size_after < r.size_before
    assert db.stat().st_size == r.size_after


def test_vacuum_skips_a_database_in_use(tmp_path: Path) -> None:
    db = tmp_path / "dms.s3db"
    _bloated(db)
    holder = sqlite3.connect(db, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")  # the web UI is writing
    try:
        r = vacuum(db, lock_wait_ms=50)
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert r.outcome == "locked"
    assert r.size_after == r.size_before


def test_vacuum_needs_space_and_refuses_templates(tmp_path: Path) -> None:
    db = tmp_path / "dms.s3db"
    _bloated(db)
    assert vacuum(db, free_space=lambda _: 0).outcome == "no_space"
    template = tmp_path / "data" / "template"
    template.mkdir(parents=True)
    t = template / "dms.s3db"
    _bloated(t)
    size = t.stat().st_size
    assert vacuum(t).outcome == "template"
    assert t.stat().st_size == size
    assert vacuum(tmp_path / "missing.s3db").outcome == "missing"


def test_vacuum_command(
    mvp_registry: Path,
    tenant: Path,
    write_yaml: Callable[[str, Any], Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    cfg = write_yaml("c.yaml", {"registry": {"path": str(mvp_registry)}, "data": {"dbroot": str(tenant)}})
    assert main(["maintenance", "vacuum", "--config", str(cfg)]) == 0
    out = capsys.readouterr().out
    assert "vacuumed" in out
    assert str(tenant / "dms.s3db") in out
    assert main(["maintenance", "vacuum", "--config", str(cfg), "--datasource", "nope"]) == EXIT_STARTUP
