"""Every tool states all four MCP annotations (CERP001-003 G2): the chat decides card or no card from them."""

from __future__ import annotations

from collections.abc import Callable

from mcp.server.mcpserver import MCPServer

from tests.test_readonly_tools import mvp_registry, server, tenant, tools

__all__ = ["mvp_registry", "server", "tenant"]  # fixtures used by name

EVERY_PACK = ["pm", "crm", "dms", "im", "personal", "pm_write", "personal_write", "crm_write", "dms_write"]


def test_every_tool_has_all_four_hints(server: Callable[..., MCPServer]) -> None:
    listed = tools(server("alice", EVERY_PACK))
    assert len(listed) > 50
    for t in listed:
        a = t.annotations
        assert a is not None, t.name
        hints = (a.read_only_hint, a.destructive_hint, a.idempotent_hint, a.open_world_hint)
        assert all(isinstance(h, bool) for h in hints), t.name
        assert a.open_world_hint is False, t.name  # nothing reaches outside the business's data (G15)
        if a.read_only_hint:
            assert a.destructive_hint is False, t.name
            assert a.idempotent_hint is True, t.name
        if t.name.split(".")[1].startswith("delete_"):
            assert a.read_only_hint is False, t.name


def test_reads_and_writes_are_told_apart(server: Callable[..., MCPServer]) -> None:
    by_name = {t.name: t.annotations for t in tools(server("alice", EVERY_PACK))}
    for name in ("crm.find_contact", "crm.get_vendor", "im.search_tickets", "pm.my_tasks", "dms.get_note"):
        assert by_name[name].read_only_hint is True, name
    for name in ("pm.create_task", "crm.update_contact", "personal.delete_reminder", "dms.delete_note"):
        assert by_name[name].read_only_hint is False, name
    assert by_name["dms.delete_note"].destructive_hint is True  # behind a confirmation token
