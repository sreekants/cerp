# `loc.s3db` — Operating Instructions

Step-by-step procedures for writing to `loc.s3db`. Written for a Claude agent working
over MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`loc.md`](loc.md) is the schema specification — column
meanings, code values, general write rules. This file is the *procedure*. When the two
disagree, `loc.md` is authoritative on **what the data means**; this file is
authoritative on **how to perform the operation**.

> ### ⚠ Read this before the first insert
>
> **1. Nothing in the application uses this database** (`loc.md` header, §5). No source
> file names `loc` or any of its six tables; there is no location, site or subdivision
> object type; `ObjectTrader::GetDatasource` has no `loc` branch. **The first insert is
> a decision to start using an unimplemented module** — confirm it explicitly with the
> user, not just the row's contents.
>
> **2. Four things must be decided before, not after, the first write.** Each is
> expensive or impossible to fix later:
> - the **`type` vocabulary** for `locations`, `sites` and `subdivisions` — three
>   separate unknown domains (`loc.md` §3);
> - the **coordinate text format** — the geocode index is lexicographic, so only a
>   zero-padded fixed-width convention is searchable (`loc.md` §9.5);
> - **which of `subdivisions.location_id` and `subdivision_location` is authoritative**
>   (`loc.md` §9.3);
> - the **path convention** for `image`, `map` and `map_url` (`loc.md` §6).
>
> **3. Every procedure here is unexercised** — verified against a *copy*, never against
> real use, and with no application behaviour to check against.
>
> **4. There is nothing to undo with.** This file has no timestamps and no status column
> (`loc.md` §9.1), so a bad write cannot be dated, retired or rolled back selectively.
> `cp loc.s3db loc.s3db.bak` before any bulk or unusual write is the only recovery
> mechanism the schema permits.

---

## 1. Environment

`sqlite3` CLI **3.45.1** is on `PATH`. Use it for reads and for simple, fully literal
writes:

```bash
sqlite3 -readonly loc.s3db "SELECT id, short_name, name FROM locations ORDER BY id;"
```

For anything inserting **user- or file-supplied text** — a place name, a street, a
description, an imported gazetteer row — use Python's bundled driver with **bound
parameters**:

```python
sqlite3.connect('file:loc.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('loc.s3db')                          # writes only
```

**Never build SQL by string concatenation.** Place names carry apostrophes
(`St John's`), hyphens and non-ASCII characters as a matter of course; the file is UTF-8
and will store them correctly, but only through a bound parameter.

If an MCP SQLite server is connected, use it instead and skip both — the SQL below is
unchanged either way, only the transport differs.

---

## 2. The id rules

Two behaviours in one database (`loc.md` §4 rule 1), both verified by inserting a row
into every table on a copy:

| Table | `id` handling | First id |
|---|---|---|
| `locations`, `sites`, `subdivisions`, `addresses` | **Omit `id`** — AUTOINCREMENT, sequence seeded at 10000 | **10001** |
| `postal_codes`, `subdivision_location` | **Omit `id`** — AUTOINCREMENT, but **no sequence row** | **1** |

Read the new id back with `last_insert_rowid()` (Python: `cur.lastrowid`).

**Never supply `id` yourself.** AUTOINCREMENT ids are never reused: deleting the highest
row and inserting again produced the *next* id, not the freed one (verified). Gaps in
the id sequence are normal and are not a sign of loss.

Check `sqlite_sequence` before assuming anything:

```bash
sqlite3 -readonly loc.s3db "SELECT name, seq FROM sqlite_sequence ORDER BY name;"
```

The id origin differs in every database in this directory — `im`/`scm` from 1001, `crm`
mostly explicit, `cfm` and `dms` from 1, `am`/`iot`/`loc` from 10001 with exceptions.
The `1000`-seed rule in `../DOCGEN.INSTRUCTIONS.md` §0 does **not** hold here.

---

## 3. The GUID rule

`sites.guid` and `subdivisions.guid` are `VARCHAR(40) UNIQUE` and are how `iot.s3db`
`devices.site_id` is meant to reach a site from outside (`loc.md` §5).

1. **Set a GUID on every `sites` and `subdivisions` row.** A row with a blank or NULL
   guid cannot be referenced externally.
2. **Use the platform's own form:** a **36-character lowercase hyphenated unbraced**
   UUID. This is not a preference — it is what `CUUID::ToString` emits
   (`empact .../uuid/uuidimp.cpp:178-192`, `MAX_UUID_LENGTH 36` at line 33), and what
   `webos/src/oobj/portable/Server.cpp:257-261` produces. Python: `str(uuid.uuid4())`.
3. **Do not mix in the 32-character unhyphenated `ToBasicString` form** or a braced
   form. Matching is exact and case-sensitive.
4. **`''` collides, `NULL` does not.** `UNIQUE` treats the empty string as a value —
   two blank guids raise `UNIQUE constraint failed` — but SQLite treats NULLs as
   distinct, so any number of NULL-guid rows will insert silently (both verified). This
   makes the *empty string* the safer sentinel to forbid, and NULL the dangerous one.
   Check before inserting:

```sql
SELECT 1 FROM sites WHERE guid = :guid;   -- must return nothing
```

---

## 4. Collect the inputs

### Required — ask if not supplied

| Procedure | Required inputs |
|---|---|
| Postal code (§6) | `postal_code`, `city`, `country` |
| Address (§7) | `name`, `street`, `city`, `country` |
| Location (§8) | `short_name`, `name` |
| Site (§9) | `short_name`, and a **`guid`** (§3) |
| Subdivision (§10) | `short_name`, a **`guid`**; then `site_id` and/or `location_id` — **whichever placement modes apply** (`loc.md` §4 rule 8). Neither is required; ask which the use case needs. |

### Optional — supply a default only where one is stated

| Input | Column(s) | Default |
|---|---|---|
| Parent location | `locations.parent_id` | `0` (a root) — or **`NULL`**, see below |
| Address of a location | `locations.address_id` + `address` | `0` + `''` — **both or neither** |
| Coordinates | `latitude`, `longitude` | `''`, and see the format warning in §5 |

> **Placement is optional by design, in four independent modes** (`loc.md` §4 rule 8):
> by the row's own coordinates, by its position in the location hierarchy, by a network
> node, or organisationally by the site it belongs to. A row may use **any combination**,
> and **`NULL` on any placement column means that mode is not relevant to this row** —
> `parent_id`, `address_id`, `network_node_id`, `longitude`, `latitude` on `locations`;
> `location_id` and `site_id` on `subdivisions`.
>
> Ask which modes the use case needs, set those, and **leave the rest NULL** rather than
> filling them with `0`. Do not treat a NULL placement column as a record to be
> completed, and do not require two modes to agree.
| Owner | `sites`/`subdivisions` `owner_id` + `owner` | `0` + `''` — **both or neither** |
| Team | `team_id` | `0` |
| Images and maps | `image`, `map`, `map_url` | `''` |

### Always fixed at insert — never take these from the user

| Column | Value |
|---|---|
| `id` | **omitted** on every table (§2) |
| `network_node_id` | **`NULL`** unless the user supplies a node id. Its purpose is known — placement mode 3 — but the registry it points into exists in no database (`loc.md` §5), so it cannot be validated. Never invent one. |
| `dim_site_id`, `dim_subdivision_id` | `0` — `dim_site` and `dim_subdivision` do not exist in `bi.s3db` or anywhere else |
| unset integer references | `0`; unset text `''` (`loc.md` §4 rule 2 — provisional) |

**There is no timestamp column to set** and no `status` column to initialise. If the
user expects a created-on date, tell them the schema has nowhere to put it
(`loc.md` §9.1).

### Stop and ask

**Any `type` value.** `locations.type`, `sites.type` and `subdivisions.type` all have
**unknown domains** (`loc.md` §3) and there is no `TYPE_*` lookup table in this file.
Do not pick a number, do not reuse a ladder from `im` or `cfm`, and do not assume the
three columns share a vocabulary. Ask the user which integer means what, write it, then
record the answer in `loc.md` §3 **in the same change**.

The same applies to `postal_codes.city_flag` and `day_light_saving` — both are
VARCHAR(32) holding a flag whose spelling (`Y`/`1`/`true`/a word) is unestablished.

---

## 5. Resolve parents — show the options, do not guess

Every parent reference is resolved by id. **Do not match a parent by name for the user**
— show them the candidates and let them choose. Names are not unique in any of these
tables and nothing constrains them.

```sql
-- candidate locations, with their place in the tree
SELECT l.id, l.short_name, l.name, ifnull(p.short_name,'(root)') AS parent
  FROM locations l LEFT JOIN locations p ON p.id = l.parent_id
 ORDER BY parent, l.short_name;

-- candidate sites
SELECT id, guid, short_name, description, owner FROM sites ORDER BY short_name;

-- candidate addresses
SELECT id, name, street_no, street, city, country FROM addresses ORDER BY name;

-- candidate gazetteer rows for one code -- expect MORE THAN ONE (loc.md 9.7)
SELECT id, postal_code, city, province, country, street_no, street
  FROM postal_codes WHERE postal_code = :postal_code ORDER BY city, street;
```

Two traps specific to this file:

- **`short_name` repeats across parents by design.** A building called `B2` may exist at
  every campus. Resolution must be **parent-scoped**: filter on `parent_id` (locations)
  or `site_id` (subdivisions), never on the name alone.
- **`postal_codes` is not keyed by postal code.** It carries `street_no` and `street`, so
  one code legitimately has many rows and `IDX_POSTAL_CODES_POSTAL_CODE` is not `UNIQUE`
  (`loc.md` §9.7). `addresses.postal_code_id` selects **one particular gazetteer row**.
  Ask which, or store `0` and rely on the denormalised `addresses.postal_code` text.

### ⚠ Never use `LIKE` for prefix matching

`_` is a single-character wildcard, so `WHERE short_name LIKE 'GLOS_%'` matches
`GLOS-B2` as well as `GLOS_B2`. Location codes in particular are full of hyphens and
underscores. Use `substr`:

```sql
SELECT id, short_name FROM locations WHERE substr(short_name, 1, 4) = 'GLOS';
```

This is not hypothetical — the same mistake silently skipped three records during a real
import into `im.s3db` (`im.INSTRUCTIONS.md` §10). Note that `substr` does **not** use
`IDX_LOCATIONS_NAME` as a search — the plan degrades to a covering `SCAN` (verified) —
which is correct but slower. Correctness first.

---

## 6. Pre-flight checks

Run all of these **before** opening the write transaction. Nothing in the database
enforces any of them.

1. **`id` is not being supplied** (§2).
2. **Every parent id exists.** `SELECT 1 FROM <parent> WHERE id = ?` for
   `locations.parent_id`, `locations.address_id`, `addresses.postal_code_id`,
   `subdivisions.site_id`, `subdivisions.location_id`,
   `subdivision_location.subdivision_id` and `.location_id`. There are no foreign keys;
   an orphan inserts happily.
3. **`guid` is present, correctly formatted and not already used** (§3), for `sites` and
   `subdivisions`.
4. **No cycle in `locations.parent_id`.** Walk the chain from the proposed parent up to
   a root before writing. A cycle makes the tree query in `loc.md` §7 Q1 run forever, and
   nothing in SQLite prevents `parent_id = id`.
5. **Denormalised pairs are both set or both unset**: `address_id`/`address`,
   `postal_code_id`/`postal_code`, `owner_id`/`owner` (`loc.md` §4 rule 4).
   Note this is a *pairing* rule, not a completeness rule — `address_id` NULL with
   `address` NULL is a perfectly good row (`loc.md` §4 rule 8).
5a. **Do not cross-check the placement modes against each other.** A row whose own
   coordinates differ from its parent's, which has coordinates and no `parent_id`, or
   whose `site_id` and `location_id` imply different places, is **not** inconsistent —
   the four modes are independent by design (`loc.md` §4 rule 8). Check that each mode
   you *are* setting resolves; never check them against one another.
6. **Length limits.** SQLite does **not** enforce `VARCHAR(n)` — a 100-character string
   goes into a `VARCHAR(80)` column unchanged (verified). Check them yourself. Watch the
   mismatched twins in particular (`loc.md` §9.6): `postal_codes.street` is 128 but
   `addresses.street` is 80, `postal_codes.street_no` is 32 but `addresses.street_no` is
   **16**, `postal_codes.postal_code` is 64 but `addresses.postal_code` is 32. **Never
   populate `addresses` from `postal_codes` with a bare `INSERT … SELECT`.**
7. **Duplicate scan — warn, do not block.** Nothing forbids two locations with the same
   `short_name` under the same parent, or two identical `subdivision_location` rows.

```sql
SELECT id, short_name FROM locations
 WHERE ifnull(parent_id,0) = :parent_id AND short_name = :short_name;
```

8. **Self-reference guard on links.** `subdivision_location` has no `UNIQUE` on the pair;
   inserting the same link twice succeeds. Use the idempotent form in §10.
9. **`type` is a value the user gave you**, not one you chose (§4).

---

## 7. Procedure — add a gazetteer row (`postal_codes`)

**Inputs:** `postal_code`, `city`, `country`; optionally the other 14 columns.
**Pre-flight:** checks 1, 6, 9. Also decide the `city_flag` / `day_light_saving` spelling
(§4) — the first row sets the convention.

```sql
BEGIN IMMEDIATE;
INSERT INTO postal_codes
  (postal_code, city, province, country, province_abbr, area_code, city_flag,
   time_zone, day_light_saving, elevation, population, dwelling, area,
   street_no, street, latitude, longitude)
VALUES
  (:postal_code, :city, :province, :country, :province_abbr, :area_code, :city_flag,
   :time_zone, :day_light_saving, :elevation, :population, :dwelling, :area,
   :street_no, :street, :latitude, :longitude);
COMMIT;
-- first id is 1, NOT 10001 (section 2)
```

`elevation` and `area` have **no unit column anywhere in the file**. If either is
supplied, record the unit in `loc.md` §9.5 in the same change, or the number is
meaningless.

**For a bulk gazetteer load** — a commercial postal-code dataset is what this table's
column set was designed for — treat it as a §11 procedure: back up first, load inside
one transaction, and reconcile `COUNT(*)` against the source file before committing.

---

## 8. Procedure — add an address

**Inputs:** `name`, `street`, `city`, `country`; optionally `street_no`, `province`,
`postal_code`, `postal_code_id`.
**Pre-flight:** checks 1, 2 (`postal_code_id`), 5, 6, 7.

```sql
BEGIN IMMEDIATE;
INSERT INTO addresses
  (name, description, street_no, street, city, province, country,
   postal_code, postal_code_id)
VALUES
  (:name, :description, :street_no, :street, :city, :province, :country,
   :postal_code, :postal_code_id);
COMMIT;
-- -> 10001 on the first row
```

If `postal_code_id` is set, `postal_code` must be the text of **that** gazetteer row
(check 5). If the user cannot say which gazetteer row applies, store `0` and the text
only.

---

## 9. Procedure — add a location, and nest it

**Inputs:** `short_name`, `name`; optionally `parent_id`, `address_id` + `address`,
coordinates, `type`.
**Pre-flight:** checks 1, 2, 4 (cycle), 5, 6, 7, 9.

```sql
BEGIN IMMEDIATE;
INSERT INTO locations
  (short_name, name, description, longitude, latitude, map_url,
   parent_id, network_node_id, address_id, address, type, image)
VALUES
  (:short_name, :name, :description, :longitude, :latitude, :map_url,
   :parent_id, 0, :address_id, :address, :type, :image);
COMMIT;
-- -> 10001 on the first row
```

**Coordinates.** `longitude` and `latitude` are `VARCHAR(64)` and the index over them is
lexicographic (`loc.md` §9.5). `'9.5'` sorts **after** `'10.0'`. Until a zero-padded
fixed-width signed convention is agreed and recorded in `loc.md` §4, either store the
coordinates knowing they are not range-searchable, or agree the format now. Do not
invent one silently — retrofitting means rewriting every row.

**Re-parenting an existing location** is an update, and needs the cycle check (§6 check
4) just as much as an insert does. The `reparent()` helper in §11 performs it.

---

## 10. Procedure — add a site, then a subdivision that places it

A site has no location of its own (`loc.md` §9.8); it acquires one only through a
subdivision. Create both, in that order.

**Pre-flight:** checks 1, 2, 3, 5, 6, 7, 8, 9.

```sql
BEGIN IMMEDIATE;

INSERT INTO sites
  (guid, short_name, description, dim_site_id, map,
   owner_id, owner, team_id, type, image)
VALUES
  (:site_guid, :site_short_name, :site_description, 0, :map,
   :owner_id, :owner, :team_id, :type, :image);
-- capture last_insert_rowid() as :site_id

INSERT INTO subdivisions
  (guid, short_name, description, dim_subdivision_id, site_id, location_id,
   owner_id, owner, team_id, type, image)
VALUES
  (:sub_guid, :sub_short_name, :sub_description, 0, :site_id, :location_id,
   :owner_id, :owner, :team_id, :type, :image);

-- the link row, same transaction, idempotent
INSERT INTO subdivision_location (subdivision_id, location_id)
SELECT last_insert_rowid(), :location_id
 WHERE NOT EXISTS (SELECT 1 FROM subdivision_location
                    WHERE subdivision_id = last_insert_rowid()
                      AND location_id    = :location_id);

COMMIT;
```

**Write both representations of the placement.** `subdivisions.location_id` and
`subdivision_location` record the same fact two different ways and nothing keeps them in
step (`loc.md` §9.3). Until the user decides which is authoritative, **write both in the
same transaction, always** — a subdivision and its link row are one write, never two.

### Adding a further location to an existing subdivision

The link table is many-to-many; the direct column is not. A second location can only be
recorded through the link table, and doing so is the point at which the two
representations start to disagree. Say so to the user when it happens.

```sql
INSERT INTO subdivision_location (subdivision_id, location_id)
SELECT :subdivision_id, :location_id
 WHERE NOT EXISTS (SELECT 1 FROM subdivision_location
                    WHERE subdivision_id = :subdivision_id
                      AND location_id    = :location_id);
```

**Direction is not symmetric.** `IDX_SUBDIVISION_LOCATION` leads on `subdivision_id`, so
"which locations does this subdivision occupy" is an indexed `SEARCH` and "which
subdivisions are at this location" is a full `SCAN` (both verified). Prefer the first
form where you have the choice.

---

## 11. Runnable wrapper

Verified working against a copy of `loc.s3db`: it creates a gazetteer row, an address, a
campus, a building nested under it, a site, a subdivision and the link row, in one
transaction, and it rejects each of the eight failure cases listed below.

**No top-level side effects** — execution is gated behind `if __name__ == "__main__":`
so the file is safe to `import` and inspect. **Never "dry run" a script by importing
it.** Doing exactly that once re-executed a backup copy and overwrote the only
pre-change snapshot.

```python
#!/usr/bin/env python3
"""Insert helper for loc.s3db.  No top-level side effects - safe to import."""
import sqlite3, uuid

DB = 'loc.s3db'

GUID_TABLES = ('sites', 'subdivisions')
MAXLEN = {
 ('postal_codes','postal_code'):64, ('postal_codes','city'):80,
 ('postal_codes','province'):80,    ('postal_codes','country'):80,
 ('postal_codes','province_abbr'):80,('postal_codes','area_code'):32,
 ('postal_codes','city_flag'):32,   ('postal_codes','time_zone'):32,
 ('postal_codes','day_light_saving'):32,('postal_codes','elevation'):32,
 ('postal_codes','area'):32,        ('postal_codes','street_no'):32,
 ('postal_codes','street'):128,     ('postal_codes','latitude'):32,
 ('postal_codes','longitude'):32,
 ('addresses','name'):80,           ('addresses','description'):80,
 ('addresses','street_no'):16,      ('addresses','street'):80,
 ('addresses','city'):80,           ('addresses','province'):80,
 ('addresses','country'):80,        ('addresses','postal_code'):32,
 ('locations','short_name'):80,     ('locations','name'):128,
 ('locations','description'):1024,  ('locations','longitude'):64,
 ('locations','latitude'):64,       ('locations','map_url'):1024,
 ('locations','address'):256,       ('locations','image'):256,
 ('sites','guid'):40,               ('sites','short_name'):80,
 ('sites','description'):80,        ('sites','map'):128,
 ('sites','owner'):80,              ('sites','image'):256,
 ('subdivisions','guid'):40,        ('subdivisions','short_name'):80,
 ('subdivisions','description'):80, ('subdivisions','owner'):80,
 ('subdivisions','image'):256,
}
PARENTS = {
 'addresses':     [('postal_code_id','postal_codes')],
 'locations':     [('parent_id','locations'), ('address_id','addresses')],
 'subdivisions':  [('site_id','sites'), ('location_id','locations')],
 'subdivision_location': [('subdivision_id','subdivisions'), ('location_id','locations')],
}

def new_guid():
    """36-char lowercase hyphenated UUID - the form CUUID::ToString emits
    (empact uuidimp.cpp:33,178).  Fits VARCHAR(40)."""
    return str(uuid.uuid4())

def insert(cur, table, row):
    if 'id' in row:
        raise ValueError("never supply id - every table here is AUTOINCREMENT")
    for col, val in row.items():
        n = MAXLEN.get((table, col))
        if n and val is not None and len(str(val)) > n:
            raise ValueError("%s.%s is %d chars, declared VARCHAR(%d) - SQLite will "
                             "store it anyway" % (table, col, len(str(val)), n))
    for col, ptable in PARENTS.get(table, ()):
        pid = row.get(col)
        if pid and not cur.execute(
                "SELECT 1 FROM %s WHERE id=?" % ptable, (pid,)).fetchone():
            raise ValueError("no such %s: %s (%s.%s)" % (ptable, pid, table, col))
    if table in GUID_TABLES:
        if not row.get('guid'):
            raise ValueError("%s.guid is UNIQUE and is the external handle - set it" % table)
        if cur.execute("SELECT 1 FROM %s WHERE guid=?" % table,
                       (row['guid'],)).fetchone():
            raise ValueError("duplicate %s.guid: %s" % (table, row['guid']))
    if table == 'locations' and row.get('parent_id'):
        node, seen = row['parent_id'], set()
        while node:
            if node in seen:
                raise ValueError("locations.parent_id %s is already in a cycle"
                                 % row['parent_id'])
            seen.add(node)
            r = cur.execute("SELECT parent_id FROM locations WHERE id=?",
                            (node,)).fetchone()
            node = r[0] if r else None
    if table == 'locations' and row.get('address_id') and not row.get('address'):
        raise ValueError("locations.address_id set without locations.address - the pair "
                         "must be written together (loc.md section 4)")
    if table in ('sites','subdivisions') and bool(row.get('owner_id')) != bool(row.get('owner')):
        raise ValueError("%s.owner_id and .owner must be set together" % table)
    cols = list(row)
    cur.execute("INSERT INTO %s (%s) VALUES (%s)" % (
        table, ','.join(cols), ','.join(':' + c for c in cols)), row)
    return cur.lastrowid

def reparent(cur, location_id, new_parent_id):
    """Move a location, refusing any move that would create a cycle (loc.md 4.7)."""
    seen, node = {location_id}, new_parent_id
    while node:
        if node in seen:
            raise ValueError("parent_id %s would create a cycle through %s"
                             % (new_parent_id, node))
        seen.add(node)
        row = cur.execute("SELECT parent_id FROM locations WHERE id=?",
                          (node,)).fetchone()
        if row is None:
            raise ValueError("no such locations row: %s" % node)
        node = row[0]
    cur.execute("UPDATE locations SET parent_id=? WHERE id=?",
                (new_parent_id, location_id))

def link(cur, subdivision_id, location_id):
    """Idempotent subdivision <-> location link."""
    cur.execute("INSERT INTO subdivision_location (subdivision_id, location_id) "
                "SELECT :s, :l WHERE NOT EXISTS (SELECT 1 FROM subdivision_location "
                "WHERE subdivision_id=:s AND location_id=:l)",
                {'s': subdivision_id, 'l': location_id})

def main():
    c = sqlite3.connect(DB); c.isolation_level = None
    cur = c.cursor(); cur.execute("BEGIN IMMEDIATE")
    try:
        pc = insert(cur, 'postal_codes', dict(
            postal_code='7034', city='Trondheim', province='Trondelag',
            country='Norway', province_abbr='TRD', latitude='63.4187',
            longitude='10.4022'))
        addr = insert(cur, 'addresses', dict(
            name='NTNU Gloshaugen', description='', street_no='1',
            street='Hogskoleringen', city='Trondheim', province='Trondelag',
            country='Norway', postal_code='7034', postal_code_id=pc))
        campus = insert(cur, 'locations', dict(
            short_name='GLOS', name='Gloshaugen Campus', description='',
            longitude='10.4022', latitude='63.4187', map_url='', parent_id=0,
            network_node_id=0, address_id=addr,
            address='1 Hogskoleringen, Trondheim', type=0, image=''))
        lab = insert(cur, 'locations', dict(
            short_name='GLOS-B2', name='Gloshaugen Building 2', description='',
            longitude='10.4022', latitude='63.4187', map_url='', parent_id=campus,
            network_node_id=0, address_id=0, address='', type=0, image=''))
        site = insert(cur, 'sites', dict(
            guid=new_guid(), short_name='NTNU-TRD', description='Trondheim site',
            dim_site_id=0, map='', owner_id=0, owner='', team_id=0, type=0, image=''))
        sub = insert(cur, 'subdivisions', dict(
            guid=new_guid(), short_name='LAB-1', description='Process lab',
            dim_subdivision_id=0, site_id=site, location_id=lab,
            owner_id=0, owner='', team_id=0, type=0, image=''))
        link(cur, sub, lab)
        cur.execute("COMMIT")
        print("postal_code=%d address=%d campus=%d building=%d site=%d subdivision=%d"
              % (pc, addr, campus, lab, site, sub))
    except Exception:
        cur.execute("ROLLBACK")
        raise
    finally:
        c.close()

if __name__ == "__main__":
    main()
```

Verified rejections, each raising before any row is written:

| Attempt | Message |
|---|---|
| `sites` with no guid | `sites.guid is UNIQUE and is the external handle - set it` |
| `sites` with a guid already present | `duplicate sites.guid: …` |
| any table with `id` supplied | `never supply id - every table here is AUTOINCREMENT` |
| `locations.short_name` of 81 chars | `locations.short_name is 81 chars, declared VARCHAR(80) …` |
| `subdivisions.site_id = 99999` | `no such sites: 99999 (subdivisions.site_id)` |
| `locations.address_id` without `address` | `… the pair must be written together` |
| `sites.owner_id` without `owner` | `sites.owner_id and .owner must be set together` |
| `reparent(10001, 10002)` where 10002 is a child of 10001 | `parent_id 10002 would create a cycle through 10001` |

Rollback verified: an exception raised mid-transaction left 0 rows behind, and calling
`link()` twice with the same pair left exactly 1 link row.

---

## 12. Verify and report

Read the row back **on a fresh connection**, with its parents joined, so you are seeing
committed state and not your own transaction.

```sql
-- a subdivision, fully resolved
SELECT d.id, d.guid, d.short_name, d.owner,
       s.short_name AS site,
       l.short_name AS location, l.name AS location_name,
       a.street_no || ' ' || a.street || ', ' || a.city AS address,
       p.postal_code, p.province, p.country,
       (SELECT COUNT(*) FROM subdivision_location sl
         WHERE sl.subdivision_id = d.id) AS link_rows
  FROM subdivisions d
  LEFT JOIN sites        s ON s.id = d.site_id
  LEFT JOIN locations    l ON l.id = d.location_id
  LEFT JOIN addresses    a ON a.id = l.address_id
  LEFT JOIN postal_codes p ON p.id = a.postal_code_id
 WHERE d.id = :id;
```

What must be true:

1. The id is in the expected range — 10001+ for `locations`, `sites`, `subdivisions`,
   `addresses`; 1+ for `postal_codes`, `subdivision_location` (§2).
2. `guid` is present, 36 characters, and matches nothing else (§3).
3. Every joined parent column is non-NULL where an id was supplied — a NULL means the
   parent id is an orphan.
4. `link_rows` ≥ 1 and includes `d.location_id` — the two placements agree
   (`loc.md` §7 Q6 checks this across the whole file).
5. Denormalised pairs agree (`loc.md` §7 Q5).
6. `loc.md` §7 Q2 still returns 0 for every reference.

Then report to the user: **the table, the new id, the guid, and the parents it was
attached to** — plainly, by name and id. If it was an update, say explicitly that the
file records no modification time, so the change is not visible in the data
(`loc.md` §9.1).

---

## 13. Failure handling

| Situation | Action |
|---|---|
| A pre-flight check fails | **Do not open the transaction.** Report which check and which value, and ask. Never "fix" the input silently. |
| `database is locked` | Another connection holds a write lock. Retry after a moment; if it persists, find the process. Never copy the file aside and write to the copy — the copy will be abandoned. |
| Exception mid-transaction | `ROLLBACK`, then re-read. AUTOINCREMENT ids consumed by the failed attempt are **not** returned; the gap is normal and is not corruption. |
| `UNIQUE constraint failed: sites.guid` | The guid is already in use (or two rows both have `''`). Generate a new one; do not reuse the existing row without asking. |
| `NOT NULL constraint failed: subdivision_location.…` | Both link columns are required. Supply both ids. |
| Wrong values written, transaction committed | `UPDATE` in a new transaction. There is no history and no timestamp, so **there is no record that the wrong value was ever there** — tell the user what the previous value was, since the file no longer can. |
| A record created in error | There is no `status` column to retire it with (`loc.md` §9.1), so `DELETE` is the only removal. Before deleting, run `loc.md` §7 Q2 to see what points at it; nothing cascades, and every child pointer is left dangling. Confirm with the user first. |
| Anything bulk or unusual | `cp loc.s3db loc.s3db.bak` **first**. This is the only recovery mechanism the schema permits. |

---

## 14. Maintaining this file

- A **new procedure** gets a new numbered section in the same shape:
  inputs → pre-flight → transaction → verification → failure handling.
- A **learned code value** — any `type`, `city_flag` or `day_light_saving` meaning —
  goes into `loc.md` §3 in the **same change** that first uses it, with its evidence
  tier.
- A **settled convention** — the sentinel, the coordinate format, the image path form,
  which of `subdivisions.location_id`/`subdivision_location` wins — goes into `loc.md`
  §4 and the corresponding §9 entry is updated to say it is resolved.
- A **step found wrong** is corrected in place. This file is meant to be followed
  literally; a stale caveat appended below a wrong instruction is worse than a rewrite.
- **Verify before documenting.** Reads against the live file, writes against a copy.
- When the schema or content changes materially, re-run the probe in
  `../DOCGEN.INSTRUCTIONS.md` §2 and reconcile every count in both documents. Counts rot
  first.

### Change log

| Date | Change |
|---|---|
| 2026-08-17 | **Placement modes recorded as authoritative, then extended to four.** Sreekant Sreedharan stated that a positioned thing may be a location in its own right, tied to the location hierarchy, or a network node; that these need not coincide; and that `NULL` on any of them means the mode is not relevant to the use case. On the same day, confirmed that **site/subdivision membership is a fourth, organisational placement mode**. Corroborated against the DDL of `loc.locations`, `loc.subdivisions`, `am.assets` and `iot.devices` — every placement column is nullable with no default. `loc.md` §4 rule 8 added (four-mode table), §9.9 added (assets have no `site_id`); §2.1, §2.2, §2.3, §4 rule 2, §5, §8 rule 8 and §9.8 amended; §4 and §6 here amended. **Supersedes the blanket "use `0`, not NULL" guidance** on every placement column. |
| 2026-08-17 | Created, with [`loc.md`](loc.md), by applying `../DOCGEN.INSTRUCTIONS.md` to `loc.s3db`. Discovery probe run against the live file; all inserts, updates, constraint behaviours and the §11 wrapper verified on copies. Database is schema-only: 6 tables, 0 rows. Two family invariants recorded as broken — ids seeded at **10000** (first id 10001), not 1000; and the file has **no timestamp column of any kind**, so the "touch `modification_time`" rule cannot be applied. GUID format established from `empact` `uuidimp.cpp:33,178`. No `type` code value established — all three domains recorded as unknown. |
<footer class="copyright" />
