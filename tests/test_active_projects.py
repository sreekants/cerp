"""Active projects only (CERP001-003 N5, journal 16): pm reads leave out Deferred (600000) and above.

Base tenant (``tests/mvp_tenant.py``): project 1 In Progress, 2 Closed, 3 Not Started. Added here: 4 Deferred
with a task for alice, 5 with no stage, and 6, a Deferred sub-project of 1.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer

from cerp.app.server import build_runtime
from tests.mvp_tenant import NOW
from tests.test_readonly_tools import ALL_PACKS, _settings, error_code, mvp_registry, ok, server, tenant

__all__ = ["mvp_registry", "server", "tenant"]  # fixtures used by name


@pytest.fixture
def more(tenant: Path) -> Path:
    con = sqlite3.connect(tenant / "pm.s3db")
    con.executemany(
        "INSERT INTO projects (id, name, stage, owner_id, owner, parent_id, end_date, creation_date)"
        " VALUES (?, ?, ?, 2, 'Alice Andersen', ?, ?, '2026-09-01 09:00:00')",
        [
            (4, "Website refresh", 600000, 0, "2026-11-01 00:00:00"),
            (5, "No stage", None, 0, None),
            (6, "Deferred part", 600000, 1, None),
        ],
    )
    con.execute(
        "INSERT INTO todo_lists (id, project_id, owner_id, title, status) VALUES (40, 4, 2, 'Refresh', 20000)"
    )
    con.execute(
        "INSERT INTO todo_list_items (id, todo_list_id, description, status, assigned_to, due_date,"
        " estimated) VALUES (40, 40, 'Pick fonts', 10000, 2, '2026-11-05 00:00:00', 5)"
    )
    con.commit()
    con.close()
    return tenant


@pytest.fixture
def chat(mvp_registry: Path, more: Path) -> Callable[..., MCPServer]:
    """A server whose default is active projects only, as the chat's client is configured."""

    def make(user: str = "alice") -> MCPServer:
        s = _settings(mvp_registry, more, user, ALL_PACKS)
        s = s.model_copy(update={"tools": s.tools.model_copy(update={"active_projects_only": True})})
        mcp, _ = build_runtime(s, {}, clock=lambda: NOW)
        return mcp

    return make


def _names(page: dict[str, Any]) -> set[str]:
    return {p["name"] for p in page["projects"]}


def _task_ids(tasks: dict[str, Any]) -> set[int]:
    return {t["id"] for k in ("overdue", "today", "this_week", "later", "no_date") for t in tasks[k]}


def test_search_projects(
    server: Callable[..., MCPServer], chat: Callable[..., MCPServer], more: Path
) -> None:
    every = {"Website rebuild", "Old intranet", "Riverside", "Website refresh", "No stage", "Deferred part"}
    active = {"Website rebuild", "Riverside"}
    assert _names(ok(server(), "pm.search_projects", {"limit": 100})) == every  # the default is unchanged
    assert _names(ok(server(), "pm.search_projects", {"limit": 100, "active_only": True})) == active
    assert _names(ok(chat(), "pm.search_projects", {"limit": 100})) == active  # the chat's default
    assert _names(ok(chat(), "pm.search_projects", {"limit": 100, "active_only": False})) == every
    # open_only (cancelled, completed and closed out) still counts Deferred: the bug of journal 16
    assert "Website refresh" in _names(ok(server(), "pm.search_projects", {"limit": 100, "open_only": True}))


def test_one_project(server: Callable[..., MCPServer], chat: Callable[..., MCPServer], more: Path) -> None:
    for tool in ("pm.get_project", "pm.board", "pm.timeline"):
        assert error_code(chat(), tool, {"project": "pm:project:4"}) == "not_found"
        assert error_code(chat(), tool, {"project": "pm:project:5"}) == "not_found"
        ok(chat(), tool, {"project": "pm:project:4", "active_only": False})
        ok(server(), tool, {"project": "pm:project:4"})
        ok(chat(), tool, {"project": "pm:project:1"})
    subs = ok(chat(), "pm.get_project", {"project": "pm:project:1"})["subprojects"]
    assert "Deferred part" not in {s["name"] for s in subs}
    subs = ok(server(), "pm.get_project", {"project": "pm:project:1"})["subprojects"]
    assert "Deferred part" in {s["name"] for s in subs}


def test_not_active_says_why(chat: Callable[..., MCPServer]) -> None:
    async def go() -> str:
        async with Client(chat()) as c:
            r = await c.call_tool("pm.get_project", {"project": "pm:project:4"})
            return str(r.structured_content)

    text = anyio.run(go)
    assert "Deferred" in text
    assert "active_only=false" in text


def test_tasks_and_workload(server: Callable[..., MCPServer], chat: Callable[..., MCPServer]) -> None:
    assert 40 in _task_ids(ok(server(), "pm.my_tasks"))
    assert 40 not in _task_ids(ok(chat(), "pm.my_tasks"))
    assert 6 in _task_ids(ok(chat(), "pm.my_tasks"))  # a personal list has no project and always counts
    assert 40 in _task_ids(ok(chat(), "pm.my_tasks", {"active_only": False}))

    def due(mcp: MCPServer, args: dict[str, Any]) -> float:
        load = ok(mcp, "pm.workload", {"weeks": 1, "start": "2026-11-02", **args})
        return sum(w["estimated_due"] for p in load["people"] if p["user_id"] == 2 for w in p["weeks"])

    assert due(server(), {}) - due(chat(), {}) == 5  # "Pick fonts" is in the Deferred project
    assert due(chat(), {"active_only": False}) == due(server(), {})


def test_my_day_follows_the_default(server: Callable[..., MCPServer], chat: Callable[..., MCPServer]) -> None:
    def ids(mcp: MCPServer) -> set[int]:
        day = ok(mcp, "personal.my_day")
        return {i["id"] for k in ("overdue", "today", "this_week") for i in day[k] if i["kind"] == "task"}

    assert 40 in ids(server())
    assert 40 not in ids(chat())
