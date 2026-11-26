"""Structured errors on every failure the chat can meet (CERP001-003 G11).

Every error the model sees has ``code``, ``message``, ``retryable`` and a correlation id, and ``field`` when
an argument is at fault, so the worker retries only what is retryable and tells the user the truth.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import anyio
from mcp import Client
from mcp.server.mcpserver import MCPServer

from cerp.protocol.boundary import sdk_error
from cerp.protocol.errors import BUSINESS_CODES
from tests.test_readonly_tools import mvp_registry, server, tenant

__all__ = ["mvp_registry", "server", "tenant"]  # fixtures used by name


def error(mcp: MCPServer, tool: str, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    async def go() -> tuple[str, dict[str, Any]]:
        async with Client(mcp) as c:
            r = await c.call_tool(tool, args)
            assert r.is_error
            assert r.structured_content is not None
            return r.content[0].text, r.structured_content["error"]

    return anyio.run(go)


def _complete(err: dict[str, Any]) -> None:
    assert err["code"] in (*BUSINESS_CODES, "tool_error")
    assert isinstance(err["message"], str)
    assert err["message"]
    assert isinstance(err["retryable"], bool)
    assert err["correlation_id"]


def test_schema_rejections_name_the_field(server: Callable[..., MCPServer]) -> None:
    _, err = error(server(), "pm.search_projects", {"limit": "x"})
    _complete(err)
    assert (err["code"], err["field"], err["retryable"]) == ("validation", "limit", False)
    assert "integer" in err["message"]
    assert "pydantic.dev" not in err["message"]
    _, err = error(server(), "crm.find_vendor", {"status": 1234})
    assert err["field"] == "status"
    assert "1000 or 5000" in err["message"]


def test_unknown_tool_is_not_found(server: Callable[..., MCPServer]) -> None:
    _, err = error(server(), "pm.nothing", {})
    _complete(err)
    assert err["code"] == "not_found"


def test_business_errors_are_complete(server: Callable[..., MCPServer]) -> None:
    for tool, args, code in (
        ("pm.get_project", {"project": "pm:project:999"}, "not_found"),
        ("crm.find_contact", {}, "validation"),
        ("pm.get_project", {"project": "crm:account:1"}, "validation"),
    ):
        _, err = error(server(), tool, args)
        _complete(err)
        assert err["code"] == code
    _, err = error(server("bob"), "crm.find_contact", {"name": "x"})
    assert err["code"] == "not_permitted"


def test_unreadable_database_is_unavailable_and_retryable(
    server: Callable[..., MCPServer], tenant: Path
) -> None:
    mcp = server()
    (tenant / "crm.s3db").write_bytes(b"this is not a database" * 100)  # a file being replaced, say
    text, err = error(mcp, "crm.find_contact", {"name": "kari"})
    _complete(err)
    assert (err["code"], err["retryable"]) == ("unavailable", True)
    assert "crm.s3db" not in text  # no paths or SQL reach the client
    assert "SELECT" not in text


def test_sdk_error_parsing() -> None:
    text = "Error executing tool x: 1 validation error for xArguments\nlimit\n  Input bad [type=x]"
    assert sdk_error(text)["field"] == "limit"
    assert sdk_error("Unknown tool: a.b")["code"] == "not_found"
    assert sdk_error("something else")["code"] == "tool_error"
