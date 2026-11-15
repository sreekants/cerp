# `iot.s3db` — Operating Instructions

Step-by-step procedures for writing to `iot.s3db`. Written for a Claude agent working over
MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`iot.md`](iot.md) is the schema specification — column meanings,
code values, general write rules. This file is the *procedure*. When the two disagree,
`iot.md` is authoritative on **what the data means**; this file is authoritative on **how to
perform the operation**.

> ### ⚠ Establish the target before anything else
>
> **The registered `iot` datasource is a remote PostgreSQL database, not this file**
> (`iot.md` §9.1). `config/datasources.xml` maps `iot` to
> `DRIVER={PostgreSQL};…;server=52.77.84.95;database=agri_eam;`, and
> `CDeviceConfig::CreateRecordSet()` (`DeviceConfig.cpp:51`) opens it by name. Every device
> registration and manifest write the application performs goes **there**.
>
> So a write to `iot.s3db` changes nothing the running system reads. **Ask the user which
> store they mean before you write anything.** If they mean the live one, these procedures
> describe the right shape but the wrong connection, and PostgreSQL differs from SQLite on
> autoincrement, quoting and type affinity — do not run them there unmodified.
>
> Three further things to know:
>
> - **GUIDs must be normalised** to uppercase, hyphen-less form, or nothing will join (§3).
> - **`devices.guid` is `UNIQUE`** — the only enforced constraint in this file, and one of
>   only three `guid` uniqueness constraints in the whole directory (the others are
>   `loc.sites.guid` and `loc.subdivisions.guid`).
> - `manifests.type` is the one **established** code domain (§4); everything else is
>   unknown.
>
> All 6 tables are empty; every procedure below was verified against a *copy*.

---

## 1. Environment

`sqlite3` CLI 3.45.1 is on `PATH`. Use it for reads and simple literal writes:

```bash
sqlite3 -readonly iot.s3db "SELECT id, guid, name FROM devices ORDER BY id;"
```

For anything inserting **user- or file-supplied text** — a manifest body, a `configuration`
blob, a setting value — use Python's bundled driver with **bound parameters**.
`manifests.body` and the four `configuration` columns are VARCHAR(4096) of JSON, which is
full of quotes, braces and newlines.

```python
sqlite3.connect('file:iot.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('iot.s3db')                          # writes only
```

**Never build SQL by string concatenation.** The application itself does exactly that on the
device-GUID paths (`iot.md` §9.6); do not copy the pattern.

---

## 2. The id rule

All six tables are `AUTOINCREMENT`, so **omit `id`** and read it back with
`last_insert_rowid()` (Python: `cur.lastrowid`).

| Tables | First id |
|---|---|
| `devices`, `manifests`, `ports`, `sensors`, `sentinels` | **10001** — sequence seeded at 10000 |
| **`settings`** | **1** — no sequence row |

*Both verified.* This is the `am.s3db` convention, including its quirk: exactly as
`am.tools` starts at 1 among 10001-seeded siblings (`am.md` §9.7), `settings` does here.
Nothing breaks; just never assume a settings id and a device id are from the same range.

Six databases in this directory, six different id origins — `im`/`scm` from 1001, `crm`
mostly explicit, `cfm`/`dms` from 1 with resumption, `pm` split, `am`/`iot` from 10001 with
one exception each. **Always check `sqlite_sequence` first.**

---

## 3. The GUID rule

`devices.guid` is the schema's identity column and the join key `manifests` uses. Two things
must hold, and only the first is enforced.

### 3.1 Normalise before writing — always

`CDeviceConfig::NormalizeUUID()` (`DeviceConfig.cpp:202`) accepts a UUID in either form and
stores it **uppercase with the hyphens removed**:

```python
def normalize_guid(s):
    """Match DeviceConfig.cpp:202 - accept either form, store UPPER and hyphen-less."""
    return s.strip().replace('-', '').upper()
```

A hyphenated or lower-case value written directly will not match anything the application
stores, and `manifests.device_guid` is an **exact, case-sensitive string join** — the
mismatch is silent, not an error. The format check in `iot.md` §7 finds violations and must
return no rows.

### 3.2 Uniqueness is enforced on devices, and not on sensors

`devices.guid` carries a `UNIQUE` constraint — *verified:* a duplicate insert fails with
`UNIQUE constraint failed: devices.guid`. Rely on it.

`sensors.guid` has only a plain index — *verified:* two sensors with the same guid insert
successfully. **Check for duplicates yourself** before writing one:

```sql
SELECT id, name FROM sensors WHERE guid = :guid;   -- must return nothing
```

`ports.guid` has neither an index nor a constraint.

---

## 4. Collect the inputs

### Required — ask if not supplied

| Procedure | Required inputs |
|---|---|
| Device (§6) | `guid` (normalised, §3), `name` |
| Manifest (§7) | the device's `guid`, `type` (§4 below), `body` |
| Sensor (§8) | `guid`, `name` |
| Port (§8) | `device_id`, `sensor_id` |
| Sentinel (§9) | `device_id` |
| Setting (§9) | `device_id`, `name`, `value` |

Nothing is NOT NULL, so SQLite will accept an almost-empty row in every one of these. The
requirements above are the writer's responsibility, not the schema's.

**There is no owner column anywhere in this database** (`iot.md` §9.5). If the user expects
to record who is responsible for a device, the schema has nowhere to put it — say so.

### The one established code domain

`manifests.type` — `FIRMWARE_FILE_TYPE`, from
`$CERES_DIR/platform/code/cos/include/kernl/ktypes.h:185`:

| Code | File | Reachable via `CDeviceConfig`? |
|---|---|---|
| `1` | `os.json` | yes |
| `2` | `hardware.json` | yes |
| `3` | `software.json` | yes |
| `4` | `security.json` | yes |
| `5` | `network.json` | yes |
| `6` | `.device` (identity) | **no** — not in `GetManifestMap()` |
| `7` | `data.json` | yes |
| `8` | `.keys` (secure keys) | **no** — not in `GetManifestMap()` |

**Prefer 1–5 and 7.** Codes 6 and 8 are defined in the enum but absent from
`GetManifestMap()` (`DeviceConfig.cpp:69`), so a row carrying either can be written by hand
but **cannot be read back by the application** — `GetManifestType()` returns `0xFFFFFFFF`
for their names. Writing one is a decision; confirm it and record why.

### Fixed at insert — never take these from the user

| Column | Value |
|---|---|
| `id` | **omitted** — AUTOINCREMENT (§2) |
| `creation_time` | now, via `strftime('%Y-%m-%d %H:%M:%S','now','localtime')` |
| `devices.last_update_time` | same as `creation_time` at insert; **updated on every change** |
| `manifests.signature` | **computed** from `body` — never supplied (§7) |
| unset integer references | `0` (provisional — `iot.md` §4) |

`sentinels` and `settings` have **no timestamp columns at all**, and only `devices` has a
`last_update_time` — so changes to a sensor, port, sentinel or setting leave no trace
(`iot.md` §9.5).

---

## 5. Pre-flight checks

Run all of these before opening the write transaction. Only the first is enforced by the
database.

1. **GUID is normalised and unique** (§3). For a device the `UNIQUE` constraint will catch a
   duplicate; for a sensor you must check yourself.
2. **Parent exists** — `SELECT 1 FROM devices WHERE id = :device_id` before a sentinel,
   setting or port; `SELECT 1 FROM sensors WHERE id = :sensor_id` before a port;
   `SELECT 1 FROM devices WHERE guid = :device_guid` before a manifest.
3. **Manifest is unique per (`device_guid`, `type`).** Nothing enforces it and the
   application's read path selects without a `LIMIT`, so a duplicate silently returns
   whichever row comes first:
   ```sql
   SELECT id FROM manifests WHERE device_guid = :device_guid AND type = :type;
   ```
   Found ⇒ **update that row**, do not insert a second (§7).
4. **STOP if an unknown code value is needed.** `device_type`, `sensor_type`,
   `sentinel_type`, `port_type`, `parameter_type` and `flags` have **no established domain**
   (`iot.md` §3.3). Ask which integer; record it in `iot.md` §3 in the same change. Never
   invent one.
5. **Do not write a port's `parameter_type` speculatively.** It is what says whether the
   port carries °C, kPa or m³/h; a reading stored against an undefined quantity cannot be
   interpreted afterwards (`iot.md` §3.3). Leave it `0` and say so, or get the vocabulary
   first.
6. **`settings.type` is a free string, not a code** — agree a convention (`int`, `string`,
   `bool`, …) before the first setting, and record it in `iot.md` §2.6.
7. **Length limits.** `VARCHAR(n)` is not enforced by SQLite, so check in code:
   `devices.guid` **40** · `devices.name`/`chip_id`/`serial_number` 128 ·
   `sensors.guid` 128 · `ports.guid` **64** · `manifests.device_guid` **40** ·
   `manifests.signature` 64 · `manifests.body` **4096** · every `configuration` **4096** ·
   `settings.name` 64 · `settings.type` 32 · `settings.value` 4096.
   A normalised UUID is 32 characters, so `devices.guid` has room; **`manifests.body` at
   4096 is a real constraint on a firmware file** — check the JSON fits before writing.
8. **Duplicate scan — warn, do not block.** For **prefix** matching use
   `substr(col,1,n) = :prefix`, never `LIKE :prefix || '%'` — in SQLite `LIKE`, `_` matches
   any single character, which has already caused silently skipped records during a real
   import in this repo. Serial numbers and chip ids are full of hyphens and underscores:
   ```sql
   SELECT id, guid, name FROM devices WHERE substr(serial_number,1,:n) = :prefix;
   ```

---

## 6. Procedure — register a device

Mirrors `CDeviceConfig::RegisterDevice` (`DeviceConfig.cpp:255-267`), which writes exactly
`creation_time`, `last_update_time`, `guid`, `name`, `serial_number` and `chip_id`.

```sql
BEGIN IMMEDIATE;

INSERT INTO devices (
  guid, name, chip_id, serial_number, device_type,
  asset_id, site_id, geo_location_id, product_id,
  creation_time, last_update_time, configuration
) VALUES (
  :guid, :name, :chip_id, :serial_number, :device_type,
  :asset_id, :site_id, :geo_location_id, :product_id,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :configuration
);

COMMIT;
```

`:guid` must already be normalised (§3.1) — do it in code before binding, not in SQL.

The four cross-module ids all point at empty tables in other files and cannot be validated
from here (`iot.md` §5): `asset_id` → `am.s3db` `assets`, `site_id` → `loc.s3db` `sites`,
`geo_location_id` → `loc.s3db` `locations`, `product_id` → `scm.s3db` `products`.

Updating a device — **always touch `last_update_time`**, the only modification column in the
database:

```sql
UPDATE devices
SET name = :name,
    configuration = :configuration,
    last_update_time = strftime('%Y-%m-%d %H:%M:%S','now','localtime')
WHERE id = :id;
```

---

## 7. Procedure — write a firmware manifest

The one procedure with an established code domain and a computed column.

**`signature` is the MD5 of `body`** (`DeviceConfig.cpp:546`). Compute it; never accept it
from the caller. Nothing in the tree verifies it (`iot.md` §9.2), so a stale value is
invisible — which is precisely why it must be recomputed on every body change.

Insert-or-update on the (`device_guid`, `type`) key, matching `SetManifest`:

```sql
-- 1. does a row already exist for this device and type?
SELECT id FROM manifests WHERE device_guid = :device_guid AND type = :type;
```

```sql
-- 2a. no row: insert
INSERT INTO manifests (device_guid, type, body, signature)
VALUES (:device_guid, :type, :body, :signature);
```

```sql
-- 2b. row exists: update it in place, never insert a second
UPDATE manifests
SET body = :body, signature = :signature
WHERE device_guid = :device_guid AND type = :type;
```

In Python the signature is one line:

```python
import hashlib
signature = hashlib.md5(body.encode('utf-8')).hexdigest()
```

MD5 is what the application writes, so matching it is required for interoperability — but be
clear with the user that it is a **checksum, not a security control**: nothing compares it
against the body, and anyone who can edit `body` can edit `signature` (`iot.md` §9.2). Do
not describe it as a signature when reporting to them.

**Check the body fits in VARCHAR(4096) before writing** (§5 rule 7).

---

## 8. Procedure — add a sensor and wire it to a device

A sensor is **not owned by a device** — the link runs through `ports` (`iot.md` §2.3). Two
inserts, one transaction.

```sql
BEGIN IMMEDIATE;

-- 1. the sensor. guid uniqueness is NOT enforced here - check first (section 3.2)
INSERT INTO sensors (
  guid, name, serial_number, sensor_type, asset_id, product_id,
  creation_time, configuration
) VALUES (
  :guid, :name, :serial_number, :sensor_type, :asset_id, :product_id,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :configuration
);

-- 2. the wiring, :sensor_id from step 1
INSERT INTO ports (
  guid, name, device_id, sensor_id, port_type, parameter_type,
  serial_number, product_id, creation_time, configuration
) VALUES (
  :port_guid, :port_name, :device_id, :sensor_id, :port_type, :parameter_type,
  :port_serial, :product_id,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :configuration
);

COMMIT;
```

`sensors.asset_id` is independent of the device's — a sensor can be its own asset in
`am.s3db` (`iot.md` §2.3).

`port_type` and `parameter_type` have **no known values** — §5 rules 4 and 5 apply before
you pass anything but `0`.

Note the index is `(device_id, sensor_id)`, so "ports of a device" is fast but **"which
devices is this sensor wired to" is a full scan** (`iot.md` §9.4).

---

## 9. Procedure — sentinels and settings

```sql
-- mark a device as a Ceres sentinel. One row per device.
INSERT INTO sentinels (device_id, sentinel_type, flags, configuration)
VALUES (:device_id, :sentinel_type, :flags, :configuration);
```

```sql
-- a per-device setting. type is a free string, not a code (section 5 rule 6)
INSERT INTO settings (device_id, name, type, value)
VALUES (:device_id, :name, :type, :value);
```

Neither table has a timestamp or an index (`iot.md` §9.4, §9.5), so:

- reading one device's settings scans the table;
- changes to either leave no trace at all;
- nothing stops two `sentinels` rows for the same device — check first if one row per device
  is intended:
  ```sql
  SELECT id FROM sentinels WHERE device_id = :device_id;
  ```

`sentinel_type` and `flags` have **no known values**; `flags` reads as a bitmask and is not
confirmed as one.

---

## 10. Runnable wrapper

Verified working against a copy of `iot.s3db`. It normalises GUIDs, enforces the checks the
schema does not, and computes the manifest signature.

```python
#!/usr/bin/env python3
"""Insert helper for iot.s3db.  No top-level side effects - safe to import."""
import sqlite3, sys, hashlib

DB = 'iot.s3db'

# manifests.type - ktypes.h:185.  6 and 8 exist but are unreachable via CDeviceConfig.
MANIFEST_TYPES = {1: 'os.json', 2: 'hardware.json', 3: 'software.json',
                  4: 'security.json', 5: 'network.json', 6: '.device',
                  7: 'data.json', 8: '.keys'}
REACHABLE_TYPES = (1, 2, 3, 4, 5, 7)
MAXLEN = {('devices','guid'):40, ('devices','name'):128, ('devices','chip_id'):128,
          ('devices','serial_number'):128, ('sensors','guid'):128, ('ports','guid'):64,
          ('manifests','device_guid'):40, ('manifests','signature'):64,
          ('manifests','body'):4096, ('settings','name'):64, ('settings','type'):32,
          ('settings','value'):4096}

def normalize_guid(s):
    """Match CDeviceConfig::NormalizeUUID - DeviceConfig.cpp:202."""
    return s.strip().replace('-', '').upper()

def insert(cur, table, row, parents=()):
    # Only devices.guid and manifests.device_guid carry the UUID format rule
    # (section 3.1).  sensors.guid and ports.guid have no defined format - leave them alone.
    if table == 'devices' and row.get('guid'):
        row['guid'] = normalize_guid(row['guid'])
    if table == 'manifests' and row.get('device_guid'):
        row['device_guid'] = normalize_guid(row['device_guid'])
    for (t, c), n in MAXLEN.items():
        if t == table and row.get(c) is not None and len(str(row[c])) > n:
            raise ValueError("%s.%s is %d chars, max %d" % (t, c, len(str(row[c])), n))
    for ptable, pcol, pval in parents:
        if pval and not cur.execute(
                "SELECT 1 FROM %s WHERE %s=?" % (ptable, pcol), (pval,)).fetchone():
            raise ValueError("no such %s.%s: %s" % (ptable, pcol, pval))
    if table == 'sensors' and row.get('guid'):
        if cur.execute("SELECT 1 FROM sensors WHERE guid=?", (row['guid'],)).fetchone():
            raise ValueError("duplicate sensors.guid %s - not enforced by the schema, "
                             "check is ours (iot.md section 9.3)" % row['guid'])
    if table == 'sentinels' and row.get('device_id'):
        if cur.execute("SELECT 1 FROM sentinels WHERE device_id=?",
                       (row['device_id'],)).fetchone():
            raise ValueError("device %s already has a sentinels row" % row['device_id'])

    cols = list(row)
    cur.execute("INSERT INTO %s (%s) VALUES (%s)" % (
        table, ','.join(cols), ','.join(':' + c for c in cols)), row)
    return cur.lastrowid          # every table is AUTOINCREMENT (section 2)

def put_manifest(cur, device_guid, mtype, body):
    """Insert-or-update on (device_guid, type), recomputing the MD5 (section 7)."""
    guid = normalize_guid(device_guid)
    if mtype not in MANIFEST_TYPES:
        raise ValueError("manifests.type %s is not in FIRMWARE_FILE_TYPE" % mtype)
    if mtype not in REACHABLE_TYPES:
        raise ValueError("manifests.type %s (%s) is not in GetManifestMap() and cannot be "
                         "read back by CDeviceConfig - confirm before writing"
                         % (mtype, MANIFEST_TYPES[mtype]))
    if len(body) > 4096:
        raise ValueError("manifest body is %d chars, max 4096" % len(body))
    if not cur.execute("SELECT 1 FROM devices WHERE guid=?", (guid,)).fetchone():
        raise ValueError("no device with guid %s" % guid)
    sig = hashlib.md5(body.encode('utf-8')).hexdigest()   # matches DeviceConfig.cpp:546
    row = cur.execute("SELECT id FROM manifests WHERE device_guid=? AND type=?",
                      (guid, mtype)).fetchone()
    if row:
        cur.execute("UPDATE manifests SET body=?, signature=? WHERE id=?",
                    (body, sig, row[0]))
        return row[0]
    cur.execute("INSERT INTO manifests (device_guid,type,body,signature) VALUES (?,?,?,?)",
                (guid, mtype, body, sig))
    return cur.lastrowid

def main():
    now = "strftime('%Y-%m-%d %H:%M:%S','now','localtime')"
    c = sqlite3.connect(DB); c.isolation_level = None
    cur = c.cursor(); cur.execute("BEGIN IMMEDIATE")
    try:
        guid = normalize_guid('a1b2c3d4-e5f6-0718-2930-415263748596')
        dev = insert(cur, 'devices', dict(
            guid=guid, name='Gateway 1', chip_id='ESP32-0001',
            serial_number='SN-D-0001', device_type=0,
            asset_id=0, site_id=0, geo_location_id=0, product_id=0,
            configuration='{}'))
        cur.execute("UPDATE devices SET creation_time=%s, last_update_time=%s "
                    "WHERE id=?" % (now, now), (dev,))
        sen = insert(cur, 'sensors', dict(
            guid='S-0001', name='Flow sensor', serial_number='SN-S-0001',
            sensor_type=0, asset_id=0, product_id=0, configuration='{}'))
        cur.execute("UPDATE sensors SET creation_time=%s WHERE id=?" % now, (sen,))
        prt = insert(cur, 'ports', dict(
            guid='P-0001', name='Port A', device_id=dev, sensor_id=sen,
            port_type=0, parameter_type=0,        # ASK - iot.md section 3.3
            serial_number='SN-P-0001', product_id=0, configuration='{}'),
            parents=[('devices','id',dev), ('sensors','id',sen)])
        cur.execute("UPDATE ports SET creation_time=%s WHERE id=?" % now, (prt,))
        insert(cur, 'sentinels', dict(
            device_id=dev, sentinel_type=0, flags=0, configuration='{}'),
            parents=[('devices','id',dev)])
        insert(cur, 'settings', dict(
            device_id=dev, name='sample_rate', type='int', value='60'),
            parents=[('devices','id',dev)])
        man = put_manifest(cur, guid, 1, '{"os":"ceres","version":"1.0"}')
        cur.execute("COMMIT")
    except Exception as e:
        cur.execute("ROLLBACK")
        print("ROLLBACK - nothing written: %s" % e, file=sys.stderr)
        raise
    print("device %d guid %s, sensor %d, port %d, manifest %d" % (dev, guid, sen, prt, man))

if __name__ == "__main__":      # never give this file top-level side effects
    main()
```

The `device_type=0`, `sensor_type=0`, `port_type=0`, `parameter_type=0`, `sentinel_type=0`
and `flags=0` values are **placeholders for the example only** — not established codes
(`iot.md` §3.3). `manifests.type = 1` **is** established. Ask before using the others for
real.

The `if __name__ == "__main__":` guard is mandatory, not stylistic. An unguarded import
script in this repo was once `import`ed to "dry run" it and re-executed its writes and its
backup copy for real, destroying the only pre-change snapshot.

---

## 11. Verify and report

Read back on a **fresh** connection:

```sql
SELECT d.id, d.guid, d.name, d.chip_id, d.creation_time, d.last_update_time,
       (SELECT COUNT(*) FROM ports     p WHERE p.device_id   = d.id)   AS ports,
       (SELECT COUNT(*) FROM settings  s WHERE s.device_id   = d.id)   AS settings,
       (SELECT COUNT(*) FROM sentinels n WHERE n.device_id   = d.id)   AS sentinel_rows,
       (SELECT COUNT(*) FROM manifests m WHERE m.device_guid = d.guid) AS manifests
FROM devices d WHERE d.id = :new_id;
```

Confirm, every time:

- the id is **≥ 10001** on the five seeded tables (`settings` legitimately starts at 1);
- `guid` is uppercase and hyphen-less — the format query in `iot.md` §7 must return **no
  rows**;
- the manifest count is non-zero if manifests were meant to be written; a zero means the
  `device_guid` did not match and the rows are orphaned;
- `signature` equals the MD5 of `body` for every row you touched;
- no (`device_guid`, `type`) pair is duplicated, and no `manifests.type` is outside
  1–5, 7 unless deliberately chosen;
- `creation_time` and `last_update_time` are equal at insert, in `YYYY-MM-DD HH:MM:SS` form;
- the integrity sweep in `iot.md` §7 still returns all zeros.

Then report the **new id**, the GUID, the name, and which manifests were written.

---

## 12. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the valid options are. |
| `UNIQUE constraint failed: devices.guid` | A device with that GUID exists. **Update it**, do not force a second — this is the constraint working (§3.2). |
| Duplicate `sensors.guid` | Not caught by the schema (`iot.md` §9.3). The wrapper's check is the only guard; if one slipped through, decide with the user which row is canonical. |
| Manifest rows do not join to any device | The GUID was not normalised (§3.1). Fix with `UPDATE manifests SET device_guid = upper(replace(device_guid,'-',''))` and re-run the §7 sweep. |
| Two rows for one (`device_guid`, `type`) | The application reads without a `LIMIT` and takes whichever comes first. Delete the stale one in a transaction, then recompute the survivor's signature. |
| An unknown code value is needed | Stop. Ask which integer. Record it in `iot.md` §3 in the same change. |
| `manifests.body` exceeds 4096 | The column cannot hold it. Do not truncate a firmware manifest — raise it with the user; the fix is a schema change. |
| `database is locked` | Another writer holds it. Wait and retry once; do not delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. A gap in the autoincrement sequence is normal and harmless. |
| Inserted the wrong values | **`UPDATE`, never delete-and-reinsert.** Set `devices.last_update_time`; on every other table the edit leaves no trace (`iot.md` §9.5), so tell the user. |
| A device must be removed | Deleting it **orphans `sentinels`, `settings` and `ports`** — the application's own delete path has this bug (`iot.md` §9.5), so do not copy it. Delete all five tables' rows in one transaction: `ports`, `settings`, `sentinels`, `manifests` (by guid), then `devices`. |
| The write was meant for the live system | It did not reach it. `iot.s3db` is not the registered datasource (banner, `iot.md` §9.1) — say so plainly and agree the real target before retrying. |

**Back up before any bulk or unusual write:**
`cp iot.s3db iot.s3db.$(date +%Y%m%d%H%M%S).bak` — timestamped, so a second run cannot
overwrite the only good snapshot.

---

## 13. Maintaining this file

- **Settle which store is authoritative** (banner, `iot.md` §9.1). If `iot.s3db` is meant to
  become the live datasource, `config/datasources.xml` needs changing; if the PostgreSQL
  server is authoritative, this file needs a note saying it is a reference schema only, and
  the remote schema should be diffed against it. Either way the plaintext credential in that
  config file should be raised separately.
- **The `parameter_type` vocabulary is the highest-value gap** (`iot.md` §3.3). Until it
  exists, a port's readings have no defined quantity, and no measurement written against it
  can be interpreted later.
- When any **code value's meaning is learned** — `device_type`, `sensor_type`,
  `sentinel_type`, `port_type`, `flags` — record it in `iot.md` §3. There is no `TYPE_*`
  table in this database, so that section is the only possible home for it.
- **Agree the `configuration` format** for `devices`, `sensors`, `ports` and `sentinels`
  (`iot.md` §6). JSON is the obvious guess given `manifests.body`, and it is only a guess;
  4096 characters of undocumented format is hard to migrate later.
- **If manifest verification is ever implemented**, revisit §7 and `iot.md` §9.2 — the
  stored MD5 is currently written and never read, and would need replacing with a keyed MAC
  to be worth anything.
- When a **new procedure** is worked out (device provisioning from a manifest bundle, a
  fleet import, decommissioning), add it as a numbered section in the same shape: inputs →
  pre-flight → transaction → verification.
- When a **step turns out to be wrong**, correct it in place rather than appending a caveat —
  this file is meant to be followed literally.
- **Verify before documenting.** Test on a copy (`cp iot.s3db /tmp/test.s3db`), never on the
  live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-08-17 | Created from [`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against a schema-only `iot.s3db` (6 tables, 0 rows). Procedures §6–§9 and the §10 wrapper verified on a copy. **Established `manifests.type`** (FIRMWARE_FILE_TYPE 1–8, only 1–5 and 7 reachable) from `ktypes.h:185` and `DeviceConfig.cpp:69`, and the **GUID format** (uppercase, hyphen-less) from `DeviceConfig.cpp:202`. Confirmed by execution that `devices.guid` is `UNIQUE` and `sensors.guid` is not, and that `settings` ids start at 1 while the other five start at 10001. Recorded that the registered `iot` datasource is a **remote PostgreSQL database, not this file** (`iot.md` §9.1), and that `manifests.signature` is an MD5 written but never read (§9.2). All other code domains remain unknown. |
<footer class="copyright" />
