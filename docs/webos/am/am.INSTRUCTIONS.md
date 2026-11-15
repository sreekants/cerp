# `am.s3db` — Operating Instructions

Step-by-step procedures for writing to `am.s3db`. Written for a Claude agent working over
MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`am.md`](am.md) is the schema specification — column meanings,
code values, general write rules. This file is the *procedure*. When the two disagree,
`am.md` is authoritative on **what the data means**; this file is authoritative on **how to
perform the operation**.

> ### ⚠ Read this before the first insert
>
> **1. Nothing in the application uses this database** (`am.md` §9.1). No source file names
> `am`, any of its tables, or the word `asset`; there is no asset object type; nothing will
> read what you write. **The first insert is a decision to start using an unimplemented
> module** — confirm it explicitly with the user, not just the row's contents.
>
> **2. Four things must be decided before, not after, the first write.** Each is
> impossible or expensive to fix later:
> - the **GUID format** for `assets.guid` — the model's only join key (§3);
> - the **unit codes** for `infrastructures` measurements — without them a stored weight is
>   uninterpretable (§4 rule 3);
> - **`asset_reservations.status`** — NOT NULL, no default, no known value (§3);
> - the **`metadata` format** for the two VARCHAR(8192) columns (`am.md` §6).
>
> **3. Every procedure here is unexercised** — verified against a *copy*, never against real
> use, and with no application behaviour to check against.

---

## 1. Environment

`sqlite3` CLI 3.45.1 is on `PATH`. Use it for reads and simple literal writes:

```bash
sqlite3 -readonly am.s3db "SELECT id, guid, short_name FROM assets ORDER BY id;"
```

For anything inserting **user-supplied text** — an asset description, a reservation
subject, a `metadata` blob — use Python's bundled driver with **bound parameters**.
`metadata` is VARCHAR(8192) and will contain whatever structured format is chosen.

```python
sqlite3.connect('file:am.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('am.s3db')                          # writes only
```

**Never build SQL by string concatenation.**

---

## 2. The id rules

Three different behaviours in one database (`am.md` §4), all verified:

| Table | `id` handling | First id |
|---|---|---|
| `assemblies`, `asset_classes`, `assets`, `equipments`, `facilities`, `infrastructures`, `vehicles` | **Omit `id`** — AUTOINCREMENT, sequence seeded at 10000 | **10001** |
| `tools` | **Omit `id`** — AUTOINCREMENT, but **no sequence row** | **1** |
| `asset_reservations` | **Assign explicitly** — not AUTOINCREMENT | **1**, and **reused after delete** |

`asset_reservations` is the only table needing an explicit id, so it is the only one with
a non-obvious insert. **Verified on a copy**, all 17 columns named:

```sql
BEGIN IMMEDIATE;
INSERT INTO asset_reservations
  (id, asset_id, owner_id, owner, subject, description,
   creation_date, modification_date, remind_at, start_date, due_date,
   status, contact_id, type, priority, contact_address, ticket_id)
SELECT ifnull((SELECT MAX(id) FROM asset_reservations), 0) + 1,
       :asset_id, :owner_id, :owner, :subject, :description,
       strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
       strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
       :remind_at, :start_date, :due_date,
       :status, :contact_id, :type, :priority, :contact_address, :ticket_id;
COMMIT;
```

Three things about that statement are deliberate:

- **Both timestamps are generated in SQL, in one statement**, so `creation_date` and
  `modification_date` cannot disagree. *Verified:* after two inserts,
  `SELECT COUNT(*) … WHERE creation_date <> modification_date` returns 0.
- **`MAX(id)+1` is only safe inside `BEGIN IMMEDIATE`**, which is why the transaction is
  part of the template rather than optional. Two concurrent writers outside one would
  compute the same id.
- **`status` must be supplied.** It is the file's only NOT NULL data column and its domain
  is unknown (`am.md` §3.3). *Verified:* passing NULL raises
  `NOT NULL constraint failed: asset_reservations.status`. Ask for the value; never
  default it to `0` to get the insert through.

Read the id back with `SELECT MAX(id) FROM asset_reservations` inside the same
transaction — **not** `last_insert_rowid()`, which is meaningful here but returns the
rowid, and **not** a second `MAX(id)` after `COMMIT`, which another writer may have moved.

*Verified:* two inserts produced ids **1** and **2**; deleting id 2 and inserting again
produced **2** a second time — ids really are reused (`am.md` §4).

Read an AUTOINCREMENT id back with `last_insert_rowid()` (Python: `cur.lastrowid`).

**`tools` producing ids from 1 while its five sibling specialisations produce them from
10001 is a schema inconsistency, not something to correct in data** (`am.md` §9.7). Leave
it; just do not assume a tool id and an equipment id are from the same range.

The id origin differs in every database in this directory — `im`/`scm` from 1001, `crm`
mostly explicit, `cfm` and `dms` from 1 with resumption, `am` from 10001 with two
exceptions. **Always check `sqlite_sequence` first.**

---

## 3. The GUID rule — the model depends on it

The six specialisation tables join to `assets` by **`assets.guid = <table>.asset_guid`**, a
VARCHAR(80) string. There is no `asset_id` on any of them (`am.md` §4).

Nothing enforces this and there is **no unique index on `assets.guid`**, so:

1. **Every asset must get a GUID at insert.** An asset with a NULL or empty `guid` can never
   acquire a specialisation, and the §7 query in `am.md` exists to find them.
2. **The GUID must be unique.** Two assets sharing one make every specialisation join return
   both rows, silently.
3. **The format must be fixed before the first insert and recorded in `am.md` §4.** 80
   characters permits a braced UUID (`{A1B2...}`), a hyphenated UUID, or free text — nothing
   in the file says which. Ask.
4. **Matching is exact and case-sensitive.** A GUID written `{a1b2}` will not join to
   `{A1B2}`.

Generate the GUID yourself in one place, insert the asset and its specialisation in the same
transaction (§5), and never let the caller supply a GUID that is already in use:

```sql
SELECT 1 FROM assets WHERE guid = :guid;   -- must return nothing
```

---

## 4. Collect the inputs

### Required — ask if not supplied

| Procedure | Required inputs |
|---|---|
| Asset class (§5) | `name` |
| Asset (§6) | `short_name`, `asset_class_id`, and a **`guid`** (§3) |
| Specialisation (§7) | the parent asset's `guid`, and the kind of asset it is |
| Reservation (§8) | `asset_id`, `start_date`, `due_date`, **`status`** |

There is **no owner column on `assets`** (`am.md` §9.6) — if the user expects to record who
is responsible for an asset, tell them the schema has nowhere to put it. Only
`asset_reservations` has `owner_id`/`owner`, and the user directory is empty everywhere, so
take the id and the exact display-name spelling from the user.

### Fixed at insert — never take these from the user

| Column | Value |
|---|---|
| `id` | omitted, or computed for `asset_reservations` (§2) |
| `creation_date`, `modification_date` (reservations) | now, via `strftime('%Y-%m-%d %H:%M:%S','now','localtime')` |
| unset integer references | `0` (provisional — `am.md` §4) — **except the placement columns** |
| `location_id`, `network_node_id`, `longitude`, `latitude` | **`NULL`** unless the use case needs that placement mode. `NULL` means *this mode is not relevant to this asset*, and must be preserved (`am.md` §5.1). Never fill one in to "complete" a record, and never require two modes to agree. |

All date columns are named `_date` — this database has no `_time` columns at all, unlike
`dms.s3db`. Store the same text format everywhere: `YYYY-MM-DD HH:MM:SS`.

---

## 5. Pre-flight checks

Run all of these before opening the write transaction. Nothing in the database enforces any
of them.

1. **GUID present, unique, and correctly formatted** (§3). This is the check that matters
   most.
2. **Parent exists** — `SELECT 1 FROM asset_classes WHERE id = :asset_class_id`, and
   likewise `assets.id` before a reservation, `equipments.id` before an assembly.
3. **`asset_reservations.status` is supplied.** It is the only NOT NULL data column in the
   database and its domain is unknown (`am.md` §3.3) — §6 rule 3 applies.
4. **STOP if an unknown code value is needed.** `assets.asset_type`, `assets.status`,
   `infrastructure_type`, the four `*_unit` columns, and `asset_reservations.type` /
   `priority` all have **no established domain** (`am.md` §3). Ask which integer; record the
   answer in `am.md` §3 in the same change. Never invent one.
5. **Do not write an `infrastructures` measurement without its unit code** (`am.md` §3.2).
   A `weight` with an undefined `weight_unit` cannot be interpreted afterwards — this is the
   one unknown here that corrupts data rather than merely obscuring it.
6. **At most one specialisation per asset.** Check before inserting:
   ```sql
   SELECT 'vehicles' AS t FROM vehicles WHERE asset_guid = :guid
   UNION ALL SELECT 'equipments'      FROM equipments      WHERE asset_guid = :guid
   UNION ALL SELECT 'facilities'      FROM facilities      WHERE asset_guid = :guid
   UNION ALL SELECT 'infrastructures' FROM infrastructures WHERE asset_guid = :guid
   UNION ALL SELECT 'tools'           FROM tools           WHERE asset_guid = :guid
   UNION ALL SELECT 'assemblies'      FROM assemblies      WHERE asset_guid = :guid;
   ```
7. **No self-parent** on `asset_classes`, `equipments` or `assemblies`: `parent_id <> id`.
   Nothing prevents it and it makes the recursive tree query in `am.md` §7 loop.
8. **Length limits.** `VARCHAR(n)` is not enforced by SQLite, so check in code:
   `assets.short_name` 80 · `assets.name` 128 · `assets.description` 1024 · `assets.guid` 80 ·
   `assets.longitude`/`latitude` **32** · `asset_classes.name` 128 ·
   `equipments.serial_number` 128 but `tools`/`assemblies.serial_number` **80** ·
   `vehicles.vehicle_model` **32** · `vehicles.registration` 256 ·
   `metadata` **8192**.
9. **Double-booking check** before a reservation — warn, do not block:
   ```sql
   SELECT id, subject, start_date, due_date FROM asset_reservations
   WHERE asset_id = :asset_id AND start_date < :due_date AND :start_date < due_date;
   ```
   Nothing prevents overlapping bookings on one asset (`am.md` §7).
10. **Duplicate scan — warn, do not block.** For **prefix** matching use
    `substr(col,1,n) = :prefix`, never `LIKE :prefix || '%'` — in SQLite `LIKE`, `_` matches
    any single character, which has already caused silently skipped records during a real
    import in this repo. Asset codes are full of hyphens and underscores, so this matters:
    ```sql
    SELECT id, short_name, guid FROM assets WHERE substr(short_name,1,:n) = :prefix;
    ```

---

## 6. Procedure — create an asset class

The classification tree. Build parents before children.

```sql
BEGIN IMMEDIATE;

INSERT INTO asset_classes (parent_id, name, description, image, metadata)
VALUES (:parent_id, :name, :description, :image, :metadata);

COMMIT;
```

`parent_id = 0` for a root class. `asset_classes.parent_id` is **not indexed**
(`am.md` §9.5), so a deep tree walks slowly — keep it shallow, or expect full scans.

---

## 7. Procedure — register an asset with its specialisation

**One transaction.** A specialisation row whose `asset_guid` matches no asset is invisible
to every query in `am.md` §7, so the two writes must not be separable.

```sql
BEGIN IMMEDIATE;

-- 1. the general record. :guid must be unique and correctly formatted (section 3)
INSERT INTO assets (
  short_name, name, description, guid,
  asset_class_id, asset_type, status,
  location_id, ou_id, network_node_id,
  original_cost, replacement_cost, criticality, failure_cost_factor,
  installation_date, expiry_date, last_service_date, next_service_date,
  longitude, latitude, image, metadata
) VALUES (
  :short_name, :name, :description, :guid,
  :asset_class_id, :asset_type, :status,
  :location_id, :ou_id, :network_node_id,
  :original_cost, :replacement_cost, :criticality, :failure_cost_factor,
  :installation_date, :expiry_date, :last_service_date, :next_service_date,
  :longitude, :latitude, :image, :metadata
);

COMMIT;
```

Then **exactly one** of the following, in the same transaction, keyed on the same `:guid`:

```sql
-- vehicle
INSERT INTO vehicles (asset_guid, vin, registration, vehicle_model, gl_account)
VALUES (:guid, :vin, :registration, :vehicle_model, :gl_account);

-- equipment
INSERT INTO equipments (asset_guid, parent_id, serial_number, product_id, department, gl_account)
VALUES (:guid, :parent_id, :serial_number, :product_id, :department, :gl_account);

-- tool
INSERT INTO tools (asset_guid, serial_number, product_id)
VALUES (:guid, :serial_number, :product_id);

-- assembly (belongs to a piece of equipment)
INSERT INTO assemblies (asset_guid, serial_number, equipment_id, parent_id, product_id)
VALUES (:guid, :serial_number, :equipment_id, :parent_id, :product_id);

-- facility
INSERT INTO facilities (asset_guid, unit_id)
VALUES (:guid, :unit_id);

-- infrastructure. NOTE the misspelled column: lenght, not length (am.md section 9.2)
INSERT INTO infrastructures (
  asset_guid, infrastructure_type, material, product_id,
  weight, weight_unit, lenght, length_unit, width, width_unit, height, height_unit
) VALUES (
  :guid, :infrastructure_type, :material, :product_id,
  :weight, :weight_unit, :lenght, :length_unit, :width, :width_unit, :height, :height_unit
);
```

Two traps in that last one:

- **`lenght` is the real column name.** The companion `length_unit` is spelled correctly.
- **Do not pass a measurement with an unresolved unit code** (§5 rule 5). If the units are
  not yet decided, leave all eight measure/unit columns NULL and record the dimensions in
  `assets.description` until they are.

`longitude` and `latitude` on `assets` are **VARCHAR(32)** (`am.md` §9.4) — pass strings,
and fix a coordinate format (decimal degrees is the obvious choice) before the first insert.

---

## 8. Procedure — book an asset (create a reservation)

The one table needing an explicit id (§2) and the one with a mandatory unknown code (§5).

```sql
BEGIN IMMEDIATE;

INSERT INTO asset_reservations (
  id, asset_id, ticket_id, contact_id, contact_address,
  owner_id, owner, subject, description,
  creation_date, modification_date,
  start_date, due_date, remind_at,
  status, type, priority
)
SELECT
  ifnull((SELECT MAX(id) FROM asset_reservations),0)+1,
  :asset_id, :ticket_id, :contact_id, :contact_address,
  :owner_id, :owner, :subject, :description,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :start_date, :due_date, :remind_at,
  :status, :type, :priority;

COMMIT;
```

`ticket_id` links the booking to an `im.s3db` ticket — the **only cross-module target in
this database with real content** (226 rows). It cannot be validated from here.

Updating a reservation is the only place in this database where a modification timestamp
exists — use it:

```sql
UPDATE asset_reservations
SET status = :new_status,
    modification_date = strftime('%Y-%m-%d %H:%M:%S','now','localtime')
WHERE id = :id;
```

**`asset_reservations` is a verbatim clone of `crm.s3db` `activities`** (`am.md` §3.3),
differing only in two renamed foreign keys. If a `status`/`type`/`priority` vocabulary is
ever chosen for one, use the same on the other and record it in both files.

---

## 9. Runnable wrapper

Verified working against a copy of `am.s3db`. It enforces the GUID rule, the three id
behaviours, and the one-specialisation rule.

```python
#!/usr/bin/env python3
"""Insert helper for am.s3db.  No top-level side effects - safe to import."""
import sqlite3, sys, uuid

DB = 'am.s3db'

MANUAL_ID = {'asset_reservations'}      # the one non-AUTOINCREMENT table (am.md section 4)
SPECIALISATIONS = ('vehicles', 'equipments', 'facilities',
                   'infrastructures', 'tools', 'assemblies')
MAXLEN = {('assets','short_name'):80, ('assets','name'):128, ('assets','description'):1024,
          ('assets','guid'):80, ('assets','longitude'):32, ('assets','latitude'):32,
          ('asset_classes','name'):128, ('equipments','serial_number'):128,
          ('tools','serial_number'):80, ('assemblies','serial_number'):80,
          ('vehicles','vehicle_model'):32, ('vehicles','registration'):256}
MEASURES = [('weight','weight_unit'), ('lenght','length_unit'),   # note: lenght (section 7)
            ('width','width_unit'),   ('height','height_unit')]

def new_guid():
    """Braced upper-case UUID.  CONFIRM the format with the user first (section 3)."""
    return '{%s}' % str(uuid.uuid4()).upper()

def insert(cur, table, row, parents=()):
    for (t, c), n in MAXLEN.items():
        if t == table and row.get(c) and len(str(row[c])) > n:
            raise ValueError("%s.%s is %d chars, max %d" % (t, c, len(str(row[c])), n))
    for ptable, pid in parents:
        if pid and not cur.execute("SELECT 1 FROM %s WHERE id=?" % ptable, (pid,)).fetchone():
            raise ValueError("no such %s: %s" % (ptable, pid))
    if table == 'assets':
        if not row.get('guid'):
            raise ValueError("assets.guid is required - it is the only join key (section 3)")
        if cur.execute("SELECT 1 FROM assets WHERE guid=?", (row['guid'],)).fetchone():
            raise ValueError("duplicate assets.guid: %s" % row['guid'])
    if table == 'asset_reservations' and row.get('status') is None:
        raise ValueError("asset_reservations.status is NOT NULL and its domain is unknown "
                         "- ask which integer (am.md section 3.3)")
    if table == 'infrastructures':
        for m, u in MEASURES:
            if row.get(m) is not None and not row.get(u):
                raise ValueError("infrastructures.%s given without %s - unit codes are "
                                 "undefined (am.md section 3.2)" % (m, u))
    if table in SPECIALISATIONS:
        guid = row.get('asset_guid')
        if not cur.execute("SELECT 1 FROM assets WHERE guid=?", (guid,)).fetchone():
            raise ValueError("no asset with guid %s" % guid)
        for other in SPECIALISATIONS:
            if cur.execute("SELECT 1 FROM %s WHERE asset_guid=?" % other, (guid,)).fetchone():
                raise ValueError("asset %s already specialised as %s" % (guid, other))

    cols = list(row)
    if table in MANUAL_ID:
        cur.execute("INSERT INTO %s (id,%s) SELECT ifnull((SELECT MAX(id) FROM %s),0)+1,%s" % (
            table, ','.join(cols), table, ','.join(':' + c for c in cols)), row)
        return cur.execute("SELECT MAX(id) FROM %s" % table).fetchone()[0]
    cur.execute("INSERT INTO %s (%s) VALUES (%s)" % (
        table, ','.join(cols), ','.join(':' + c for c in cols)), row)
    return cur.lastrowid

def main():
    now = "strftime('%Y-%m-%d %H:%M:%S','now','localtime')"
    c = sqlite3.connect(DB); c.isolation_level = None
    cur = c.cursor(); cur.execute("BEGIN IMMEDIATE")
    try:
        root = insert(cur, 'asset_classes', dict(
            parent_id=0, name='Rotating Equipment', description=''))
        pumps = insert(cur, 'asset_classes', dict(
            parent_id=root, name='Pumps', description=''),
            parents=[('asset_classes', root)])
        guid = new_guid()
        asset = insert(cur, 'assets', dict(
            short_name='P-101', name='Feed Pump 101', description='', guid=guid,
            asset_class_id=pumps, asset_type=0, status=0,
            location_id=0, ou_id=0, network_node_id=0,
            original_cost=50000.0, replacement_cost=60000.0,
            criticality=0.0, failure_cost_factor=0.0,
            longitude='10.3951', latitude='63.4305'),
            parents=[('asset_classes', pumps)])
        spec = insert(cur, 'equipments', dict(
            asset_guid=guid, parent_id=0, serial_number='SN-000101',
            product_id=0, department='Operations', gl_account=0))
        book = insert(cur, 'asset_reservations', dict(
            asset_id=asset, ticket_id=0, contact_id=0, contact_address='',
            owner_id=112, owner='Sreekant Sreedharan',
            subject='Annual overhaul', description='',
            start_date='2026-09-01 08:00:00', due_date='2026-09-05 17:00:00',
            status=0, type=0, priority=0),      # ASK - am.md section 3.3
            parents=[('assets', asset)])
        cur.execute("UPDATE asset_reservations SET creation_date=%s, modification_date=%s "
                    "WHERE id=?" % (now, now), (book,))
        cur.execute("COMMIT")
    except Exception as e:
        cur.execute("ROLLBACK")
        print("ROLLBACK - nothing written: %s" % e, file=sys.stderr)
        raise
    print("class %d/%d, asset %d guid %s, equipment %d, reservation %d"
          % (root, pumps, asset, guid, spec, book))

if __name__ == "__main__":      # never give this file top-level side effects
    main()
```

The `status=0`, `type=0`, `asset_type=0` values are **placeholders for the example only** —
not established codes (`am.md` §3). Ask before using them for real. `new_guid()` picks a
braced upper-case UUID; **confirm that format** before it becomes the convention (§3).

The `if __name__ == "__main__":` guard is mandatory, not stylistic. An unguarded import
script in this repo was once `import`ed to "dry run" it and re-executed its writes and its
backup copy for real, destroying the only pre-change snapshot.

---

## 10. Verify and report

Read back on a **fresh** connection:

```sql
SELECT a.id, a.guid, a.short_name, c.name AS class,
       CASE WHEN v.id IS NOT NULL THEN 'vehicle'
            WHEN e.id IS NOT NULL THEN 'equipment'
            WHEN f.id IS NOT NULL THEN 'facility'
            WHEN i.id IS NOT NULL THEN 'infrastructure'
            WHEN t.id IS NOT NULL THEN 'tool'
            WHEN s.id IS NOT NULL THEN 'assembly'
            ELSE 'unspecialised' END AS kind
FROM assets a
LEFT JOIN asset_classes   c ON c.id = a.asset_class_id
LEFT JOIN vehicles        v ON v.asset_guid = a.guid
LEFT JOIN equipments      e ON e.asset_guid = a.guid
LEFT JOIN facilities      f ON f.asset_guid = a.guid
LEFT JOIN infrastructures i ON i.asset_guid = a.guid
LEFT JOIN tools           t ON t.asset_guid = a.guid
LEFT JOIN assemblies      s ON s.asset_guid = a.guid
WHERE a.id = :new_id;
```

Confirm, every time:

- the id is **≥ 10001** on the seven seeded tables — a low id means §2 was not followed
  (`tools` and `asset_reservations` legitimately start at 1);
- `guid` is set, unique, and in the agreed format;
- `kind` is **not** `unspecialised` if a specialisation was meant to be written — that
  means the `asset_guid` did not match, and the specialisation row is orphaned;
- the class joined (a NULL `class` for a non-zero `asset_class_id` means a bad id got
  through);
- no measurement was written without its unit code;
- the integrity sweep in `am.md` §7 still returns all zeros, and the three detection queries
  there (no-GUID assets, orphan specialisations, duplicate GUIDs) return nothing.

Then report the **new id**, the GUID, the name, the class, and the kind.

---

## 11. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the valid options are. |
| GUID missing or duplicate | Reject before writing. Without a unique GUID the asset cannot be specialised and every join in `am.md` §7 misbehaves (§3). |
| An unknown code value is needed | Stop. Ask which integer. Record it in `am.md` §3 in the same change. This happens on the very first reservation — `status` is NOT NULL and undefined. |
| A measurement is needed but units are not defined | Do not write it (§5 rule 5). Put the dimensions in `assets.description` and raise the unit vocabulary with the user. |
| `no such column: length` | The column is `lenght` (`am.md` §9.2). |
| `NOT NULL constraint failed: asset_reservations.status` | The only such constraint in the database. Supply the value; do not guess it. |
| `database is locked` | Another writer holds it. Wait and retry once; do not delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. On the eight AUTOINCREMENT tables a gap in ids is normal; on `asset_reservations` `MAX(id)+1` simply retries the same number. |
| Inserted the wrong values | **`UPDATE`, never delete-and-reinsert.** Only `asset_reservations` has a `modification_date` — for every other table the edit leaves no trace (`am.md` §9.6), so tell the user. |
| An asset must be retired | `assets.status` has no known values, so there is no "retired" state to set. Ask. Deleting the asset **orphans its specialisation row and its reservations**, and the specialisation is keyed on a GUID that no longer resolves — delete all of them in the same transaction, or leave the row and say so. |
| A reservation must be deleted | Its id is reused by the next insert (§2). Prefer leaving the row. |
| A specialisation was written to the wrong table | Delete it and insert into the right one **in one transaction** — the one-specialisation check in §5 rule 6 will otherwise reject the correction. |

**Back up before any bulk or unusual write:**
`cp am.s3db am.s3db.$(date +%Y%m%d%H%M%S).bak` — timestamped, so a second run cannot
overwrite the only good snapshot.

---

## 12. Maintaining this file

- **Four decisions block normal use** (banner, §3, §5). Record each in `am.md` as it is
  settled: the GUID format (§4 there), the `infrastructures` unit codes (§3.2), the
  `asset_reservations.status` vocabulary (§3.3), and the `metadata` format (§6).
- **Settle `assets.asset_type` early** (`am.md` §3.1). Whether it is the discriminator for
  the six specialisation tables changes this procedure — if it is, §7 must set it
  consistently with the specialisation row.
- **Whatever `status`/`type`/`priority` vocabulary is chosen for `asset_reservations`,
  apply the same to `crm.s3db` `activities`** — they are the same table (`am.md` §3.3).
  Record it in both files.
- When any other **code value's meaning is learned** — `assets.status`,
  `infrastructure_type`, the `criticality` scale and its direction — record it in
  `am.md` §3.
- **If the module is ever implemented**, this document stops being the only description of
  the schema. Re-run the `DOCGEN` §5 source-corroboration pass at that point and replace
  every "unknown" that the code settles.
- When a **new procedure** is worked out (retiring an asset, transferring one between
  locations, a bulk register import), add it as a numbered section in the same shape:
  inputs → pre-flight → transaction → verification.
- When a **step turns out to be wrong**, correct it in place rather than appending a
  caveat — this file is meant to be followed literally.
- **Verify before documenting.** Test on a copy (`cp am.s3db /tmp/test.s3db`), never on the
  live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-08-18 | §2's `asset_reservations` insert template expanded from an elided sketch (`(id, asset_id, status, ...)`) to all 17 columns, and verified on a copy — it had never been executable as written, failing `../DOCGEN.INSTRUCTIONS.md` §8 ("every SQL block has been executed") and §6 ("the insert template names every column"). Added the verified facts that both timestamps are generated in one statement, that `MAX(id)+1` requires `BEGIN IMMEDIATE`, that NULL `status` is rejected, and that ids are reused after delete. |
| 2026-08-17 | **Placement modes recorded as authoritative.** Sreekant Sreedharan stated that an asset may be a location in its own right, tied to the location hierarchy, or a node on a network; that these need not coincide; and that `NULL` on any of them means the mode is not relevant to the use case. A fourth, organisational mode (*belongs to* a site) was confirmed the same day — `assets` has no `site_id` and cannot express it directly. Corroborated against the DDL of `am.assets`, `loc.locations`, `loc.subdivisions` and `iot.devices`: every placement column is nullable with no default. `am.md` §5.1 added; §2.1, §4 and §5 amended; §4 here amended. **Supersedes the blanket \"recommend `0`\" guidance** on the four placement columns. See `loc.md` §4 rule 8 and §9.9. |
| 2026-08-17 | Created from [`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against a schema-only `am.s3db` (9 tables, 0 rows, no sign of prior use). Procedures §6–§8 and the §9 wrapper verified on a copy. Established the three id behaviours (§2) and the GUID join rule (§3) by execution, and confirmed `asset_reservations` is a verbatim clone of `crm.s3db` `activities` by schema comparison. **No code value established, and none can be** — verified that the word `asset` appears in no source or IDL file, and that no asset object type exists in either copy of the odesk enum (`am.md` §9.1). Four decisions left open and blocking (§12). |
<footer class="copyright" />
