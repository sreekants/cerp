"""Idempotency keys on write tools (CERP001-003 G9, MPC002-085), through the MCP client."""

from __future__ import annotations

import datetime as dt
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer

from cerp.app.config import Settings
from cerp.app.server import build_runtime
from cerp.data.idempotency import IdempotencyStore
from tests.mvp_tenant import NOW
from tests.test_readonly_tools import ALL_PACKS, _settings, call, error_code, mvp_registry, ok, tenant, tools
from tests.test_write_tools import SCHEMA

__all__ = ["mvp_registry", "tenant"]  # fixtures used by name

PACKS = [*ALL_PACKS, "pm_write", "personal_write", "crm_write"]


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def make(mvp_registry: Path, tenant: Path, state: Path) -> Callable[..., MCPServer]:
    def build(user: str = "alice", with_state: bool = True) -> MCPServer:
        s = _settings(mvp_registry, tenant, user, PACKS)
        if with_state:
            s = Settings.model_validate(
                {**s.model_dump(mode="json"), "data": {"dbroot": str(tenant), "state_dir": str(state)}}
            )
        mcp, _ = build_runtime(s, {}, clock=lambda: NOW)
        return mcp

    return build


def _tasks(tenant: Path) -> int:
    con = sqlite3.connect(tenant / "pm.s3db")
    try:
        return int(
            con.execute("SELECT count(*) FROM todo_list_items WHERE description = 'Once'").fetchone()[0]
        )
    finally:
        con.close()


ADD = {"todo_list": "pm:todo_list:1", "description": "Once", "idempotency_key": "post-491:change-1"}


def test_only_writes_take_a_key(make: Callable[..., MCPServer]) -> None:
    listed = {t.name: t for t in tools(make())}
    for name, t in listed.items():
        has = "idempotency_key" in t.input_schema.get("properties", {})
        assert has == (not t.annotations.read_only_hint), name
    without = {t.name: t for t in tools(make(with_state=False))}
    assert (
        "idempotency_key" not in without["pm.create_task"].input_schema["properties"]
    )  # no store, no promise


def test_repeat_writes_once(make: Callable[..., MCPServer], tenant: Path) -> None:
    mcp = make()
    first = ok(mcp, "pm.create_task", ADD)
    again = ok(mcp, "pm.create_task", ADD)
    assert again == first
    assert _tasks(tenant) == 1
    assert ok(make(), "pm.create_task", ADD) == first  # survives a restart: it is in the store
    assert _tasks(tenant) == 1
    other = ok(mcp, "pm.create_task", {**ADD, "idempotency_key": "post-491:change-2"})
    assert other["task"]["id"] != first["task"]["id"]
    assert ok(
        mcp, "pm.create_task", {k: v for k, v in ADD.items() if k != "idempotency_key"}
    )  # no key: as before
    assert _tasks(tenant) == 3


def test_same_key_other_change_is_refused(make: Callable[..., MCPServer], tenant: Path) -> None:
    mcp = make()
    ok(mcp, "pm.create_task", ADD)
    is_error, content = call(mcp, "pm.create_task", {**ADD, "description": "Twice"})
    assert is_error
    assert content["error"]["code"] == "conflict"
    assert content["error"]["field"] == "idempotency_key"
    assert (
        error_code(
            mcp, "pm.check_task", {"task": "pm:todo_list_item:3", "idempotency_key": ADD["idempotency_key"]}
        )
        == "conflict"
    )


def test_keys_belong_to_their_caller(make: Callable[..., MCPServer], tenant: Path) -> None:
    ok(make("alice"), "personal.add_reminder", {"title": "Mine", "idempotency_key": "same-key-1"})
    ok(make("bob"), "personal.add_reminder", {"title": "Mine", "idempotency_key": "same-key-1"})
    con = sqlite3.connect(tenant / "personal.s3db")
    owners = sorted(r[0] for r in con.execute("SELECT owner_id FROM personal_waitings WHERE title = 'Mine'"))
    con.close()
    assert owners == [2, 3]


def test_failed_write_frees_the_key(make: Callable[..., MCPServer], tenant: Path) -> None:
    mcp = make()
    bad = {**ADD, "todo_list": "pm:todo_list:999"}
    assert error_code(mcp, "pm.create_task", bad) == "not_found"
    ok(mcp, "pm.create_task", ADD)  # the same key now works for the real change
    assert _tasks(tenant) == 1


def test_bad_keys(make: Callable[..., MCPServer]) -> None:
    for key in ("short", "has space in it", "x" * 129):
        assert error_code(make(), "pm.create_task", {**ADD, "idempotency_key": key}) == SCHEMA


def test_store_expiry_and_running(state: Path, make: Callable[..., MCPServer]) -> None:
    make()  # migrates the store
    clock = [dt.datetime(2026, 11, 25, 9, tzinfo=dt.UTC)]
    store = IdempotencyStore(state / "cerp_state.s3db", clock=lambda: clock[0])
    assert store.reserve("static:alice", "k-12345678", "pm.create_task", "h1") is None
    running = store.reserve("static:alice", "k-12345678", "pm.create_task", "h1")
    assert running is not None
    assert running.same
    assert running.result is None  # still being made: the wrapper answers Busy
    store.finish("static:alice", "k-12345678", '{"x": 1}')
    done = store.reserve("static:alice", "k-12345678", "pm.create_task", "h1")
    assert done is not None
    assert done.result == '{"x": 1}'
    clock[0] += dt.timedelta(hours=25)
    assert store.reserve("static:alice", "k-12345678", "pm.create_task", "h2") is None  # expired, free again


def test_concurrent_repeats_write_once(make: Callable[..., MCPServer], tenant: Path) -> None:
    results: list[Any] = []
    servers = [make() for _ in range(4)]  # four workers of one deployment, sharing the store

    def go(mcp: MCPServer) -> None:
        results.append(call(mcp, "pm.create_task", ADD))

    threads = [threading.Thread(target=go, args=(m,)) for m in servers]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert _tasks(tenant) == 1
    assert len(results) == 4
    for is_error, content in results:
        assert not is_error or content["error"]["code"] == "busy"
