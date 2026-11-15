# `mq.s3db` — Operating Instructions

Step-by-step procedures for writing to `mq.s3db`. Written for a Claude agent working over
MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`mq.md`](mq.md) is the schema specification — column meanings,
code values, general write rules. This file is the *procedure*. When the two disagree,
`mq.md` is authoritative on **what the data means**; this file is authoritative on **how to
perform the operation**.

> ### ⚠ Read this before the first insert
>
> **1. This file is a queue-schema specimen, not a queue.** A live queue is a separate
> `data.s3db` file created by copying `mq.template.s3db`
> (`mq.md` banner, `mqsvc.cpp:1777`). No such file exists anywhere in the cortex, empact or
> ceres trees, and **no `mq` datasource is registered**. A message inserted here will not
> be delivered by anything. Confirm with the user that they mean *this* file — and if what
> they actually want is a working queue, §10 is the procedure.
>
> **2. Four decisions must be made before, not after, the first write:**
> - the **`guid` format** — every operation keys on it, nothing enforces uniqueness or
>   shape (§3);
> - the **unset-reference sentinel**, `0` or `''` — this file has no rows to copy
>   (`mq.md` §4);
> - a **`time_to_live` policy** — `0` means *already expired*, and there is no
>   never-expires value (`mq.md` §3.5);
> - the **`value_type` spelling** for `mq_queue_properties` (`mq.md` §3.7).
>
> **3. Timestamps here are UTC, not local time** (`mq.md` §4). This file is the opposite of
> `im`, `cfm` and `dms`. Getting it wrong makes every TTL calculation silently wrong.
>
> **4. Every procedure here is unexercised** — verified against a *copy*, never against a
> running queue service, because none exists.

---

## 1. Environment

`sqlite3` CLI 3.45.1 is on `PATH`. Use it for reads and simple literal writes:

```bash
sqlite3 -readonly mq.s3db "SELECT id, guid, priority, status FROM mq_messages ORDER BY id;"
```

For anything inserting **user- or file-supplied text** — a message `body`, a `metadata`
property list, a route `dest` — use Python's bundled driver with **bound parameters**:

```python
sqlite3.connect('file:mq.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('mq.s3db')                          # writes only
```

**Never build SQL by string concatenation.** This matters more here than in the other
databases in this directory: the engine itself interpolates (`fsmq.cpp:415`,
`mqsvc.cpp:1622`, `mqndx.cpp:393`) and relies on an `AssertValue` guard plus a 64-character
`check_overflow` to stay safe. Do not imitate that pattern.

Two conventions that are not optional:

```sql
-- UTC, no 'localtime' (mq.md section 4)
SELECT strftime('%Y-%m-%d %H:%M:%S','now') AS utc_now;

-- mq_queues.transaction is a reserved word (mq.md section 2.2)
SELECT "transaction" FROM mq_queues;      -- or [transaction]
```

---

## 2. The id rules

One behaviour, and it is not the family's:

| Tables | `id` handling | First id |
|---|---|---|
| all seven | **Omit `id`** — AUTOINCREMENT | **1** |

*Verified:* every table returns `1` from `last_insert_rowid()` on its first insert into a
copy. Six tables carry a `sqlite_sequence` row whose `seq` is **NULL**, and `mq_actions`
has no row at all; both behave as 0.

```sql
-- confirm before assuming; a NULL seq is unusual enough to check explicitly
SELECT name, typeof(seq), quote(seq) FROM sqlite_sequence ORDER BY name;
```

Read the id back with `last_insert_rowid()` (Python: `cur.lastrowid`).

**The id is not the identity.** Every engine operation resolves a message by **`guid`**,
not by `id` (`mq.md` §9.3) — `BuildFilter` matches the caller's `msgid` to `guid`
(`fsmq.cpp:490`), and `mqndx.cpp:393`/`531` delete and update on it. Report the `guid` to
the user, not just the row id.

The id origin differs in every database in this directory — `im`/`scm` from 1001, `crm`
mostly explicit, `cfm`/`dms` from 1 with resumption, `am` from 10001, `wflo` resuming from
a deleted high-water mark (`../wflo/wflo.INSTRUCTIONS.md` §2), `mq`/`proc` from 1.
**Always check `sqlite_sequence` first.**

---

## 3. The guid rule — every operation depends on it

Messages are addressed by `guid`, and **nothing protects it**: nullable, no unique
constraint, no index, no format (`mq.md` §9.3).

1. **Set `guid` on every message.** A message with a NULL guid cannot be popped, moved,
   deleted or status-changed by any engine path.
2. **The guid must be unique.** Two messages sharing one make every guid-keyed read return
   the first and every guid-keyed `DELETE`/`UPDATE` hit both. §4 check 2 catches it.
3. **Fix the format before the first insert and record it in `mq.md` §4.** The column is
   VARCHAR(128) here and VARCHAR(64) in the canonical DDL (`mq.md` §9.1), so **keep new
   guids ≤ 64 characters** or a queue built from the canonical DDL will not round-trip
   them. `CUUID::FromString` is what parses the value back
   (`mq.cpp:923`); a braced upper-case UUID (`{A1B2C3D4-…}`, 38 characters) is the
   format used elsewhere in the family (`am.INSTRUCTIONS.md` §3) and the safe default.
4. **Matching is exact and case-sensitive** in SQLite. A guid written `{a1b2}` will not
   match `{A1B2}`.

```sql
SELECT 1 FROM mq_messages WHERE guid = :guid;   -- must return nothing before you insert
```

---

## 4. Pre-flight checks

Run all of these before opening the write transaction. Nothing in the database enforces any
of them.

1. **`guid` present, unique, ≤ 64 characters, correctly formatted** (§3). This is the check
   that matters most.
2. **Duplicate-guid sweep — block, do not merely warn.** Unlike a duplicate title, a
   duplicate guid is a correctness failure:
   ```sql
   SELECT guid, COUNT(*) FROM mq_messages
   WHERE IFNULL(guid,'') <> '' GROUP BY guid HAVING COUNT(*) > 1;
   ```
3. **Properties go in `metadata`, not `properties`.** The column named `properties` is the
   one no code reads (`mq.md` §2.1). Getting this backwards is the single easiest mistake
   against this schema, and nothing will complain.
4. **`title` is the routing header, not a subject.** `mq.x:84` marks it *"INTERNAL … Do not
   use!"* (`mq.md` §2.1). If the user wants a human-readable label, there is nowhere
   correct to put it — tell them, and consider a `metadata` pair.
5. **Timestamps are UTC** (`mq.md` §4). Generate them in SQL with
   `strftime('%Y-%m-%d %H:%M:%S','now')`, **no `'localtime'`**, so paired fields cannot
   disagree.
6. **`time_to_live` is seconds, and `0` expires immediately** (`mq.md` §3.5). Confirm the
   value with the user if it is 0 or absent; there is no never-expires sentinel.
7. **STOP if an unknown code value is needed.** Only two domains are established:
   `status` ∈ {0, 4096, 4352, 65536, 131072} (`mq.md` §3.1) and `priority` ∈ 0–16 with
   **direction unknown** (`mq.md` §3.2). `queue_type`, `class`, `body_type`, `delivery`,
   `auth_level`, `privacy_level`, `event_type`, `log_type`, `action_type`, `value_type` and
   the six `mq_queues` booleans have **no established domain**: ask which value, record the
   answer in `mq.md` §3 in the same change, never invent one.
8. **Parent exists**, for any non-zero reference:
   ```sql
   SELECT 1 FROM mq_queues    WHERE id = :mq_queue_id;    -- messages, routes, subscribers
   SELECT 1 FROM mq_messages  WHERE id = :mq_message_id;  -- mq_logs
   ```
   Note that `mq_queues` is never read by the engine (`mq.md` §9.2), so a valid
   `mq_queue_id` buys correctness in *your* queries only.
9. **Length limits.** `VARCHAR(n)` is not enforced by SQLite, so check in code:
   `mq_messages.body` **8192** · `title` 1024 · `metadata` 1024 · `guid` 128 (**use 64**,
   §3) · `dest_queue`/`resp_queue` 512 · `sender` 512 · `source` 256 · `trace_log` 4096 ·
   `signature` 1024 · `encrypt_info` 1024 · `mq_queues.create_query` 4096 · `name` 128 ·
   `alias`/`path` 512 · `mq_routes.dest` 512 · `mq_queue_properties.name` 256 /
   `value_type` 64 / `value` **1024** (the canonical DDL says 8192 — `mq.md` §9.1).
   `body` at 8192 is a hard ceiling on message size, and an attachment has nowhere to go
   at all (`mq.md` §9.5).
10. **Duplicate scan on names — warn, do not block.** For **prefix** matching use
    `substr(col,1,n) = :prefix`, **never** `LIKE :prefix || '%'` — in SQLite `LIKE`, `_`
    matches any single character, which has already caused silently skipped records during
    a real import in this repo. Queue paths and route destinations are full of `_`, `.`,
    `$` and `-`, so this matters here:
    ```sql
    SELECT id, dest FROM mq_routes WHERE substr(dest,1,:n) = :prefix;
    SELECT id, name FROM mq_queues WHERE substr(name,1,:n) = :prefix;
    ```

---

## 5. Procedure — enqueue a message

The one table the engine actually reads and writes. Set the ten mapped columns
(`mq.md` §2.1) and leave the other 27 alone unless asked.

```sql
BEGIN IMMEDIATE;

INSERT INTO mq_messages (
  guid, body, title, metadata,
  time_to_live, creation_time, send_time, arrived_time,
  max_hops, priority, status,
  mq_queue_id, dest_queue, resp_queue, sender, source
) VALUES (
  :guid,                                   -- unique, <= 64 chars (section 3)
  :body,                                   -- <= 8192 chars
  :routing_header,                         -- 'title' is the ROUTING HEADER (mq.md 2.1)
  :properties,                             -- name=value,name=value  (mq.md 6)
  :time_to_live,                           -- seconds; 0 = already expired
  strftime('%Y-%m-%d %H:%M:%S','now'),     -- UTC, no 'localtime'
  strftime('%Y-%m-%d %H:%M:%S','now'),
  strftime('%Y-%m-%d %H:%M:%S','now'),
  :max_hops, :priority,                    -- priority 0-16, direction unknown
  4352,                                    -- MSGQ_MSG_STATUS_QUEUED (mq.md 3.1)
  :mq_queue_id, :dest_queue, :resp_queue, :sender, :source
);

COMMIT;
```

`4352` (`0x00001100`, `MSGQ_MSG_STATUS_QUEUED`) is the value `CMQMessageIndex::Add`
defaults to (`mqndx.h:62`) and the right state for a newly enqueued message. The other
four are `0` UNKNOWN, `4096` ARRIVED, `65536` DISPATCHED, `131072` DELETED.

Status change:

```sql
UPDATE mq_messages
SET status = :new_status                   -- 0 | 4096 | 4352 | 65536 | 131072 only
WHERE guid = :guid;
```

**There is no `modification_time` column on any table in this file**, so an edit leaves no
trace — and `mq_logs`, which would have recorded it, is never written by anything
(`mq.md` §9.2). Tell the user when you change a row.

---

## 6. Procedure — set a queue property

`mq_queue_properties` is keyed on `name` alone and is **file-global, not per-queue**
(`mq.md` §2.3), so a name collides across every logical queue in the file. Idempotent
upsert, without relying on a unique constraint that does not exist:

```sql
BEGIN IMMEDIATE;

UPDATE mq_queue_properties
SET value = :value, value_type = :value_type
WHERE name = :name;

INSERT INTO mq_queue_properties (name, value_type, value)
SELECT :name, :value_type, :value
WHERE NOT EXISTS (SELECT 1 FROM mq_queue_properties WHERE name = :name);

COMMIT;
```

`value_type` has **no established vocabulary** (`mq.md` §3.7) — ask for the spelling once,
then use it consistently and record it in `mq.md` §3.7. `value` is 1024 characters here
against `MSGQ_MAX_PROP_VALUE_LEN` of 8192 (`mq.md` §9.1); if a caller needs more than
1024, say so rather than truncating.

---

## 7. Procedure — add a route

`AddRoute`/`DeleteRoute`/`IsRoute` filter on `dest` and **never on `mq_queue_id`**
(`mq.md` §2.4), so a route is effectively file-wide even though the column exists. Set
`mq_queue_id` anyway — your own queries will need it — and be explicit with the user that
deleting by `dest` removes it for every queue in the file.

```sql
BEGIN IMMEDIATE;

INSERT INTO mq_routes (mq_queue_id, dest)
SELECT :mq_queue_id, :dest
WHERE NOT EXISTS (
  SELECT 1 FROM mq_routes WHERE dest = :dest AND mq_queue_id = :mq_queue_id
);

COMMIT;
```

`dest` is a **queue path**, not an id — `/.$system` and `/.$deadletter` are the two the
code names explicitly (`mqsvc.cpp:1961`). This file has no `mq_routes.properties` column
even though the canonical DDL does (`mq.md` §9.1), so per-route configuration has nowhere
to go; put it in `mq_queue_properties` under a route-qualified name, or raise the schema
gap.

---

## 8. Procedure — define a queue row

Only do this if the user wants the file to *describe* its queues. **No code reads
`mq_queues`** (`mq.md` §9.2), so this is documentation of intent, not configuration.

```sql
BEGIN IMMEDIATE;

INSERT INTO mq_queues (
  guid, name, alias, path, description, creation_time, host_ip,
  queue_type, status, flags, auth_level, auth_groups, base_priority,
  max_size, max_journal, message_store, table_name, create_query,
  auto_delete, durable, logged, passive, exclusive, "transaction"
) VALUES (
  :guid, :name, :alias, :path, :description,
  strftime('%Y-%m-%d %H:%M:%S','now'),                  -- UTC
  :host_ip,
  :queue_type, :status, :flags, :auth_level, :auth_groups, :base_priority,
  :max_size, :max_journal, :message_store, :table_name, :create_query,
  :auto_delete, :durable, :logged, :passive, :exclusive, :transaction
);

COMMIT;
```

Three traps in that one statement:

- **`"transaction"` must be quoted** — reserved word (`mq.md` §2.2). Unquoted is a syntax
  error, *verified*.
- **The code calls it `transaction_id`** (`mqsql.cpp:73`), so this column is unreachable
  from the engine either way (`mq.md` §9.1).
- **`queue_type`, `status`, `flags` and all six booleans have no defined values**
  (`mq.md` §3.3, §3.6). Every one of them is a §4 check 7 stop-and-ask. In practice: unless
  the user supplies values, leave them NULL and record only `name`, `path` and
  `description`.

---

## 9. Procedure — purge expired messages

Do **not** copy the engine's query. `mqsvc.cpp:1139` is displaced by the host's UTC offset
and, on this host and under `TZ=America/New_York`, fails to purge a message with
`time_to_live = 0` (`mq.md` §9.4, verified under three time zones).

Always dry-run first:

```sql
-- 1. what WOULD be deleted. CAST both sides: strftime returns TEXT (mq.md 9.9)
SELECT id, guid, creation_time, time_to_live,
       datetime(CAST(strftime('%s',creation_time) AS INTEGER) + time_to_live,
                'unixepoch') AS expired_at
FROM mq_messages
WHERE time_to_live IS NOT NULL
  AND CAST(strftime('%s',creation_time) AS INTEGER) + time_to_live
      < CAST(strftime('%s','now') AS INTEGER)
ORDER BY creation_time;
```

Show that list to the user. Then, and only then:

```sql
BEGIN IMMEDIATE;

DELETE FROM mq_messages
WHERE time_to_live IS NOT NULL
  AND CAST(strftime('%s',creation_time) AS INTEGER) + time_to_live
      < CAST(strftime('%s','now') AS INTEGER);

COMMIT;
```

**Prefer a status change to a delete** where the caller can tolerate it — `131072`
(`MSGQ_MSG_STATUS_DELETED`) is the tombstone the enum provides, and it keeps the evidence:

```sql
UPDATE mq_messages SET status = 131072
WHERE status <> 131072
  AND time_to_live IS NOT NULL
  AND CAST(strftime('%s',creation_time) AS INTEGER) + time_to_live
      < CAST(strftime('%s','now') AS INTEGER);
```

Since `mq_logs` is never written by anything, a purge leaves **no record at all** unless
you write one yourself. If the user wants an audit trail, insert into `mq_logs` in the same
transaction and say plainly that nothing else will ever read it:

```sql
INSERT INTO mq_logs (category, creation_time, source, description, mq_message_id)
VALUES ('purge', strftime('%Y-%m-%d %H:%M:%S','now'), :source, :description, :id);
```

---

## 10. Procedure — build a real queue file from this schema

Use this when the user wants a working queue rather than an edit to the specimen. It is the
one procedure here that produces something the engine could open.

**Pre-flight:** decide which of the two shapes you need (`mq.md` §9.7) — **full** (8
tables, multiple logical queues per file) or **compact** (4 tables, one queue). Then decide
whether to reproduce this file's schema or the canonical `mqsql.cpp` one. They differ in
six places (`mq.md` §9.1); **the canonical one is what the code expects**, and only it has
`mq_msgndx`, without which `CMQMessageIndex` cannot work at all.

```bash
# 1. Build from the canonical DDL, not from this file, so the code's queries resolve.
#    The CREATE TABLE strings are C literals in mqsql.cpp - read them, do not retype them.
sed -n '49,175p' \
  "$EMPACT_DIR/code/platform/src/msgq/portable/mqsql.cpp"

# 2. Place it where the service looks. RootFolder comes from config/sysmq.ini:
#      RootFolder = $(CORTEX_DIR)/apps/central/sysmq/mq
#    A queue at /orders becomes  <RootFolder>/orders/data.s3db  (mqsvc.cpp:1762)
#    The template the service copies is <RootFolder>/mq.template.s3db (mqsvc.cpp:1767)
```

Then verify the result against what the code will ask of it:

```sql
-- all eight tables and the index present
SELECT type, name FROM sqlite_master WHERE name LIKE 'mq_%' OR name LIKE 'IDX_MQ%'
ORDER BY type, name;

-- the three statements that fail against mq.s3db must all succeed here
SELECT transaction_id FROM mq_queues;
SELECT properties FROM mq_routes;
SELECT id, guid, status, msg_type FROM mq_msgndx;
```

**Do not write this file into the tree without asking.** Creating
`apps/central/sysmq/mq/mq.template.s3db` changes the runtime behaviour of the `sysmq`
daemon from "cannot create queues" to "creates queues with whatever schema you chose" —
that is a product decision, not a documentation one.

---

## 11. Runnable wrapper

Verified working against a copy of `mq.s3db`. It enforces the guid rule, the UTC timestamp
convention, the documented status domain, and the `metadata`-not-`properties` rule.

```python
#!/usr/bin/env python3
"""Insert helper for mq.s3db.  No top-level side effects - safe to import."""
import sqlite3, uuid

DB = 'mq.s3db'

# mqndx.h:39 MESSAGE_STATUS - the only established code domain in this file (mq.md 3.1)
STATUS = {'UNKNOWN': 0, 'ARRIVED': 4096, 'QUEUED': 4352,
          'DISPATCHED': 65536, 'DELETED': 131072}

MAXLEN = {'body': 8192, 'title': 1024, 'metadata': 1024, 'guid': 64,
          'dest_queue': 512, 'resp_queue': 512, 'sender': 512, 'source': 256,
          'trace_log': 4096}

NOW = "strftime('%Y-%m-%d %H:%M:%S','now')"      # UTC - never 'localtime' (mq.md 4)


def new_guid():
    """Braced upper-case UUID, 38 chars - fits the canonical VARCHAR(64) (section 3)."""
    return '{%s}' % str(uuid.uuid4()).upper()


def _rollback(con):
    """ROLLBACK only if a transaction is open.

    Pre-flight checks raise BEFORE 'BEGIN IMMEDIATE', so an unconditional ROLLBACK in the
    handler raises OperationalError('cannot rollback - no transaction is active') and masks
    the real error.  Caught while verifying this script.
    """
    if con.in_transaction:
        con.execute('ROLLBACK')


def _check(con, fields, guid):
    for col, limit in MAXLEN.items():
        v = fields.get(col)
        if v is not None and len(str(v)) > limit:
            raise ValueError(f'{col} is {len(str(v))} chars, limit {limit}')
    if not guid:
        raise ValueError('guid is required - every engine operation keys on it')
    if len(guid) > MAXLEN['guid']:
        raise ValueError(f'guid is {len(guid)} chars; keep it <= 64 (mq.md 9.1)')
    if con.execute('SELECT 1 FROM mq_messages WHERE guid = ?', (guid,)).fetchone():
        raise ValueError(f'guid {guid} already present - it must be unique (mq.md 9.3)')
    if fields.get('status') not in STATUS.values():
        raise ValueError(f'status {fields.get("status")!r} is not in {sorted(STATUS.values())}'
                         ' - ask, then record it in mq.md section 3.1')
    p = fields.get('priority')
    if p is not None and not (0 <= int(p) <= 16):
        raise ValueError('priority is 0-16 (mq.x:81)')
    if fields.get('properties'):
        raise ValueError("write properties into 'metadata'; the 'properties' column is "
                         'dead (mq.md 2.1)')
    if fields.get('time_to_live') == 0:
        print('WARNING: time_to_live=0 means already expired (mq.md 3.5)')


def enqueue(body, *, guid=None, routing_header=None, properties=None,
            time_to_live=3600, priority=None, max_hops=None, status=STATUS['QUEUED'],
            mq_queue_id=0, dest_queue=None, resp_queue=None, sender=None, source=None,
            db=None):
    """Insert one message.  Returns (rowid, guid).  Rolls back on any failure."""
    db = db or DB               # resolve HERE, not in a default argument - see the note below
    # None/omitted means 'generate one'; an explicit '' means 'no guid' and must be refused,
    # so do not collapse the two with `guid or new_guid()` - that made the check below dead.
    guid = new_guid() if guid is None else guid
    fields = dict(body=body, title=routing_header, metadata=properties,
                  time_to_live=time_to_live, priority=priority, max_hops=max_hops,
                  status=status, dest_queue=dest_queue, resp_queue=resp_queue,
                  sender=sender, source=source)
    con = sqlite3.connect(db)
    con.isolation_level = None
    try:
        _check(con, fields, guid)
        cur = con.cursor()
        cur.execute('BEGIN IMMEDIATE')
        cur.execute(f"""
            INSERT INTO mq_messages (
              guid, body, title, metadata, time_to_live,
              creation_time, send_time, arrived_time,
              max_hops, priority, status,
              mq_queue_id, dest_queue, resp_queue, sender, source
            ) VALUES (?,?,?,?,?, {NOW},{NOW},{NOW}, ?,?,?, ?,?,?,?,?)""",
            (guid, body, routing_header, properties, time_to_live,
             max_hops, priority, status,
             mq_queue_id, dest_queue, resp_queue, sender, source))
        rowid = cur.lastrowid
        cur.execute('COMMIT')
        return rowid, guid
    except Exception:
        _rollback(con)
        raise
    finally:
        con.close()


def expired(db=None):
    """Messages past creation_time + time_to_live.  CAST both sides - mq.md 9.9."""
    db = db or DB
    con = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
    try:
        return con.execute("""
            SELECT id, guid, creation_time, time_to_live
            FROM mq_messages
            WHERE time_to_live IS NOT NULL
              AND CAST(strftime('%s',creation_time) AS INTEGER) + time_to_live
                  < CAST(strftime('%s','now') AS INTEGER)
            ORDER BY creation_time""").fetchall()
    finally:
        con.close()


if __name__ == '__main__':
    import sys
    print('This module is a library. Import it, or edit the calls below.', file=sys.stderr)
```

The `if __name__ == "__main__":` guard is mandatory, not stylistic. An unguarded import
script in this repo was once `import`ed to "dry run" it and re-executed its writes and its
backup copy for real, destroying the only pre-change snapshot.

**And `db=None`, not `db=DB`, is equally deliberate.** A Python default argument is bound
**once, when the function is defined**, so a module-level `DB` reassigned by the caller —

```python
import mq_helper as h
h.DB = '/tmp/test.s3db'      # has NO effect on a parameter declared db=DB
```

— is silently ignored and every write lands on the **original** path. *This is not
hypothetical: it happened while verifying this document.* Eleven rows were written into the
live `wflo.s3db` before the mistake was caught; the file was restored from its recorded row
counts and `sqlite_sequence` values and `VACUUM`ed back to its original 12,288 bytes, and the
schema was diffed against a pre-test capture to confirm nothing else had changed. Resolve the
path **inside** the function, and when you test, **pass `db=` explicitly** rather than
reassigning the module global.

`_check` rejects a status outside the five documented values rather than defaulting one —
`mq.md` §3.1 is the whole of the established vocabulary and a sixth value is a question for
the user, not a guess for the code.

---

## 12. Verify and report

Read back on a **fresh** connection:

```sql
SELECT m.id, m.guid, m.status, m.priority,
       m.creation_time, m.time_to_live,
       datetime(CAST(strftime('%s',m.creation_time) AS INTEGER) + m.time_to_live,
                'unixepoch') AS expires_at,
       length(m.body) AS body_bytes,
       m.title AS routing_header, m.metadata AS properties,
       q.name AS queue
FROM mq_messages m LEFT JOIN mq_queues q ON q.id = m.mq_queue_id
WHERE m.id = :new_id;
```

Confirm, every time:

- `guid` is set, unique, ≤ 64 characters and in the agreed format;
- `status` is one of the five documented values (`mq.md` §3.1);
- `creation_time` is **UTC** — compare it to `strftime('%Y-%m-%d %H:%M:%S','now')`, not to
  the wall clock, and expect a match to the second;
- `expires_at` is in the future and is what the user intended;
- `properties` (the `metadata` column) parses as `name=value,…` and no value contains a
  `,` or `=` (`mq.md` §6 — nothing escapes them);
- `routing_header` is *not* a human subject line (`mq.md` §2.1);
- the integrity sweep in `mq.md` §7 returns all zeros, and the duplicate-guid query returns
  nothing.

Then report the **guid** first, then the row id, the queue, the status label and the expiry
time. The guid is the identity the engine would use; the id is an implementation detail.

---

## 13. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the valid options are. |
| `guid` missing or duplicate | Reject before writing. Without a unique guid the message is unaddressable and every guid-keyed operation misbehaves (§3, `mq.md` §9.3). |
| An unknown code value is needed | Stop. Ask which integer. Record it in `mq.md` §3 in the same change. This is the common case: only `status` and `priority` have domains. |
| `Error: near "transaction": syntax error` | Quote it — `"transaction"` or `[transaction]` (`mq.md` §2.2). |
| `no such column: transaction_id` | The column in this file is `transaction`; the code's name is `transaction_id` (`mq.md` §9.1). Do not rename either without a decision. |
| `no such column: properties` on `mq_routes` | This file lacks the canonical column (`mq.md` §9.1). Put the value in `mq_queue_properties` or raise the gap. |
| `no such table: mq_msgndx` | Expected — the table is in `mqsql.cpp` and not in this file (`mq.md` §9.1). `CMQMessageIndex` cannot work here. §10 builds a file that has it. |
| Properties written and then unreadable | You probably used `properties` instead of `metadata` (`mq.md` §2.1). `UPDATE` the row to move the value; do not delete and re-insert. |
| A TTL query returns every row | `strftime` returns TEXT and a bare numeric compares less than any TEXT (`mq.md` §9.9). `CAST(... AS INTEGER)` both sides. |
| Expired messages are not being purged | Expected if you copied `mqsvc.cpp:1139` — it is offset-skewed (`mq.md` §9.4). Use §9. |
| Timestamps look hours out | You used `'localtime'`. This file is UTC (`mq.md` §4). Fix the rows; note that `time_to_live` arithmetic against them was wrong in the meantime. |
| `database is locked` | Another writer holds it. Wait and retry once; do not delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. A gap in autoincrement ids afterwards is normal and needs no repair. |
| Inserted the wrong values | **`UPDATE`, never delete-and-reinsert** — the guid is the identity and reusing it after a delete is worse than editing. **No table here has a modification timestamp** and `mq_logs` is never read, so the edit leaves no trace: tell the user. |
| A message must be removed | Prefer `status = 131072` (`MSGQ_MSG_STATUS_DELETED`) to a `DELETE` (§9). A real delete also orphans any `mq_logs` row pointing at it — there are no cascades. |
| A whole queue must be removed | In this file, delete its `mq_messages`, `mq_routes` and `mq_subscribers` rows and then the `mq_queues` row, in one transaction. For a *real* queue the engine removes the directory tree (`mqsvc.cpp:1830`) — deleting the file is the operation, not deleting rows. |

**Back up before any bulk or unusual write:**
`cp mq.s3db mq.s3db.$(date +%Y%m%d%H%M%S).bak` — timestamped, so a second run cannot
overwrite the only good snapshot.

---

## 14. Maintaining this file

- **Four decisions block normal use** (banner, §3, §4). Record each in `mq.md` as it is
  settled: the guid format (§4 there), the unset-reference sentinel (§4), the TTL policy
  (§3.5), and the `value_type` spelling (§3.7).
- **Re-read `mqsql.cpp` before trusting `mq.md` §9.1.** That divergence table compares this
  file against a source file in a different repository; it is the first thing that will rot
  if either side changes. Regenerate it the way it was made — build a database from the
  `CREATE TABLE` literals and diff `PRAGMA table_info` table by table.
- **If `mq_msgndx` is ever added here**, the `MESSAGE_STATUS` enum stops being an inference
  for `mq_messages.status` and becomes authoritative for a column that exists
  (`mq.md` §3.1). Update that section's evidence tier in the same change.
- **If a real queue file is ever created** (§10), this file stops being the only instance of
  the schema. Re-run the `DOCGEN` §2 probe against the real one and reconcile: a populated
  queue will settle `status`, `priority` direction, `queue_type` and the sentinel question
  in one pass.
- **If the `sysmq` daemon is ever run**, note what it does to a queue database and add the
  observed behaviour — every claim in both documents is currently source-derived, never
  observed.
- When any other **code value's meaning is learned**, record it in `mq.md` §3.
- When a **new procedure** is worked out (moving a message between queue files, replaying a
  dead-letter queue, a bulk import), add it as a numbered section in the same shape:
  inputs → pre-flight → transaction → verification.
- When a **step turns out to be wrong**, correct it in place rather than appending a caveat
  — this file is meant to be followed literally.
- **Verify before documenting.** Test on a copy (`cp mq.s3db /tmp/test.s3db`), never on the
  live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-08-17 | Created from [`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against a schema-only `mq.s3db` (7 tables, 0 rows, six `sqlite_sequence` rows with NULL `seq`). Established by execution that all seven tables issue ids from **1** (§2) and that timestamps must be **UTC** (`mq.md` §4). Procedures §5–§10 and the §11 wrapper verified on a copy. Recorded that this file is the **per-queue template schema**, not a store, and that no queue file or template exists anywhere in the three trees (`mq.md` banner). Six schema divergences from the canonical `mqsql.cpp` DDL established mechanically and each functional failure confirmed by running it (`mq.md` §9.1). Only two code domains established — `status` and `priority` (`mq.md` §3.1–3.2); everything else left explicitly unknown. Four decisions left open and blocking (§14). |
<footer class="copyright" />
