"""The incident service write pack and the workflow reads, end to end through the MCP client.

Covers MPC001-173 (create, pre-flight checks, duplicate warning), MPC001-174 requirement 4 (find similar),
MPC001-175 (transitions, with the MPC001-171 state model of 2026-12-06: lang.en types on the development
ladder, 400 Incident, 500 Service Request and 600 Problem on the service states), MPC001-176 requirement 2
(restricted update fields), MPC001-178 (comments, watchers), the guardrails of MPC001-169 (rights through the
authorization port, nothing deleted, closing and description rewrites confirmed) and the CERP001-003 write
safety the other packs have (expected_version, idempotency_key, untrusted free text).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from mcp.server.mcpserver import MCPServer

from cerp.app.config import Settings
from cerp.app.server import build_runtime
from cerp.tools.im import CATEGORY, LADDER, SERVICE, similarity, transitions, words
from cerp.tools.labels import TICKET_STATUS
from tests.mvp_tenant import NOW
from tests.test_args import _strings_without_bound
from tests.test_readonly_tools import ALL_PACKS, _settings, call, error_code, mvp_registry, ok, tenant, tools
from tests.test_write_tools import SCHEMA

__all__ = ["mvp_registry", "tenant"]  # fixtures used by name

READ_TOOLS = {"im.find_similar", "im.list_transitions"}
WRITE_TOOLS = {
    "im.create_ticket",
    "im.update_ticket",
    "im.transition_ticket",
    "im.add_comment",
    "im.add_watcher",
}


def _untrusted(text: str) -> dict[str, Any]:
    return {"untrusted": True, "text": text}


@pytest.fixture
def im_tenant(tenant: Path) -> Path:
    """Products 1001 (no components), 1002 (platform, ui) and 1003 (platform). Ticket 1001 becomes an
    Incident (400) in product 1002, ticket 1003 a Defect (Fixed) in product 1002; ticket 1002 keeps no type.
    Ticket 1004 is deleted."""
    con = sqlite3.connect(tenant / "im.s3db")
    try:
        con.executescript(
            """
            INSERT INTO released_products (id, name, description, status) VALUES
              (1001, 'WaterDesk', '', 1000), (1002, 'Portal', '', 1000), (1003, 'Gateway', '', 1000);
            INSERT INTO product_components (id, name, released_product_id) VALUES
              (1001, 'platform', 1002), (1002, 'ui', 1002), (1003, 'platform', 1003);
            UPDATE tickets SET type = 400, released_product_id = 1002, product_component_id = 1002,
              description = 'The login page rejects valid passwords after the upgrade' WHERE id = 1001;
            UPDATE tickets SET type = 100, released_product_id = 1002, product_component_id = 0
              WHERE id = 1003;
            UPDATE tickets SET released_product_id = 1001 WHERE id = 1002;
            INSERT INTO tickets (id, short_name, status, type, released_product_id, creation_time)
              VALUES (1004, 'Login fails', -1, 400, 1002, '2026-10-01 08:00:00');
            INSERT INTO ticket_comments (ticket_id, creation_time, owner_id, owner, body, source)
              VALUES (1001, '2026-10-29 09:00:00', 2, 'Alice Andersen', 'Seen on two accounts', 'web');
            """
        )
        con.commit()
    finally:
        con.close()
    return tenant


@pytest.fixture
def im(mvp_registry: Path, im_tenant: Path, tmp_path: Path) -> Callable[..., MCPServer]:
    """A server with the idempotency store (``data.state_dir``), as deployed, so write tools take a key."""

    def make(user: str = "alice", write: bool = True) -> MCPServer:
        s = _settings(mvp_registry, im_tenant, user, [*ALL_PACKS, "im", *(["im_write"] if write else [])])
        s = Settings.model_validate(
            {
                **s.model_dump(mode="json"),
                "data": {"dbroot": str(im_tenant), "state_dir": str(tmp_path / "state")},
            }
        )
        mcp, _ = build_runtime(s, {}, clock=lambda: NOW)
        return mcp

    return make


def db(dbroot: Path, statement: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    con = sqlite3.connect(f"{(dbroot / 'im.s3db').as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return con.execute(statement, params).fetchall()
    finally:
        con.close()


def _ticket(dbroot: Path, tid: int) -> sqlite3.Row:
    return db(dbroot, "SELECT * FROM tickets WHERE id = ?", (tid,))[0]


def _count(dbroot: Path) -> int:
    return len(db(dbroot, "SELECT id FROM tickets"))


# ---------------------------------------------------------------- catalogue


def test_write_tools_listed_only_with_their_pack(im: Callable[..., MCPServer]) -> None:
    read_only = {t.name for t in tools(im(write=False))}
    assert read_only >= READ_TOOLS
    assert not read_only & WRITE_TOOLS
    listed = {t.name: t for t in tools(im())}
    assert set(listed) >= READ_TOOLS | WRITE_TOOLS
    for name in READ_TOOLS | WRITE_TOOLS:
        t = listed[name]
        assert t.annotations is not None
        assert t.annotations.read_only_hint is (name in READ_TOOLS), name
        assert list(_strings_without_bound(t.input_schema)) == [], name
        props = set(t.input_schema.get("properties", {}))
        assert ("idempotency_key" in props) is (name in WRITE_TOOLS), name  # CERP001-003 G9
    assert listed["im.transition_ticket"].annotations.destructive_hint is True  # type: ignore[union-attr]
    assert not {"priority", "severity", "status", "type"} & set(
        listed["im.update_ticket"].input_schema["properties"]
    )


# ---------------------------------------------------------------- reads


def test_get_ticket_has_state_and_moves(im: Callable[..., MCPServer]) -> None:
    t = ok(im(write=False), "im.get_ticket", {"ticket": "im:ticket:1001"})["ticket"]
    assert (t["state"], t["category"], t["type_label"]) == ("New", "open", "Incident")
    assert [m["status"] for m in t["transitions"]] == [1500, 1700, 4500, 5000]


def test_search_by_category(im: Callable[..., MCPServer]) -> None:
    mcp = im(write=False)
    assert [t["id"] for t in ok(mcp, "im.search_tickets", {"category": "open"})["tickets"]] == [1001]
    assert [t["id"] for t in ok(mcp, "im.search_tickets", {"category": "in progress"})["tickets"]] == [1003]
    assert ok(mcp, "im.search_tickets", {"type": 400})["total"] == 1  # the deleted 1004 is never counted


def test_find_similar_ranks_a_reworded_duplicate(im: Callable[..., MCPServer]) -> None:
    mcp = im(write=False)
    out = ok(
        mcp,
        "im.find_similar",
        {"title": "Login failing for users", "description": "valid passwords rejected"},
    )
    assert [s["ticket"]["id"] for s in out["similar"]] == [1001]  # not the deleted 1004
    assert 0 < out["similar"][0]["score"] < 1
    assert "login" in out["similar"][0]["reason"]
    assert ok(mcp, "im.find_similar", {"title": "Printer jam"})["similar"] == []


def test_list_transitions_explains_a_ticket_it_cannot_move(im: Callable[..., MCPServer]) -> None:
    mcp = im(write=False)
    out = ok(mcp, "im.list_transitions", {"ticket": "im:ticket:1002"})  # no type
    assert out["transitions"] == []
    assert "type" in out["message"]
    out = ok(mcp, "im.list_transitions", {"ticket": "im:ticket:1003"})  # Defect, Fixed
    assert [m["status"] for m in out["transitions"]] == [1000, 3000, 4000, 5000]
    assert next(m for m in out["transitions"] if m["status"] == 4000)["requires"] == ["resolution"]
    assert error_code(mcp, "im.list_transitions", {"ticket": "im:ticket:1004"}) == "not_found"  # deleted


def test_reads_and_writes_need_the_ticket_right(im: Callable[..., MCPServer]) -> None:
    mcp = im("bob")  # Projects group only: no Ticket rights
    assert error_code(mcp, "im.list_transitions", {"ticket": "im:ticket:1001"}) == "not_found"
    assert error_code(mcp, "im.find_similar", {"title": "x"}) == "not_permitted"
    assert error_code(
        mcp, "im.create_ticket", {"title": "x", "type": 400, "product": "im:released_product:1002"}
    ) == ("not_permitted")
    assert error_code(mcp, "im.add_comment", {"ticket": "im:ticket:1001", "body": "x"}) == "not_permitted"


# ---------------------------------------------------------------- create (MPC001-173)

NEW = {"title": "Export to CSV drops accents", "type": 100, "product": "im:released_product:1002"}


def test_create_ticket_fixed_values_and_reporter(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    out = ok(
        im(),
        "im.create_ticket",
        {
            **NEW,
            "description": "== Steps ==\n* export",
            "component": "im:product_component:1001",
            "assignee_id": 6,
            "account": "crm:account:1001",
            "due_date": "2026-11-20",
            "parent": "im:ticket:1003",
        },
    )
    assert out["created"] is True
    t = out["ticket"]
    assert t["handle"] == "im:ticket:1005"
    assert (t["state"], t["status_label"], t["priority_label"], t["severity_label"]) == (
        "Open", "Open", "Medium", "Error or Fault",
    )  # fmt: skip
    assert t["description"] == _untrusted("== Steps ==\n* export")  # CERP001-003 G12
    assert (t["product_name"], t["component_name"]) == ("Portal", "platform")
    assert len(t["version"]) == 32
    row = _ticket(im_tenant, 1005)
    assert (row["status"], row["type"], row["priority"], row["severity"], row["reproducible"]) == (
        1000,
        100,
        5,
        100,
        100,
    )
    assert (row["entered_by_id"], row["entered_by"]) == (2, "Alice Andersen")
    assert (row["owner_id"], row["owner"]) == (6, "Dave Dahl")
    assert row["creation_time"] == row["modification_time"] == "2026-11-04 10:00:00"
    assert row["due_date"] == "2026-11-20 00:00:00"
    assert (row["account_id"], row["release_id"], row["case_id"], row["work_order_id"]) == (1001, 0, 0, 0)
    assert db(
        im_tenant,
        "SELECT 1 FROM ticket_links WHERE linked_from = 1003 AND linked_to = 1005 AND link_type = 1",
    )


def test_create_ticket_warns_of_duplicates_first(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    mcp = im()
    args = {"title": "login fails", "type": 400, "product": "im:released_product:1002"}
    out = ok(mcp, "im.create_ticket", args)
    assert out["created"] is False
    assert [d["ticket"]["id"] for d in out["duplicates"]] == [1001]  # not the deleted 1004
    assert out["duplicates"][0]["reason"] == "same title"
    assert _count(im_tenant) == 4  # nothing written
    out = ok(mcp, "im.create_ticket", {**args, "confirm": True})
    assert out["created"] is True
    assert (out["ticket"]["state"], out["ticket"]["type_label"]) == ("New", "Incident")


def test_create_ticket_is_idempotent_with_a_key(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    mcp = im()
    args = {**NEW, "idempotency_key": "create-csv-accents-1"}
    first = ok(mcp, "im.create_ticket", args)
    again = ok(mcp, "im.create_ticket", args)
    assert again == first
    assert _count(im_tenant) == 5


def test_create_ticket_preflight_checks_write_nothing(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    mcp = im()
    is_error, content = call(mcp, "im.create_ticket", {**NEW, "component": "im:product_component:1003"})
    assert is_error
    assert (content["error"]["code"], content["error"]["field"]) == ("validation", "component")
    assert content["error"]["allowed"] == ["1001 platform", "1002 ui"]
    is_error, content = call(mcp, "im.create_ticket", {**NEW, "product": "im:released_product:9"})
    assert content["error"]["field"] == "product"
    assert content["error"]["allowed"] == ["1001 WaterDesk", "1002 Portal", "1003 Gateway"]
    assert error_code(mcp, "im.create_ticket", {**NEW, "parent": "im:ticket:9"}) == "validation"
    assert error_code(mcp, "im.create_ticket", {**NEW, "parent": "im:ticket:1004"}) == "validation"  # deleted
    assert error_code(mcp, "im.create_ticket", {**NEW, "assignee_id": 99}) == "validation"
    assert error_code(mcp, "im.create_ticket", {**NEW, "account": "crm:account:9"}) == "not_found"
    assert error_code(mcp, "im.create_ticket", {**NEW, "title": "x" * 81}) == SCHEMA
    assert error_code(mcp, "im.create_ticket", {**NEW, "title": "two\nlines"}) == SCHEMA
    assert error_code(mcp, "im.create_ticket", {**NEW, "type": 700}) == SCHEMA
    assert _count(im_tenant) == 4


# ---------------------------------------------------------------- update (MPC001-176 requirement 2)


def test_update_ticket_restricted_fields(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    mcp = im()
    change = {
        "ticket": "im:ticket:1001",
        "title": "Login fails after upgrade",
        "component": "im:product_component:1001",
        "due_date": "2026-11-30",
    }
    out = ok(mcp, "im.update_ticket", change)
    assert out["changed"] is True
    row = _ticket(im_tenant, 1001)
    assert (row["short_name"], row["product_component_id"]) == ("Login fails after upgrade", 1001)
    assert row["due_date"] == "2026-11-30 00:00:00"
    assert row["modification_time"] == "2026-11-04 10:00:00"
    assert row["creation_time"] == "2026-10-29 08:00:00"
    assert error_code(mcp, "im.update_ticket", {"ticket": "im:ticket:1001"}) == "validation"
    assert error_code(mcp, "im.update_ticket", {"ticket": "im:ticket:1001", "priority": 9}) == SCHEMA
    bad = {"ticket": "im:ticket:1001", "component": "im:product_component:1003"}
    assert error_code(mcp, "im.update_ticket", bad) == "validation"
    assert error_code(mcp, "im.update_ticket", {"ticket": "im:ticket:9", "title": "x"}) == "not_found"
    assert error_code(mcp, "im.update_ticket", {"ticket": "im:ticket:1004", "title": "x"}) == "not_found"


def test_update_with_a_stale_version_writes_nothing(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    mcp = im()
    version = ok(mcp, "im.get_ticket", {"ticket": "im:ticket:1001"})["ticket"]["version"]
    ok(
        mcp,
        "im.update_ticket",
        {"ticket": "im:ticket:1001", "title": "Changed by someone", "expected_version": version},
    )
    is_error, content = call(
        mcp, "im.update_ticket", {"ticket": "im:ticket:1001", "title": "Mine", "expected_version": version}
    )
    assert is_error
    assert content["error"]["code"] == "stale"
    assert _ticket(im_tenant, 1001)["short_name"] == "Changed by someone"


def test_rewriting_a_description_needs_a_token(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    mcp = im()
    args = {"ticket": "im:ticket:1001", "description": "New text"}
    preview = ok(mcp, "im.update_ticket", args)
    assert preview["changed"] is False
    assert preview["confirm_token"]
    assert _ticket(im_tenant, 1001)["description"].startswith("The login page")
    out = ok(mcp, "im.update_ticket", {**args, "confirm_token": preview["confirm_token"]})
    assert out["changed"] is True
    assert _ticket(im_tenant, 1001)["description"] == "New text"
    # the token was bound to the old row: it cannot be used again
    assert (
        error_code(mcp, "im.update_ticket", {**args, "confirm_token": preview["confirm_token"]}) == "conflict"
    )


# ---------------------------------------------------------------- transitions (MPC001-175)


def test_invalid_move_returns_the_allowed_ones(im: Callable[..., MCPServer]) -> None:
    is_error, content = call(im(), "im.transition_ticket", {"ticket": "im:ticket:1001", "to_status": 3000})
    assert is_error
    assert content["error"]["field"] == "to_status"
    assert content["error"]["allowed"] == [1500, 1700, 4500, 5000]


def test_on_hold_needs_a_reason_and_records_it(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    mcp = im()
    args = {"ticket": "im:ticket:1001", "to_status": 1700}
    assert error_code(mcp, "im.transition_ticket", args) == "validation"
    assert error_code(mcp, "im.transition_ticket", {**args, "reason": 100, "resolution": 100}) == "validation"
    out = ok(mcp, "im.transition_ticket", {**args, "reason": 100, "note": "Waiting for the customer's logs"})
    assert out["changed"] is True
    assert out["ticket"]["state"] == "On Hold"
    assert out["comment"]["body"] == _untrusted("[On Hold: customer] Waiting for the customer's logs")
    assert out["comment"]["source"] == "claude-mcp"
    row = _ticket(im_tenant, 1001)
    assert (row["status"], row["modification_time"]) == (1700, "2026-11-04 10:00:00")


def test_resolving_needs_a_resolution(im: Callable[..., MCPServer]) -> None:
    mcp = im()
    args = {"ticket": "im:ticket:1001", "to_status": 4500}
    is_error, content = call(mcp, "im.transition_ticket", args)
    assert is_error
    assert content["error"]["field"] == "resolution"
    out = ok(mcp, "im.transition_ticket", {**args, "resolution": 200})
    assert out["comment"]["body"] == _untrusted("[Resolved: workaround]")
    assert [m["status"] for m in out["ticket"]["transitions"]] == [1500, 5000]


def test_closing_needs_a_token(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    mcp = im()
    ok(mcp, "im.transition_ticket", {"ticket": "im:ticket:1001", "to_status": 4500, "resolution": 100})
    args = {"ticket": "im:ticket:1001", "to_status": 5000}
    preview = ok(mcp, "im.transition_ticket", args)
    assert preview["changed"] is False
    assert _ticket(im_tenant, 1001)["status"] == 4500
    assert error_code(mcp, "im.transition_ticket", {**args, "confirm_token": "x.y"}) == "validation"
    out = ok(mcp, "im.transition_ticket", {**args, "confirm_token": preview["confirm_token"]})
    assert out["ticket"]["status"] == 5000
    assert out["ticket"]["transitions"] == []
    assert _count(im_tenant) == 4  # closed, never deleted


def test_closing_an_unresolved_ticket_needs_a_resolution(im: Callable[..., MCPServer]) -> None:
    mcp = im()
    args = {"ticket": "im:ticket:1001", "to_status": 5000}
    assert error_code(mcp, "im.transition_ticket", args) == "validation"
    preview = ok(mcp, "im.transition_ticket", {**args, "resolution": 600})
    assert "not resolved" in preview["message"]
    out = ok(
        mcp, "im.transition_ticket", {**args, "resolution": 600, "confirm_token": preview["confirm_token"]}
    )
    assert out["comment"]["body"] == _untrusted("[Closed: withdrawn]")


def test_a_ticket_with_no_type_cannot_move(im: Callable[..., MCPServer]) -> None:
    is_error, content = call(im(), "im.transition_ticket", {"ticket": "im:ticket:1002", "to_status": 5000})
    assert is_error
    assert content["error"]["field"] == "ticket"


# ---------------------------------------------------------------- comments and watchers (MPC001-178)


def test_add_comment(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    mcp = im()
    c = ok(mcp, "im.add_comment", {"ticket": "im:ticket:1003", "body": "Fix is on the test server"})[
        "comment"
    ]
    assert (c["ticket_id"], c["owner_id"], c["owner"], c["source"]) == (
        1003,
        2,
        "Alice Andersen",
        "claude-mcp",
    )
    assert c["body"] == _untrusted("Fix is on the test server")
    assert c["creation_time"] == "2026-11-04 10:00:00"
    assert _ticket(im_tenant, 1003)["modification_time"] == "2026-11-04 10:00:00"
    assert error_code(mcp, "im.add_comment", {"ticket": "im:ticket:9", "body": "x"}) == "not_found"
    assert error_code(mcp, "im.add_comment", {"ticket": "im:ticket:1004", "body": "x"}) == "not_found"
    assert error_code(mcp, "im.add_comment", {"ticket": "im:ticket:1003", "body": ""}) == SCHEMA


def test_add_watcher_is_idempotent(im: Callable[..., MCPServer], im_tenant: Path) -> None:
    mcp = im()
    args = {"ticket": "im:ticket:1001", "email": "kari@example.no"}
    assert ok(mcp, "im.add_watcher", args) == {"added": True, "watchers": ["kari@example.no"]}
    assert ok(mcp, "im.add_watcher", {**args, "email": "KARI@example.no"})["added"] is False
    assert len(db(im_tenant, "SELECT id FROM ticket_subscribers")) == 1
    assert error_code(mcp, "im.add_watcher", {**args, "email": "not an address"}) == SCHEMA


# ---------------------------------------------------------------- workflow and similarity (units)


def test_workflow_tables_are_consistent() -> None:
    for wf in (LADDER, SERVICE):
        assert set(wf.moves) == set(wf.names)
        assert all(t in wf.names and t != s for s, targets in wf.moves.items() for t in targets)
        assert wf.moves[5000] == ()
        assert set(wf.names) <= set(CATEGORY) <= set(TICKET_STATUS)
    assert transitions(None, 1000) == []
    assert transitions(400, 2000) == []  # a ladder state on a service type: no moves
    assert [m["status"] for m in transitions(350, 1000)] == [2000, 3000, 4000, 5000]  # Cosmetic: ladder


def test_words_drop_short_and_stop_words() -> None:
    assert words("The login fails on Ubuntu 24") == {"login", "fails", "ubuntu"}
    assert words(None) == frozenset()


@given(st.text(max_size=80), st.text(max_size=80), st.one_of(st.none(), st.text(max_size=200)))
def test_similarity_is_bounded(a: str, b: str, body: str | None) -> None:
    score, shared = similarity(a, body, b, None)
    assert 0.0 <= score <= 1.0
    assert similarity(a, None, a, None)[0] == 1.0
    assert set(shared) <= words(a) | words(body) | words(b)
