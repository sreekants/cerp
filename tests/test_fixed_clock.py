"""A fixed clock for eval runs on fixture tenants (CERP001-003 N13)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from cerp.app.config import Settings
from cerp.app.server import build_runtime
from tests.test_readonly_tools import ALL_PACKS, _settings, mvp_registry, ok, tenant

__all__ = ["mvp_registry", "tenant"]  # fixtures used by name


def test_fixed_clock_sets_today(mvp_registry: Path, tenant: Path) -> None:
    raw = _settings(mvp_registry, tenant, "alice", ALL_PACKS).model_dump(mode="json")
    s = Settings.model_validate({**raw, "server": {**raw["server"], "fixed_clock": "2026-11-25T09:00:00"}})
    mcp, _ = build_runtime(s, {})
    assert ok(mcp, "personal.my_day")["as_of"] == "2026-11-25"
    assert ok(mcp, "pm.my_tasks")["as_of"] == "2026-11-25"


def test_fixed_clock_is_loopback_only() -> None:
    with pytest.raises(ValidationError, match="fixed_clock requires a loopback"):
        Settings.model_validate(
            {"server": {"fixed_clock": "2026-11-25T09:00:00"}, "http": {"host": "10.0.0.5"}}
        )
