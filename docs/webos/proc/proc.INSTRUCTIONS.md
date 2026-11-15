# `proc.s3db` — Operating Instructions

Step-by-step procedures for writing to `proc.s3db`. Written for a Claude agent working over
MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`proc.md`](proc.md) is the schema specification — column meanings,
code values, general write rules. This file is the *procedure*. When the two disagree,
`proc.md` is authoritative on **what the data means**; this file is authoritative on **how to
perform the operation**.

> ### ⚠ Before anything else: check you are in the right place
>
> Three different things in this repository answer to "scheduled tasks", and **this file is
> the only one nothing reads** (`proc.md` banners). Work through this before you write:
>
> | If the user wants… | Go to |
> |---|---|
> | to know what the `proc` **daemon** stores | [`../wflo/wflo.md`](../wflo/wflo.md) — `config/proc.ini` hosts only `Cortex.XWorkflow`, whose store is `wflo.s3db` |
> | a task that **actually runs on a schedule** | `pending_tasks` in `web/domains/taskdb.s3db`, driven by `CTaskManager` (§13) |
> | to define a **business process** with steps and transitions | [`../wflo/wflo.INSTRUCTIONS.md`](../wflo/wflo.INSTRUCTIONS.md) |
> | to record a task definition in **this** file, knowing nothing will run it | continue here |
>
> **The string `scheduled_tasks` appears in no source file in `$CORTEX_DIR`, `$EMPACT_DIR` or
> `$CERES_DIR`**, and there is no `proc` datasource. A row written here is documentation of
> intent. Say so to the user, in those words, before the first insert.
>
> **This schema cannot express a schedule** (`proc.md` §9.1). There is no `start_time`, no
> `recurrence` and no `last_run`. If the request is "run X at 09:00 daily", the honest answer
> is that this table has nowhere to put that — see §13.
>
> **Every procedure here is unexercised**: verified against a *copy*, never against real use,
> with no application behaviour to check against.

---

## 1. Environment

`sqlite3` CLI 3.45.1 is on `PATH`. Use it for reads and simple literal writes:

```bash
sqlite3 -readonly proc.s3db "SELECT id, guid, name, status FROM scheduled_tasks ORDER BY id;"
```

For anything inserting **user- or file-supplied text** — a `description`, a `settings`
blob, and above all a `script` — use Python's bundled driver with **bound parameters**:

```python
sqlite3.connect('file:proc.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('proc.s3db')                          # writes only
```

**Never build SQL by string concatenation.** `script` is an unbounded TEXT column holding
program source (`proc.md` §6): it will contain quotes, newlines and semicolons as a matter
of course. Concatenating it into SQL is not a style question here.

One convention that is not optional:

```sql
-- UTC, no 'localtime' (proc.md section 4). This table's subject is scheduling;
-- a stored local time shifts twice a year.
SELECT strftime('%Y-%m-%d %H:%M:%S','now') AS utc_now;
```

---

## 2. The id rule

| Table | `id` handling | First id |
|---|---|---|
| `scheduled_tasks` | **Omit `id`** — AUTOINCREMENT | **1** |

*Verified:* a first insert into a copy returns `1` from `last_insert_rowid()`.

`sqlite_sequence` is **completely empty** — not a row with a NULL `seq` as in `mq.s3db`, but
no row at all. That is positive evidence **nothing has ever been inserted**, and it is worth
re-checking before you write, because it is the one fact that will change the moment you do:

```sql
SELECT COUNT(*) AS seq_rows FROM sqlite_sequence;   -- 0 today; 1 after your first insert
```

Read the id back with `last_insert_rowid()` (Python: `cur.lastrowid`).

**The id is not the intended lookup key.** `guid` is: it is the leading column of the only
composite index (`proc.md` §2.1). Report the guid alongside the id.

The id origin differs in every database in this directory — `im`/`scm` from 1001, `crm`
mostly explicit, `cfm`/`dms` from 1 with resumption, `am` from 10001, `wflo` resuming from a
deleted high-water mark, `mq`/`proc` from 1. **Always check `sqlite_sequence` first.**

---

## 3. Five decisions that must be made before the first write

None of these can be settled from the file or the source tree, and each is expensive or
impossible to reverse once rows exist. **Ask, then record the answer in `proc.md` in the same
change.** Do not pick a default silently.

| # | Decision | Why it cannot wait | Record in |
|---|---|---|---|
| 1 | **`status` vocabulary** | The one column with its own index, and three *mutually incompatible* candidate ladders exist in the repository — the odesk `1000…5000`, `CWorkflowInstance::STATUS` `10000…90000`, and `CPoolTask::STATUS` `0x01…0x0A`. Rows written under one cannot be re-read under another. | `proc.md` §3.1 |
| 2 | **`action_type` vocabulary** | Probably a script language, by analogy with `GetScriptForAction`; nothing confirms it. Three tables in the repo share this column and all three are undefined. | `proc.md` §3.2 |
| 3 | **`time_to_live` units *and* meaning** | Seconds is the family precedent (`mq_messages`), but "delete the row after", "time out the run after" and "stop recurring after" are three different behaviours. Note that in `mq`, **`0` means already-expired, not never-expires**. | `proc.md` §3.3 |
| 4 | **What `script` holds** — source text or a path | A path and a program are not interchangeable, and 4 KB of the wrong one is unrecoverable. The sibling column in `workflow_actions` is executed as **source** (`SobjParse`, entry point `Main`). | `proc.md` §6 |
| 5 | **`settings` format** | 8192 characters of undocumented format is the hardest content to migrate. `name=value,name=value` (`CNVList`) is the recommendation — it is the one format with an observed example in the family. | `proc.md` §6 |

Two smaller ones, where a recommendation is safe enough to apply and note: the **timestamp
zone** (use **UTC** — §1) and the **unset-reference sentinel** (use **`0`** for `owner_id`,
matching `im.s3db`).

---

## 4. Collect the inputs

### Required — ask if not supplied

| Input | Notes |
|---|---|
| `name` | ≤ 128 chars. Not unique and not seekable on its own (`proc.md` §9.3) — check for collisions yourself. |
| `guid` | The lookup key. Generate it if the user has no scheme, but **fix the format first** (§5 check 1). |
| `script` | The payload. If absent, the task has nothing to run — §5 check 6. |
| `status` | **No default exists.** §3 decision 1 applies: ask which integer. |
| `owner_id` **and** `owner` | Both, together, or neither (`proc.md` §4). Take the exact display-name spelling from the user; no directory in this repository can validate it. |

### Optional — with defaults

| Input | Default |
|---|---|
| `description` | NULL |
| `action_type` | NULL — **do not default it to 0**; 0 is a value in an undefined domain (§3 decision 2) |
| `time_to_live` | NULL, meaning "no lifetime recorded". **Not `0`** — in the only comparable column in the family `0` means *already expired* (§3 decision 3) |
| `settings` | NULL |
| `trace_log` | NULL — it is a run log, and the task has not run |

### Always fixed at insert — never take these from the user

| Column | Value |
|---|---|
| `id` | **omitted** (§2) |
| `creation_time` | now, via `strftime('%Y-%m-%d %H:%M:%S','now')` — **UTC, no `'localtime'`** |

**Stop-and-ask rule.** If a value is needed for any code column whose domain is not listed in
`proc.md` §3 — which today means `status`, `action_type` and the units of `time_to_live`,
i.e. **all of them** — stop, ask which integer, and record the answer in `proc.md` §3 in the
same change. Never invent a code and never repurpose one from another module because the name
matches.

---

## 5. Pre-flight checks

Run all of these before opening the write transaction. **Nothing in the database enforces any
of them** — there is one table, no foreign keys, and no unique constraint.

1. **`guid` present, unique, and in the agreed format.** It is the intended lookup key and it
   has no uniqueness constraint (`proc.md` §9.2):
   ```sql
   SELECT id, name FROM scheduled_tasks WHERE guid = :guid;   -- must return nothing
   ```
2. **Name-collision scan — warn, do not block.** Names are not unique. For **prefix**
   matching use `substr(col,1,n) = :prefix`, **never** `LIKE :prefix || '%'` — in SQLite
   `LIKE`, `_` matches any single character, which has already caused silently skipped
   records during a real import in this repo. Task names conventionally contain `_`, `.` and
   `-`, so this matters here:
   ```sql
   SELECT id, guid, name FROM scheduled_tasks WHERE substr(name,1,:n) = :prefix;
   ```
   Note this query **scans** — `name` is not seekable (`proc.md` §9.3). That is fine on an
   empty or small table and worth knowing if it ever grows.
3. **`owner_id` and `owner` are both set or both unset**, and the pairing is consistent with
   any existing row for that id:
   ```sql
   SELECT DISTINCT owner_id, owner FROM scheduled_tasks WHERE owner_id = :owner_id;
   ```
   More than one spelling for one id is a data defect — reconcile it with the user before
   adding a third.
4. **STOP if an unknown code value is needed** — §4's stop-and-ask rule. This fires on
   essentially every insert, because `status` is required and undefined.
5. **`time_to_live` is not `0` unless the user means "already expired"** (§3 decision 3).
   Confirm explicitly; prefer NULL.
6. **`script` is non-empty, or the user has confirmed a task with no payload.** In the
   sibling table that *is* executed, an empty script is a hard stop: the workflow engine
   suspends the instance with `STATUS_SUSPENDED_ERROR_NO_SCRIPT` (`../wflo/wflo.md` §3.1).
   Nothing here will complain, which is why you must:
   ```sql
   SELECT id, guid, name FROM scheduled_tasks WHERE IFNULL(script,'') = '';
   ```
7. **`settings` parses as the agreed format** (§3 decision 5). If it is `CNVList`, reject any
   value containing `,` or `=` inside a value — **nothing escapes them** and the corruption
   is silent (`proc.md` §6).
8. **Length limits.** `VARCHAR(n)` is not enforced by SQLite, so check in code:
   `guid` 128 · `name` 128 · **`owner` 80** · `description` 1024 · `settings` 8192 ·
   `trace_log` 4096 · `script` unbounded.
   **`owner` at 80 is the trap** — it is 128 everywhere else in the family
   (`proc.md` §9.4), so a display name copied from `im.s3db` may not fit here.

---

## 6. Procedure — create a task

```sql
BEGIN IMMEDIATE;

INSERT INTO scheduled_tasks (
  guid, name, creation_time,
  owner_id, owner,
  time_to_live, action_type, description, script,
  status, settings, trace_log
) VALUES (
  :guid,                                   -- unique, agreed format (section 5 check 1)
  :name,                                   -- <= 128 chars
  strftime('%Y-%m-%d %H:%M:%S','now'),     -- UTC, no 'localtime' (proc.md section 4)
  :owner_id, :owner,                       -- both together, or both unset
  :time_to_live,                           -- NULL preferred over 0 (section 3 decision 3)
  :action_type,                            -- NULL until section 3 decision 2 is settled
  :description,
  :script,                                 -- the payload (proc.md section 6)
  :status,                                 -- MUST be supplied; no domain exists yet
  :settings,
  NULL                                     -- trace_log: the task has not run
);

COMMIT;
```

Nothing in that statement can be defaulted for the user except `creation_time`. `status` in
particular has **no safe default** — do not pass `0` because it looks like a null value;
`0` is a real code in an undefined domain, and `CTaskManager` writing
`pending_tasks.status = 0` for "new" (`TaskManager.cpp:392`) is a precedent from a
*different* table, not a value to inherit.

---

## 7. Procedure — change a task's status

```sql
BEGIN IMMEDIATE;

UPDATE scheduled_tasks
SET status = :new_status                   -- only a value recorded in proc.md section 3.1
WHERE id = :id;

COMMIT;
```

**There is no `modification_time` column on this table** (`proc.md` §4), so this edit leaves
no trace whatsoever — no timestamp, no audit row, nowhere. Tell the user each time. If the
change needs to be traceable, append to `trace_log` in the same transaction (§8); that is
the only history this schema can hold.

Prefer a status change to a delete (§9), as `im.md` §8 rule 9 does for tickets — but note
that unlike `im`, **this table has no known terminal state**, because the vocabulary is
undefined. Until §3 decision 1 is made, "retire this task" has no correct representation.

---

## 8. Procedure — record a run in `trace_log`

`trace_log` is VARCHAR(4096) and **nothing appends to it automatically** (`proc.md` §6). If
you want a history, you write it. Append rather than overwrite, and cap the growth yourself —
there is no trigger and no size guard:

```sql
BEGIN IMMEDIATE;

UPDATE scheduled_tasks
SET trace_log = substr(
      IFNULL(trace_log,'')
        || strftime('%Y-%m-%d %H:%M:%S','now') || ' ' || :entry || char(10),
      -4096)                               -- keep the LAST 4096 chars; oldest lines fall off
WHERE id = :id;

COMMIT;
```

`substr(x, -4096)` takes the trailing 4096 characters, so the log is a rolling tail rather
than something that silently exceeds its declared width. *Verified on a copy: one append
gives a 32-character log; after 301 appends the length is exactly 4096, the newest line is
intact and the oldest have fallen off.*

One honest caveat: the trim is by **character, not by line**, so the first surviving line is
usually cut mid-token (*observed:* `try 242 xxx…` — the head of `entry 242` was removed).
If whole-line trimming matters, do it in the wrapper rather than in SQL.

Say to the user that this whole convention is one you are introducing, not one the schema
imposes — and record it in `proc.md` §6 if it is adopted.

---

## 9. Procedure — retire or delete a task

**Prefer a status change** (§7) once a terminal value exists. A real delete is
straightforward here in one respect: **this is the only file in the directory where deleting
a row cannot orphan anything** — one table, no children, no cascades to run
(`proc.md` §4).

```sql
BEGIN IMMEDIATE;

-- 1. read it first, and show the user what will go
SELECT id, guid, name, status, owner, length(script) AS script_bytes
FROM scheduled_tasks WHERE id = :id;

-- 2. then, only after they confirm
DELETE FROM scheduled_tasks WHERE id = :id;

COMMIT;
```

Two things to state plainly when you do it:

- **The `script` goes with it.** It is the only unbounded column and may be the only copy of
  that program in the repository — nothing else references this table
  (`proc.md` §5). Offer to save it to a file first.
- **The id is not reused** — `AUTOINCREMENT` guarantees that — so a gap in ids afterwards is
  normal and needs no repair.

---

## 10. Runnable wrapper

Verified working against a copy of `proc.s3db`. It enforces the guid rule, the UTC
convention, the owner-pair rule, the length limits, and — deliberately — **refuses to invent
a `status`**.

```python
#!/usr/bin/env python3
"""Insert helper for proc.s3db.  No top-level side effects - safe to import."""
import sqlite3, uuid

DB = 'proc.s3db'

NOW = "strftime('%Y-%m-%d %H:%M:%S','now')"      # UTC - never 'localtime' (proc.md 4)

# owner is VARCHAR(80) here and 128 everywhere else in the family (proc.md 9.4)
MAXLEN = {'guid': 128, 'name': 128, 'owner': 80,
          'description': 1024, 'settings': 8192, 'trace_log': 4096}

# proc.md section 3: no code value in this file is established. Populate this set
# only from an answer recorded in proc.md section 3.1 - never from a guess.
KNOWN_STATUS: set[int] = set()


def new_guid():
    """Braced upper-case UUID, 38 chars.  Confirm the format before adopting it."""
    return '{%s}' % str(uuid.uuid4()).upper()


def _rollback(con):
    """ROLLBACK only if a transaction is open.

    Pre-flight checks raise BEFORE 'BEGIN IMMEDIATE', so an unconditional ROLLBACK in the
    handler raises OperationalError('cannot rollback - no transaction is active') and masks
    the real error.  Caught while verifying this script.
    """
    if con.in_transaction:
        con.execute('ROLLBACK')


def _check(con, guid, name, status, owner_id, owner, settings, script, time_to_live):
    for col, val in (('guid', guid), ('name', name), ('owner', owner),
                     ('settings', settings)):
        if val is not None and len(str(val)) > MAXLEN[col]:
            raise ValueError(f'{col} is {len(str(val))} chars, limit {MAXLEN[col]}'
                             + (' (80 here, 128 elsewhere - proc.md 9.4)'
                                if col == 'owner' else ''))
    if not guid:
        raise ValueError('guid is required - it is the intended lookup key (proc.md 2.1)')
    if con.execute('SELECT 1 FROM scheduled_tasks WHERE guid = ?', (guid,)).fetchone():
        raise ValueError(f'guid {guid} already present; it must be unique (proc.md 9.2)')
    if status is None:
        raise ValueError('status is required and has NO established domain. Ask which '
                         'integer, then record it in proc.md section 3.1 and add it to '
                         'KNOWN_STATUS. Three incompatible candidate ladders exist.')
    if KNOWN_STATUS and status not in KNOWN_STATUS:
        raise ValueError(f'status {status} is not in {sorted(KNOWN_STATUS)}; ask, then '
                         'record it in proc.md section 3.1')
    if not KNOWN_STATUS:
        print('WARNING: no status vocabulary is recorded yet (proc.md 3.1). '
              f'Writing {status} establishes a convention - make sure it is the intended one.')
    if (owner_id in (None, 0)) != (not owner):
        raise ValueError('owner_id and owner must be set together or not at all '
                         '(proc.md section 4)')
    if not script:
        print('WARNING: script is empty - the task has no payload (proc.md 6)')
    if time_to_live == 0:
        print('WARNING: time_to_live=0 means "already expired" in the only comparable '
              'column in the family (proc.md 3.3). Prefer NULL.')
    if settings and any(c in str(settings) for c in ',='):
        print('NOTE: settings contains , or = - if the format is CNVList, nothing escapes '
              'them (proc.md 6)')


def create_task(name, *, status, guid=None, script=None, owner_id=0, owner=None,
                action_type=None, description=None, settings=None, time_to_live=None,
                db=None):
    """Insert one task.  Returns (rowid, guid).  Rolls back on any failure."""
    db = db or DB               # resolve HERE, not in a default argument - see the note below
    # None/omitted means 'generate one'; an explicit '' means 'no guid' and must be refused,
    # so do not collapse the two with `guid or new_guid()` - that made the check below dead.
    guid = new_guid() if guid is None else guid
    con = sqlite3.connect(db)
    con.isolation_level = None
    try:
        _check(con, guid, name, status, owner_id, owner, settings, script, time_to_live)
        cur = con.cursor()
        cur.execute('BEGIN IMMEDIATE')
        cur.execute(f"""
            INSERT INTO scheduled_tasks (
              guid, name, creation_time, owner_id, owner,
              time_to_live, action_type, description, script,
              status, settings, trace_log
            ) VALUES (?,?,{NOW},?,?, ?,?,?,?, ?,?,NULL)""",
            (guid, name, owner_id, owner,
             time_to_live, action_type, description, script, status, settings))
        rowid = cur.lastrowid
        cur.execute('COMMIT')
        return rowid, guid
    except Exception:
        _rollback(con)
        raise
    finally:
        con.close()


def trace(task_id, entry, db=None):
    """Append one timestamped line to trace_log, keeping the trailing 4096 chars (section 8)."""
    db = db or DB
    con = sqlite3.connect(db)
    con.isolation_level = None
    try:
        cur = con.cursor()
        cur.execute('BEGIN IMMEDIATE')
        cur.execute(f"""
            UPDATE scheduled_tasks
            SET trace_log = substr(IFNULL(trace_log,'') || {NOW} || ' ' || ? || char(10),
                                   -{MAXLEN['trace_log']})
            WHERE id = ?""", (entry, task_id))
        n = cur.rowcount
        cur.execute('COMMIT')
        return n
    except Exception:
        _rollback(con)
        raise
    finally:
        con.close()


if __name__ == '__main__':
    import sys
    print('This module is a library. Import it, or edit the calls below.', file=sys.stderr)
```

`KNOWN_STATUS` is **deliberately empty**. It is the mechanism by which `proc.md` §3.1 and
this script stay in step: when a vocabulary is agreed, it goes in both, in the same change.
Until then the wrapper warns on every insert that it is establishing a convention.

The `if __name__ == "__main__":` guard is mandatory, not stylistic. An unguarded import
script in this repo was once `import`ed to "dry run" it and re-executed its writes and its
backup copy for real, destroying the only pre-change snapshot.

**And `db=None`, not `db=DB`, is equally deliberate.** A Python default argument is bound
**once, when the function is defined**, so a module-level `DB` reassigned by the caller —

```python
import proc_helper as h
h.DB = '/tmp/test.s3db'      # has NO effect on a parameter declared db=DB
```

— is silently ignored and every write lands on the **original** path. *This is not
hypothetical: it happened while verifying this document.* Eleven rows were written into the
live `wflo.s3db` before the mistake was caught; the file was restored from its recorded row
counts and `sqlite_sequence` values and `VACUUM`ed back to its original 12,288 bytes, and the
schema was diffed against a pre-test capture to confirm nothing else had changed. Resolve the
path **inside** the function, and when you test, **pass `db=` explicitly** rather than
reassigning the module global.

---

## 11. Verify and report

Read back on a **fresh** connection. There is no parent to join, so verification is entirely
about the row's internal consistency:

```sql
SELECT id, guid, name, status, action_type,
       owner_id, owner, creation_time, time_to_live,
       datetime(CAST(strftime('%s',creation_time) AS INTEGER) + IFNULL(time_to_live,0),
                'unixepoch') AS expires_at_if_seconds,
       length(script)    AS script_bytes,
       length(settings)  AS settings_bytes,
       length(trace_log) AS trace_bytes,
       description
FROM scheduled_tasks
WHERE id = :new_id;
```

Confirm, every time:

- the id is **≥ 1** and `sqlite_sequence` now has exactly one row (§2);
- `guid` is set, unique and in the agreed format;
- `status` is a value recorded in `proc.md` §3.1 — and if §3.1 is still empty, say so
  explicitly to the user rather than reporting success;
- `creation_time` is **UTC** — compare it against
  `strftime('%Y-%m-%d %H:%M:%S','now')` and expect a match to the second, not against the
  wall clock;
- `owner_id` and `owner` are both set or both unset, and agree with every other row carrying
  that id;
- `script_bytes` is what you meant to store — non-zero unless a payload-free task was
  confirmed;
- the integrity sweep in `proc.md` §7 returns all zeros, and the duplicate-guid/name query
  returns nothing you did not expect.

Then report the **guid** and the **id**, the name, the status *as a bare integer with a note
that it is undocumented* (do not label it), and — plainly — **that nothing will execute this
row**.

---

## 12. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the valid options are. |
| A code value is needed and §3 is unsettled | **Stop.** This is the normal outcome for a first insert, not an exception. Ask, record in `proc.md` §3, then proceed. |
| `guid` missing or duplicate | Reject before writing. Nothing enforces uniqueness and every guid-keyed read would then return only the first row (`proc.md` §9.2). |
| `owner` does not fit | The limit here is **80**, not 128 (`proc.md` §9.4). Do not truncate a person's name silently — ask. |
| A name lookup is slow, or a query plan shows a scan | Expected: the index leads on `guid`, so `name` can never seek (`proc.md` §9.3). Not a fault to fix in data. |
| The user asks for `start_time` / `recurrence` / `last_run` | The schema has none of them (`proc.md` §9.1). **Do not add columns.** Go to §13. |
| Timestamps look hours out | You used `'localtime'`. Use UTC (§1). Fix the rows, and note that any TTL arithmetic done against them meanwhile was wrong. |
| A TTL query returns every row | `strftime` returns TEXT and a bare numeric compares less than any TEXT (`../mq/mq.md` §9.9). `CAST(... AS INTEGER)` both sides. |
| `database is locked` | Another writer holds it. Wait and retry once; do not delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. A gap in autoincrement ids afterwards is normal and needs no repair. |
| Inserted the wrong values | **`UPDATE`, never delete-and-reinsert.** There is no `modification_time`, so the edit leaves no trace at all (`proc.md` §4) — say so, and consider a `trace_log` line (§8). |
| A task must be removed | §9. Nothing is orphaned — this is the only file here with no children — but the `script` may be its only copy: offer to save it first. |
| Row created in error | Delete it (§9) rather than leaving a task with a meaningless status. The autoincrement gap is normal. |

**Back up before any bulk or unusual write:**
`cp proc.s3db proc.s3db.$(date +%Y%m%d%H%M%S).bak` — timestamped, so a second run cannot
overwrite the only good snapshot.

---

## 13. When the user actually wants scheduling

This is the most likely real request, and this file cannot serve it (`proc.md` §9.1). Do not
work around the gap by adding columns — say what the situation is and offer the two honest
options.

**The implemented path** is `pending_tasks`, in
[`web/domains/taskdb.s3db`](../../../web/domains/taskdb.s3db) (and a second copy in
`nodedb.s3db`), driven by `CTaskManager`:

```bash
sqlite3 -readonly ../../../web/domains/taskdb.s3db \
  "SELECT name FROM pragma_table_info('pending_tasks');"
```

It has `start_time`, `recurrence`, `last_run` and `notify_url`, plus a `method`/`arguments`
split — everything this table lacks (`proc.md` §5 has the full comparison). Three caveats to
pass on with the recommendation:

- **Both copies are empty**, so its conventions are as unestablished as this file's.
- **`id` is a plain `INTEGER PRIMARY KEY`, not `AUTOINCREMENT`** — ids are reused after a
  delete. Assign explicitly with `ifnull((SELECT MAX(id) FROM pending_tasks),0)+1`.
- **It has two live defects.** `CTaskManager::AddTask` writes `Fields["notify"]` while the
  column is `notify_url` (*verified: "no such column: notify"*), so the notification endpoint
  is never stored; and `LoadPendingTasks` iterates `while(!IsEOF())` without calling
  `Open()` first (`TaskManager.cpp:466`). Writing rows there is not sufficient to get them
  run.

**There is no `pending_tasks` document in this directory.** If the user chooses that path,
the right next step is to generate `taskdb.md` / `taskdb.INSTRUCTIONS.md` by following
[`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against that file — it has a real
consumer in `CTaskManager`, so §5 of the generic procedure will yield authoritative code
values that this file could never provide.

The alternative, if the work is a **multi-step business process** rather than a timed job, is
`wflo.s3db` — which has an engine, a step graph and two authoritative code ladders. Read the
banners in [`../wflo/wflo.md`](../wflo/wflo.md) first: it is wired up, but it does not
currently run either, for different and well-documented reasons.

---

## 14. Maintaining this file

- **Five decisions block normal use** (§3). Record each in `proc.md` as it is settled: the
  `status` vocabulary (§3.1 there), `action_type` (§3.2), the `time_to_live` units and
  meaning (§3.3), what `script` holds (§6) and the `settings` format (§6). Add each agreed
  `status` value to `KNOWN_STATUS` in the §10 wrapper **in the same change** — that is what
  keeps the script and the schema document from drifting.
- **`action_type` is shared by three tables.** `scheduled_tasks`, `wflo.workflow_actions` and
  `mq.mq_actions` carry the same column, undefined in all three (`proc.md` §2.2). If a
  vocabulary is chosen, record it in all three files, not just this one.
- **If anything ever reads this table**, the whole of `proc.md` changes tier: every claim in
  §2 and §4 is currently a reading of the DDL plus a comparison to siblings. Re-run the
  `DOCGEN` §5 source-corroboration pass at that point and replace every "unknown" the code
  settles.
- **If the schema is extended** to make scheduling possible (§13, `proc.md` §9.1), that is a
  product decision and it must be recorded as one: note who approved it, what the new columns
  mean, and why `pending_tasks` was not used instead.
- **Re-check `sqlite_sequence` and the row count** before quoting them — `proc.md` opens by
  stating that nothing has ever been inserted, and the first insert makes that sentence
  false. Counts are the first thing to rot.
- When a **new procedure** is worked out (bulk import of task definitions, migrating rows to
  `pending_tasks`), add it as a numbered section in the same shape: inputs → pre-flight →
  transaction → verification.
- When a **step turns out to be wrong**, correct it in place rather than appending a caveat —
  this file is meant to be followed literally.
- **Verify before documenting.** Test on a copy (`cp proc.s3db /tmp/test.s3db`), never on the
  live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-08-17 | Created from [`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against a schema-only `proc.s3db` (1 table, 0 rows, **empty `sqlite_sequence`** — nothing has ever been inserted). Established by execution that ids start at **1** (§2) and that the `(guid, name)` index cannot seek on `name` (`proc.md` §9.3, five `EXPLAIN QUERY PLAN` results). Procedures §6–§9 and the §10 wrapper verified on a copy. Recorded the three-way name collision between this file, the `proc` daemon's actual store (`wflo.s3db`) and the implemented scheduler's store (`pending_tasks`), each verified from config and source. **No code value established, and none can be** — verified that `scheduled_tasks` appears in no source file in any of the three trees and that no `proc` datasource or task object type exists (`proc.md` §9.5). Five decisions left open and blocking (§3, §14), and the central structural finding recorded: this schema cannot express a schedule (`proc.md` §9.1). |
<footer class="copyright" />
