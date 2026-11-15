"""Space reclaim for webos databases: ``VACUUM`` (MPC001-287 requirement 12).

Deleting a reference or a note empties its content (``cerp.tools.dms_write``), which leaves free pages in
``dms.s3db``; ``VACUUM`` rewrites the file without them. It is run from time to time by
``cerp maintenance vacuum``, scheduled by the service's timer, never by a tool call. Rules:

* **Never in the way of the web UI.** ``VACUUM`` holds the database lock for its whole run, and the C++ web
  UI writes the same file. The connection uses a short busy timeout; if the lock is not had in time, the
  database is skipped and tried again next run.
* **Disk space.** ``VACUUM`` writes a full copy of the database, so it starts only when the free space in the
  database's folder is at least the database's size.
* **Never the templates.** A database inside a ``data/template`` folder is refused (CLAUDE.md).
* The schema and journal mode are not changed; ``VACUUM`` keeps both.

This module imports nothing else from cerp (MPC001-005).
"""

from __future__ import annotations

import itertools
import logging
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

log = logging.getLogger("cerp.data")

LOCK_WAIT_MS: Final = 2000

Outcome = Literal["vacuumed", "locked", "no_space", "missing", "template", "error"]


@dataclass(frozen=True)
class VacuumResult:
    path: Path
    outcome: Outcome
    size_before: int = 0
    size_after: int = 0


def _is_template(path: Path) -> bool:
    parts = [p.lower() for p in path.resolve().parts]
    return any(a == "data" and b == "template" for a, b in itertools.pairwise(parts))


def vacuum(
    path: Path,
    *,
    lock_wait_ms: int = LOCK_WAIT_MS,
    free_space: Callable[[Path], int] = lambda p: shutil.disk_usage(p).free,
) -> VacuumResult:
    """``VACUUM`` one database file, or say why not."""
    path = Path(path)
    if _is_template(path):
        log.error("vacuum refused: %s is a template database", path)
        return VacuumResult(path, "template")
    if not path.is_file():
        return VacuumResult(path, "missing")
    before = path.stat().st_size
    if free_space(path.parent) < before:
        log.warning("vacuum skipped: not enough free space for %s (%d bytes)", path, before)
        return VacuumResult(path, "no_space", before, before)
    outcome = _run(path, lock_wait_ms)
    after = path.stat().st_size
    if outcome == "vacuumed":
        log.info("vacuumed %s: %d -> %d bytes", path, before, after)
    return VacuumResult(path, outcome, before, after)


def _run(path: Path, lock_wait_ms: int) -> Outcome:
    try:
        con = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=rw", uri=True, timeout=lock_wait_ms / 1000, isolation_level=None
        )
        try:
            con.execute(f"PRAGMA busy_timeout = {int(lock_wait_ms)}")
            con.execute("VACUUM")
        finally:
            con.close()
    except sqlite3.Error as exc:
        text = str(exc).lower()
        if isinstance(exc, sqlite3.OperationalError) and ("locked" in text or "busy" in text):
            log.info("vacuum skipped: %s is in use; trying again next run", path)
            return "locked"
        log.warning("vacuum failed for %s: %s", path, type(exc).__name__)
        return "error"
    return "vacuumed"
