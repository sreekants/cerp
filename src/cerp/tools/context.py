"""Shared runtime for the curated read-only tools (MPC001-088).

A :class:`ToolContext` gives a tool everything it may use, and nothing else:

* :meth:`caller` maps the request's principal to an enabled webos user (MPC001-060);
* :meth:`allowed` / :meth:`require` check a :class:`Guard` through the one authorization function
  (MPC001-061); a guard names a registry model, whose privilege comes from the registry, or (for tables
  with no model of their own) an explicit privilege name;
* :meth:`rows` runs a **constant** SQL statement with bound values on a read-only connection
  (MPC001-162, MPC001-065) and cleans webos's literal ``'NULL'`` strings (MPC001-163);
* :meth:`offset` / :meth:`next_cursor` implement signed cursor paging (MPC001-023);
* :meth:`writer` opens a short write transaction (MPC001-162) for the curated write tools (decision 0003);
* :meth:`active_databases` / :meth:`users` are the caller's domain's databases and security directory when the
  caller authenticated with an OSESSION (MPC001-286), otherwise the configured default ones;
* :attr:`confirms` signs the confirmation tokens of destructive tools (MPC001-064);
* :meth:`ring_plates` rings the Portal planners of the users a committed write concerns (Portal PTL001-311).

Each tool pack declares the tables and columns it reads (:data:`Reads`); :func:`check_reads` verifies them
against the live databases at startup, so a renamed column stops the server instead of failing a call.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any, Final

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import StringConstraints

from cerp.auth.authorize import AccessDenied, Caller, authorize, privilege_model
from cerp.auth.osession import token_domain
from cerp.auth.principals import PrincipalMapper
from cerp.data.domains import DomainUnavailable
from cerp.data.doorbell import Doorbell
from cerp.data.handles import Handle, HandleError
from cerp.data.idempotency import IdempotencyStore
from cerp.data.records import clean_row, version_of
from cerp.data.registry import Registry
from cerp.data.security import SecurityDirectory, SecurityUnavailable
from cerp.data.sqlite import Databases
from cerp.data.tenants import TenantDatabases
from cerp.protocol.audit import note_webos_user
from cerp.protocol.confirm import ConfirmSigner
from cerp.protocol.cursors import CursorSigner, query_digest
from cerp.protocol.errors import NotFound, NotPermitted, StaleError, Unavailable, ValidationError
from cerp.protocol.killswitch import KillSwitch
from cerp.protocol.scopes import ScopePolicy
from cerp.protocol.tooling import register_tool
from cerp.tools.untrusted import marked

log = logging.getLogger("cerp.tools")

DEFAULT_PAGE: Final = 25
MAX_PAGE: Final = 100
READ_ONLY: Final = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

WRITE: Final = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)
"""A curated write that adds or changes records; deletes are soft (status -1) and reversible."""
IDEMPOTENT_WRITE: Final = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)
"""A curated write that sets a value: calling it twice leaves the same result."""
DESTRUCTIVE: Final = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
)
"""A write that cannot be undone; it acts only with a confirmation token (MPC001-064)."""

DateText = Annotated[str, StringConstraints(max_length=10, pattern=r"^\d{4}-\d{2}-\d{2}$")]
"""A calendar date, ``YYYY-MM-DD``."""
CursorText = Annotated[str, StringConstraints(max_length=512)]
"""An opaque cursor returned by a previous call (MPC001-023)."""

Reads = Mapping[tuple[str, str], tuple[str, ...]]
"""(datasource, table) → columns a tool pack reads."""


@dataclass(frozen=True)
class Guard:
    """What protects a set of records: a registry model, or a privilege name for unmodelled tables."""

    label: str
    model_key: str | None = None
    privilege: str | None = None


def stamp(value: dt.datetime) -> str:
    """webos timestamp text: ``YYYY-MM-DD HH:MM:SS``, local time (pm.md §4, crm.md §4)."""
    return value.strftime("%Y-%m-%d %H:%M:%S")


def like(text: str) -> str:
    """A LIKE pattern matching ``text`` literally as a substring (use with ``ESCAPE '\\'``)."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def handle(module: str, model: str, record_id: Any) -> str | None:
    """A record handle (MPC001-087), or None for an unset reference (webos uses 0 or NULL)."""
    try:
        n = int(record_id)
    except (TypeError, ValueError):
        return None
    return f"{module}:{model}:{n}" if n > 0 else None


def record_id(text: str, module: str, model: str, field: str) -> int:
    """The id in a handle argument, which must name a ``module:model`` record."""
    try:
        return Handle.parse(text).expect(module, model).id
    except HandleError as exc:
        raise ValidationError(str(exc), field=field) from None


@dataclass(frozen=True)
class Registrar:
    """Registers tools with the kill switch and scope policy in force (MPC001-116, -077)."""

    mcp: MCPServer
    killswitch: KillSwitch
    scopes: ScopePolicy
    names: list[str] = field(default_factory=list)
    writes: Callable[[Callable[..., Any], str], Callable[..., Any]] | None = None  # e.g. idempotency (G9)

    def __call__(
        self, fn: Callable[..., Any], name: str, title: str, annotations: ToolAnnotations = READ_ONLY
    ) -> None:
        if self.writes is not None and not annotations.read_only_hint:
            fn = self.writes(fn, name)
        fn = marked(fn)  # outermost: a replayed idempotent result is marked too (G12)
        register_tool(
            self.mcp,
            fn,
            name=name,
            title=title,
            annotations=annotations,
            killswitch=self.killswitch,
            scopes=self.scopes,
        )
        self.names.append(name)


VersionText = Annotated[str, StringConstraints(min_length=1, max_length=64)]
"""A record's ``version`` from a read, passed back as ``expected_version`` (CERP001-003 N8)."""
VERSION_DOC: Final = (
    "Pass the `version` you read as `expected_version`: if the record changed since, nothing is written and "
    "the error `stale` returns it as it is now."
)


def require_version(
    row: Mapping[str, Any] | None, columns: tuple[str, ...], expected: str | None, what: str
) -> None:
    """Inside a write transaction: refuse with ``stale`` unless ``row`` still has the version read (G8)."""
    if expected is None:
        return
    if row is None:
        raise NotFound(f"{what} not found")
    version = version_of(row, columns)
    if version != expected:
        raise StaleError(
            f"{what} changed since you read it, so nothing was changed. Show what it holds now; ask again.",
            field="expected_version",
            current={**{c: row.get(c) for c in columns}, "version": version},
        )


_BUSY: Final = ("database is locked", "database table is locked", "busy")
_SQL_MISTAKE: Final = ("no such column", "no such table", "syntax error", "ambiguous column")


def _unavailable(exc: BaseException, datasource: str) -> BaseException:
    """A database that can't be read is ``unavailable`` and retryable (G11). Lock contention stays as it is
    (the boundary answers ``busy``) and a mistake in a statement stays an internal error: neither is the
    database's state, and the SQL is never shown to the client."""
    text = str(exc).lower()
    if any(m in text for m in _BUSY) or any(m in text for m in _SQL_MISTAKE):
        return exc
    log.warning("datasource %s unavailable: %s", datasource, type(exc).__name__)
    return Unavailable(f"the {datasource} data can't be read right now; nothing was changed")


def parse_day(text: str | None) -> dt.date | None:
    """The date part of a webos timestamp or date text, or None if absent or unreadable."""
    if not text:
        return None
    try:
        return dt.date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def check_reads(databases: Databases, reads: Reads) -> list[str]:
    """Problems with the tables and columns a pack reads, against the live databases."""
    errors: list[str] = []
    for (ds, table), columns in sorted(reads.items()):
        try:
            live = databases.table_columns(ds, table)
        except (KeyError, FileNotFoundError, sqlite3.Error) as exc:
            errors.append(f"{ds}.{table}: database unavailable ({type(exc).__name__})")
            continue
        if live is None:
            errors.append(f"{ds}.{table}: table does not exist")
            continue
        missing = [c for c in columns if c not in live]
        if missing:
            errors.append(f"{ds}.{table}: missing columns {', '.join(missing)}")
    return errors


@dataclass
class ToolContext:
    databases: Databases
    registry: Registry
    mapper: PrincipalMapper
    directory: SecurityDirectory
    cursors: CursorSigner
    clock: Callable[[], dt.datetime] = dt.datetime.now
    tenants: TenantDatabases | None = None  # OSESSION callers' per-domain databases (MPC001-286)
    doorbell: Doorbell | None = None  # the Portal planners' doorbells (config ``notify``, PTL001-311)
    notify_domain: tuple[str, str] | None = None  # the default databases' webos domain: (name, GUID)
    confirms: ConfirmSigner = field(default_factory=ConfirmSigner)  # destructive tools (MPC001-064)
    active_projects_only: bool = False  # the default of pm's active_only (config tools, CERP001-003 N5)
    idempotency: IdempotencyStore | None = None  # cerp's own store; None without data.state_dir (G9)
    _privileges: dict[str, str] = field(default_factory=dict)
    _directories: dict[int, SecurityDirectory] = field(default_factory=dict)

    # ------------------------------------------------------------ the caller's databases

    def active_databases(self) -> Databases:
        """The databases of this request: the OSESSION domain's, or the configured default."""
        domain = token_domain(get_access_token())
        if domain is None:
            return self.databases
        if self.tenants is None:
            raise NotPermitted("webos sessions are not accepted by this server")
        try:
            return self.tenants.for_domain(domain)
        except DomainUnavailable:
            raise NotPermitted("your domain's data is not available") from None

    def users(self) -> SecurityDirectory:
        """The security directory of this request's databases."""
        dbs = self.active_databases()
        if dbs is self.databases:
            return self.directory
        key = id(dbs)
        found = self._directories.get(key)
        if found is None:
            found = self._directories.setdefault(key, SecurityDirectory(dbs))
        return found

    # ------------------------------------------------------------ Portal planners (PTL001-310/311)

    def _bell_target(self) -> tuple[str, str] | None:
        """(domain name, GUID) of this request's databases: the OSESSION domain's, or the default."""
        domain = token_domain(get_access_token())
        if domain is None:
            return self.notify_domain
        if self.tenants is None:
            return None
        guid = self.tenants.domains.guid(domain)
        return (domain, guid) if guid else None

    def ring_plates(self, users: Iterable[Any], caller: Caller | None = None) -> None:
        """After a committed write, ring ``m=WORK`` for the users whose Portal plate it changed, and for the
        caller (their other open planners). Never raises: a lost bell only delays a planner until its next
        load, because the planner always reads the database (PTL001-310 item 7)."""
        if self.doorbell is None:
            return
        try:
            target = self._bell_target()
            if target is None:
                return
            ids: set[int] = set()
            for u in users:
                try:
                    ids.add(int(u))
                except (TypeError, ValueError):
                    continue
            if caller is not None:
                ids.add(caller.user_id)
            self.doorbell.ring(target[0], target[1], [i for i in ids if i > 0])
        except Exception:  # a doorbell must never fail the write it follows
            log.warning("planner doorbell not rung", exc_info=True)

    # ------------------------------------------------------------ callers and rights

    def caller(self) -> Caller:
        try:
            caller = self.mapper.resolve(get_access_token())
        except AccessDenied as exc:
            raise NotPermitted(str(exc)) from None
        note_webos_user(caller.user_name)  # the audit record names the mapped user (MPC001-110)
        return caller

    def privilege(self, guard: Guard) -> str:
        if guard.privilege is not None:
            return guard.privilege
        assert guard.model_key is not None  # noqa: S101 - a guard names one or the other
        name = self._privileges.get(guard.model_key)
        if name is None:
            name = self._privileges[guard.model_key] = privilege_model(self.registry, guard.model_key)
        return name

    def guard_errors(self, guards: Iterable[Guard]) -> list[str]:
        """Guards that cannot be resolved against the registry (reported at startup)."""
        errors = []
        for g in guards:
            try:
                self.privilege(g)
            except AccessDenied as exc:
                errors.append(f"guard {g.label}: {exc}")
        return errors

    def allowed(self, caller: Caller, guard: Guard, verb: str = "View") -> bool:
        try:
            return authorize(caller, self.privilege(guard), verb).allowed
        except AccessDenied:
            return False

    def require(self, caller: Caller, guard: Guard, verb: str = "View") -> None:
        if not self.allowed(caller, guard, verb):
            raise NotPermitted(f"you do not have the right to read {guard.label}")

    def require_to(self, caller: Caller, guard: Guard, verb: str, action: str) -> None:
        """For a write: raise :class:`NotPermitted` unless ``verb`` is allowed (``action`` names it)."""
        if not self.allowed(caller, guard, verb):
            raise NotPermitted(f"you do not have the right to {action}")

    def require_record(self, caller: Caller, guard: Guard, what: str) -> None:
        """For a single record, a missing right looks exactly like a missing record (MPC001-087)."""
        if not self.allowed(caller, guard):
            raise NotFound(f"{what} not found")

    # ------------------------------------------------------------ data

    def rows(
        self, datasource: str, statement: str, params: Mapping[str, Any] | tuple[Any, ...] = ()
    ) -> list[dict[str, Any]]:
        try:
            with self.active_databases().reader(datasource) as con:
                return [clean_row(dict(r)) for r in con.execute(statement, params).fetchall()]
        except (sqlite3.OperationalError, sqlite3.DatabaseError, OSError) as exc:
            mapped = _unavailable(exc, datasource)
            if mapped is exc:
                raise
            raise mapped from exc

    @contextmanager
    def writer(self, datasource: str) -> Iterator[sqlite3.Connection]:
        """A short write transaction (``BEGIN IMMEDIATE`` … ``COMMIT``); never ``await`` inside it."""
        with self.active_databases().writer(datasource) as con:
            yield con

    def one(
        self, datasource: str, statement: str, params: Mapping[str, Any] | tuple[Any, ...] = ()
    ) -> dict[str, Any] | None:
        found = self.rows(datasource, statement, params)
        return found[0] if found else None

    def user_names(self, ids: Iterable[Any]) -> dict[int, str]:
        """webos user id → display name, for ids that exist; unknown ids are left out."""
        out: dict[int, str] = {}
        for raw in set(ids):
            try:
                uid = int(raw)
            except (TypeError, ValueError):
                continue
            if uid <= 0:
                continue
            try:
                user = self.users().user_by_id(uid)
            except SecurityUnavailable:
                return out
            if user is not None:
                out[uid] = user.display_name
        return out

    # ------------------------------------------------------------ paging and time

    def now(self) -> dt.datetime:
        return self.clock()

    def active(self, active_only: bool | None) -> bool:
        """Whether a pm read leaves out projects that are not active: the call's choice, else the default."""
        return self.active_projects_only if active_only is None else active_only

    @staticmethod
    def page_size(limit: int | None) -> int:
        return max(1, min(limit or DEFAULT_PAGE, MAX_PAGE))

    def offset(self, tool: str, args: Mapping[str, Any], caller: Caller, cursor: str | None) -> int:
        if not cursor:
            return 0
        return self.cursors.decode(cursor, principal=caller.principal, query=query_digest(tool, args))

    def next_cursor(
        self, tool: str, args: Mapping[str, Any], caller: Caller, *, offset: int, limit: int, fetched: int
    ) -> str | None:
        """A cursor for the next page if more rows exist (the query fetched ``limit + 1``)."""
        if fetched <= limit:
            return None
        return self.cursors.encode(
            principal=caller.principal, query=query_digest(tool, args), offset=offset + limit
        )
