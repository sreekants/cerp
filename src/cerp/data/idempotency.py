"""Idempotency keys for write tools (CERP001-003 G9, MPC002-085), in MPC001-166's ``cerp_state`` store.

A write called with an ``idempotency_key`` is recorded once per caller and key: a repeat with the same tool
and arguments within 24 hours returns the first result and writes nothing; the same key with other arguments
is refused. A key is reserved before the write and released if the write fails, so a failed call may be
retried and two concurrent repeats can't both write.

Imports nothing else from cerp (MPC001-005).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

TTL: Final = dt.timedelta(hours=24)

_PURGE: Final = "DELETE FROM idempotency_keys WHERE created_at < ?"
_FIND: Final = "SELECT tool, args_hash, result FROM idempotency_keys WHERE key = ?"
_RESERVE: Final = """
INSERT INTO idempotency_keys (key, principal, tool, args_hash, result, created_at)
VALUES (?, ?, ?, ?, NULL, ?)
"""
_FINISH: Final = "UPDATE idempotency_keys SET result = ? WHERE key = ? AND result IS NULL"
_RELEASE: Final = "DELETE FROM idempotency_keys WHERE key = ? AND result IS NULL"


@dataclass(frozen=True)
class Seen:
    """What a key already holds: the same call (``same``), and its result, or None while it is running."""

    same: bool
    result: str | None


def _stamp(t: dt.datetime) -> str:
    return t.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass
class IdempotencyStore:
    path: Path
    clock: Callable[[], dt.datetime] = field(default=lambda: dt.datetime.now(dt.UTC))

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        con.execute("BEGIN IMMEDIATE")
        return con

    @staticmethod
    def row_key(principal: str, key: str) -> str:
        """Keys belong to their caller: two users' identical keys never meet."""
        return hashlib.sha256(f"{principal}\x1f{key}".encode()).hexdigest()

    def reserve(self, principal: str, key: str, tool: str, args_hash: str) -> Seen | None:
        """None if the key was free and is now reserved for this call; otherwise what it holds."""
        rk = self.row_key(principal, key)
        with closing(self._connect()) as con:
            try:
                now = self.clock()
                con.execute(_PURGE, (_stamp(now - TTL),))
                found = con.execute(_FIND, (rk,)).fetchone()
                if found is None:
                    con.execute(_RESERVE, (rk, principal, tool, args_hash, _stamp(now)))
                    con.execute("COMMIT")
                    return None
                con.execute("COMMIT")
                return Seen(same=found[0] == tool and found[1] == args_hash, result=found[2])
            except BaseException:
                con.execute("ROLLBACK")
                raise

    def finish(self, principal: str, key: str, result: str) -> None:
        self._write(_FINISH, (result, self.row_key(principal, key)))

    def release(self, principal: str, key: str) -> None:
        self._write(_RELEASE, (self.row_key(principal, key),))

    def _write(self, statement: str, params: tuple[str, ...]) -> None:
        with closing(self._connect()) as con:
            try:
                con.execute(statement, params)
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
