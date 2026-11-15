"""Project membership, as webos computes "my projects" (MPC001-287 requirement 15).

webos (``objects/modules/projects/resource/view/applet.list.all.cfmx``, queries ``getMyTeams`` and
``getMyProjects``) treats a user as a member of a project when the user

* owns the project (``pm.projects.owner_id``), or
* owns the project's team (``org.teams.owner_id`` for ``pm.projects.team_id``), or
* is a member of that team (``org.team_members.user_id``).

Unlike that query, the project's stage does not matter: members may also work on deferred, cancelled,
completed and closed projects (owner decision, 2026-11-14). Administrators are members only if one of the
rules above makes them so. Any failure to read the data denies (fail closed).
"""

from __future__ import annotations

import sqlite3
from typing import Any, Final

from cerp.auth.authorize import Caller
from cerp.protocol.errors import NotFound
from cerp.tools.context import Reads, ToolContext

READS: Final[Reads] = {
    ("pm", "projects"): ("id", "owner_id", "team_id"),
    ("org", "teams"): ("id", "owner_id"),
    ("org", "team_members"): ("team_id", "user_id"),
}

_PROJECT: Final = "SELECT id, owner_id, team_id FROM projects WHERE id = ?"
_IN_TEAM: Final = """
SELECT 1 FROM teams WHERE id = :team AND owner_id = :user
UNION ALL
SELECT 1 FROM team_members WHERE team_id = :team AND user_id = :user
LIMIT 1
"""


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def is_member(ctx: ToolContext, caller: Caller, project_id: int) -> bool:
    """True if the project exists and the caller is one of its members."""
    try:
        project = ctx.one("pm", _PROJECT, (project_id,))
        if project is None:
            return False
        if _as_int(project["owner_id"]) == caller.user_id:
            return True
        team = _as_int(project["team_id"])
        if team <= 0:
            return False
        return ctx.one("org", _IN_TEAM, {"team": team, "user": caller.user_id}) is not None
    except (sqlite3.Error, OSError, KeyError):
        return False


def require_member(ctx: ToolContext, caller: Caller, project_id: int, what: str) -> None:
    """Raise :class:`NotFound` unless the caller is a member: to a non-member, the project does not exist."""
    if not is_member(ctx, caller, project_id):
        raise NotFound(f"{what} not found")
