# `im.s3db` — Operating Instructions: Inserting a Ticket

Step-by-step procedure for adding a new ticket to `im.s3db`. Written for a Claude agent
working over MCP, and readable by a human doing it by hand.

**Companion document:** [`im.md`](im.md) is the schema specification — column meanings,
code values, and the general write rules. This file is the *procedure*. When the two
disagree, `im.md` is authoritative on **what the data means**; this file is
authoritative on **how to perform the operation**.

**This file is maintained as procedures are established.** See §9.

---

## 1. Environment

The `sqlite3` CLI (3.45.1) is installed and on `PATH` as of 2026-08-16 — use it directly
for ad-hoc queries and one-off statements:

```bash
sqlite3 im.s3db "SELECT id, short_name, status FROM tickets WHERE id = 1224;"
```

For anything that inserts or updates **user-supplied or file-derived text** (a
description, a title pulled from a report), prefer Python's bundled driver
(`import sqlite3`) over building CLI strings — bound parameters avoid quoting problems
with the apostrophes, backticks and newlines that show up in real ticket text. The CLI
is fine for read queries and for simple, fully-literal `UPDATE`s (e.g. a bare status
change by id).

If an MCP SQLite server is connected, use that instead and skip both — the SQL in §5 is
unchanged either way. Only the transport differs.

Open read-only whenever you are just looking:

```bash
sqlite3 -readonly im.s3db "SELECT ..."
```
```python
sqlite3.connect('file:im.s3db?mode=ro', uri=True)
```

Use a writable connection only for the insert transaction itself.

---

## 2. Collect the inputs

### Required — ask if not supplied

| Input | Column | Rule |
|---|---|---|
| Title | `short_name` | ≤ 80 characters. One line. |
| Type | `type` | One of `im.md` §3.2: 100 Defect, 200 Feature Requirement, 250 Feature Request, 300 Nice to Have, 350 Cosmetic, 400 Incident, 500 Service Request, 600 Problem. |
| Product | `released_product_id` | Must exist in `released_products`. |
| Reporter | `entered_by_id` + `entered_by` | Numeric user id **and** exact display name. |

### Optional — use the default if not supplied

| Input | Column | Default | Notes |
|---|---|---|---|
| Body | `description` | `NULL` | Wiki markup, see `im.md` §6. |
| Component | `product_component_id` | `0` | Must belong to the chosen product. |
| Assignee | `owner_id` + `owner` | same as reporter | Both, or neither. |
| Priority | `priority` | `5` | Medium. Scale `9` Critical, `7` High, `5` Medium, `1` Low (`im.md` §3.3). |
| Repro steps | `steps_to_reproduce` | `NULL` | |
| Environment | `config_info` | `NULL` | |
| Workaround | `workaround` | `NULL` | |
| Due date | `due_date` | `NULL` | `YYYY-MM-DD HH:MM:SS`. |
| Customer account | `account_id` | `0` | A `crm.accounts.id` that exists and is not deleted (`status <> -1`). |
| Umbrella parent | — | none | A `tickets.id`; creates a `ticket_links` row in step 6. |

### Always fixed at insert — never take these from the user

| Column | Value | Why |
|---|---|---|
| `status` | `1000` | New tickets are Open (New, for the service types; `im.md` §3.1). |
| `severity` | `100` | Error or Fault. Allowed: `100`, `200` No Work Around, `300` Work Around (`im.md` §3.4). |
| `reproducible` | `100` | Only value in use; domain unknown. |
| `creation_time` | now | |
| `modification_time` | now | Same value as `creation_time` at insert. |
| `release_id`, `test_config_id`, `case_id`, `asset_id`, `work_order_id` | `0` | `0` means "not set" in this database — never NULL. |
| `id` | *omitted* | AUTOINCREMENT assigns it. Next value is 1015. |

If the user asks for a `type` not in `im.md` §3.2, or a `severity` or `reproducible` not in
§3.4 / §3.5, **stop and ask which integer to use** — the code tables are single-valued in the data and
guessing corrupts the taxonomy. Once they answer, record it in `im.md` §3 in the same
change.

---

## 3. Resolve the product and component

Show the user the options rather than guessing at a name:

```sql
SELECT id, name FROM released_products ORDER BY id;
SELECT id, name FROM product_components WHERE released_product_id = :product ORDER BY name;
```

Products 1001 (BlueGrid - WaterDesk), 1005 (Nyun- Data Platrorm) and 1006
(Nyun - Webdesk) have **no components** — their tickets use `product_component_id = 0`.

Component names repeat across products (`platform` is both 1003 and 1012), so always
resolve a component name *within* the chosen product, never globally.

---

## 4. Pre-flight checks

Run all of these before opening the write transaction. Nothing in the database enforces
them.

1. **Product exists** — `SELECT 1 FROM released_products WHERE id = :product`.
2. **Component is valid and belongs to that product** — if `product_component_id <> 0`,
   `SELECT released_product_id FROM product_components WHERE id = :component` must
   return exactly `:product`.
3. **Reporter/assignee name matches the id.** User ids live outside this file
   (`im.md` §5); the only two seen so far are 112 Sreekant Sreedharan and
   192 Melih Akdag. If the id is new, confirm both id and spelling with the user.
   Cross-check an existing id:
   ```sql
   SELECT DISTINCT owner_id, owner FROM tickets
   UNION SELECT DISTINCT entered_by_id, entered_by FROM tickets;
   ```
4. **Duplicate scan** — warn, do not block:
   ```sql
   SELECT id, short_name, status FROM tickets
   WHERE released_product_id = :product AND status <> 5000
     AND lower(short_name) LIKE '%' || lower(:keyword) || '%';
   ```
5. **Title length** ≤ 80. Truncating silently loses meaning — if it is too long, ask for
   a shorter title and put the full text in `description`.
6. **Umbrella parent exists**, if one was given, and is not the ticket being created.

---

## 5. Insert

One transaction. `BEGIN IMMEDIATE` takes the write lock up front so a concurrent writer
cannot wedge the operation halfway.

```sql
BEGIN IMMEDIATE;

INSERT INTO tickets (
  short_name, description, creation_time, modification_time,
  status, type, priority, severity, reproducible,
  released_product_id, product_component_id,
  owner_id, owner, entered_by_id, entered_by,
  release_id, test_config_id, case_id, account_id, asset_id, work_order_id
) VALUES (
  :short_name, :description,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  1000, 100, :priority, 100, 100,
  :released_product_id, :product_component_id,
  :owner_id, :owner, :entered_by_id, :entered_by,
  0, 0, 0, 0, 0, 0
);

COMMIT;
```

Let SQLite generate both timestamps with `strftime(...,'localtime')` — do not pass a
clock value in from outside, so the two fields cannot disagree.

Add any optional text columns (`steps_to_reproduce`, `config_info`, `workaround`,
`due_date`, `attached_file`, `release_notes`, `map_url`) to the column list as needed;
omitted columns default to NULL, which is correct for all of them.

**Always bind parameters.** Never build the SQL by string concatenation — descriptions
contain quotes, newlines, and raw HTML.

### Runnable wrapper

Verified working against a copy of the live file.

```python
import sqlite3, sys

DB = 'im.s3db'

t = dict(
    short_name           = "...",     # required, <= 80 chars
    description          = None,      # or a string
    released_product_id  = 0,         # required
    product_component_id = 0,         # 0 = none
    owner_id             = 0, owner      = "",
    entered_by_id        = 0, entered_by = "",
    priority             = 5,
)

c = sqlite3.connect(DB)
c.isolation_level = None            # manual transaction control
cur = c.cursor()
cur.execute("BEGIN IMMEDIATE")
try:
    if not cur.execute("SELECT 1 FROM released_products WHERE id=?",
                       (t['released_product_id'],)).fetchone():
        raise ValueError("no such released_product: %s" % t['released_product_id'])

    if t['product_component_id']:
        row = cur.execute("SELECT released_product_id FROM product_components WHERE id=?",
                          (t['product_component_id'],)).fetchone()
        if not row:
            raise ValueError("no such component: %s" % t['product_component_id'])
        if row[0] != t['released_product_id']:
            raise ValueError("component %s belongs to product %s, not %s"
                             % (t['product_component_id'], row[0], t['released_product_id']))

    if len(t['short_name']) > 80:
        raise ValueError("short_name is %d chars, max 80" % len(t['short_name']))

    cur.execute("""
INSERT INTO tickets (
  short_name, description, creation_time, modification_time,
  status, type, priority, severity, reproducible,
  released_product_id, product_component_id,
  owner_id, owner, entered_by_id, entered_by,
  release_id, test_config_id, case_id, account_id, asset_id, work_order_id
) VALUES (
  :short_name, :description,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  1000, 100, :priority, 100, 100,
  :released_product_id, :product_component_id,
  :owner_id, :owner, :entered_by_id, :entered_by,
  0, 0, 0, 0, 0, 0
)""", t)

    new_id = cur.lastrowid
    cur.execute("COMMIT")
except Exception as e:
    cur.execute("ROLLBACK")
    print("ROLLBACK — nothing written: %s" % e, file=sys.stderr)
    raise

print("created ticket %d" % new_id)
```

`cur.lastrowid` (SQL: `last_insert_rowid()`) is the new ticket number. Capture it before
`COMMIT` and report it to the user.

---

## 6. Optional follow-ups

Same transaction as the insert if they are part of the same request; a separate
transaction is fine if added later.

**Attach to an umbrella ticket** (`:parent` contains the new ticket). The guard makes it
idempotent — a second run inserts nothing:

```sql
INSERT INTO ticket_links (link_type, linked_from, linked_to)
SELECT 1, :parent, :new_id
WHERE NOT EXISTS (
  SELECT 1 FROM ticket_links
  WHERE linked_from = :parent AND linked_to = :new_id AND link_type = 1
);
```

Direction is not symmetric: `linked_from` is the parent, `linked_to` is the child
(`im.md` §2.5). Known umbrellas: 1002 (Rio Demo Release), 1004 (Digital Twin).

**Add an opening comment.** `ticket_comments` is empty — the first insert gets id 1001.
Store a full timestamp despite the column's `TIME` declaration, and set `source` to
identify the writer (e.g. `claude-mcp`):

```sql
INSERT INTO ticket_comments (ticket_id, creation_time, owner_id, owner, body, source)
VALUES (:new_id, strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
        :owner_id, :owner, :body, 'claude-mcp');
```

**Subscribers**, if requested — one row per address:

```sql
INSERT INTO ticket_subscribers (ticket_id, email) VALUES (:new_id, :email);
```

---

## 7. Verify and report

Read the row back on a fresh connection:

```sql
SELECT t.id, t.short_name, t.status, t.priority,
       p.name AS product, c.name AS component,
       t.owner, t.entered_by, t.creation_time
FROM tickets t
LEFT JOIN released_products  p ON p.id = t.released_product_id
LEFT JOIN product_components c ON c.id = t.product_component_id
WHERE t.id = :new_id;
```

Confirm: `status = 1000`; `creation_time = modification_time`; the product joined and,
if a component was set, the component resolved (a NULL `component` for a non-zero
`product_component_id` means a bad id got through).

Then tell the user the **ticket number**, title, product/component, assignee, and any
link created. Report the number plainly — it is what they will use to refer to the
ticket.

---

## 8. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the valid options are. |
| `database is locked` | Another writer holds the lock. Wait and retry once; do not delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. The autoincrement counter may still advance — a gap in ticket numbers is normal and harmless. |
| Inserted the wrong values | Prefer `UPDATE` (and set `modification_time`) over delete-and-reinsert; deleting burns the ticket number permanently. |
| Ticket created in error | Set `status = 5000` (Closed). Delete only if the user explicitly asks, and then remove its `ticket_links` rows in **both** directions plus any comments, subscribers, and expenses in the same transaction. |

**Back up before any bulk or unusual write:** `cp im.s3db im.s3db.bak`. A single ticket
insert does not need one.

---

## 10. Bulk-Importing Tickets from Source-Tree Bug Reports

Procedure used on 2026-08-16 to import 212 markdown bug reports from the sub-folders of
this directory (`empact/`, `ceres/`, `cortex/`) as tickets, one ticket per report. Follow
this for any future import of the same shape — a folder tree of one-report-per-file
markdown, each report belonging to a known product/component.

### 10.1 Folder → product/component mapping

Resolved from `released_products`/`product_components` (§2.2–2.3 of `im.md`) by matching
each report sub-folder to the existing component of the same name — no new products or
components were created:

| Folder | `released_product_id` | `product_component_id` | Component |
|---|---|---|---|
| `empact/core` | 1002 (Empact Foundation Library) | 1001 | core |
| `empact/system` | 1002 | 1002 | system |
| `empact/platform` | 1002 | 1003 | platform |
| `empact/pobj` | 1002 | 1004 | pobj |
| `ceres/ceres` | 1003 (Ceres IIoT) | 1012 | platform |
| `cortex/central` | 1004 (Cortex Cloud) | 1005 | central |
| `cortex/cluster` | 1004 | 1006 | cluster |
| `cortex/edge` | 1004 | 1007 | edge |
| `cortex/kernel` | 1004 | 1008 | kernel |
| `cortex/network` | 1004 | 1009 | network |
| `cortex/pyapi` | 1004 | 1010 | pyapi |
| `cortex/webos` | 1004 | 1011 | webos |

`empact/lua`, `empact/python`, `empact/string` contained only a `TODO` placeholder or an
empty `INDEX.md` (0 open findings) — no reports, nothing imported. Verify this before any
future run rather than trusting it's still true.

### 10.2 Report formats seen

Two header styles occur across these folders; parse both:

- **Table style** (most folders): `| **Field** | value |` rows under the H1, e.g.
  `| **Severity** | High |`. Field names seen: `Category`, `File`/`Files`/`Macro Site`,
  `Class`, `Function`, `Bug Type`, `Severity`, `Resolved`.
- **Section style** (`cortex/kernel`, `cortex/network` only): `## Severity` followed by
  the value on its own line (often bolded), no table.

Some `INDEX.md` files carry a `Severity` column even when the individual report omits the
field entirely — fall back to the index table, matched by bug id, before giving up.

A report is a **closed/resolved** finding, not an open one, if it has a `**Resolved**`
field whose value contains the word "RESOLVED" (vs. an em-dash or "— (open)").

### 10.3 Field mapping

| Ticket column | Source |
|---|---|
| `short_name` | `<bug id>: <title>`, truncated to 80 chars (ellipsis) if needed. The bug id is always kept whole — never truncate into it. |
| `description` | The full, unmodified report markdown. |
| `config_info` | Synthesized: `Category`/`File`/`Class`/`Function`/`Bug Type` lines pulled from the report, plus a `Source report: <folder>/<file>` line for traceability back to the `.md` file. |
| `released_product_id`, `product_component_id` | From §10.1. |
| `status` | `5000` (Closed) if the report is resolved (§10.2); otherwise `1000` (Open). |
| `type` | `200` (Enhancement) if the report's own severity field is literally "Enhancement"; otherwise `100` (Defect). See `im.md` §3.2. |
| `severity` | *Historical (2026-08-16):* the report's word was mapped `Low`→100 … `Blocker`→500. That scale is **not** the web UI's (`im.md` §3.4); do not repeat it. New imports must use `OPTIONS.TICKET.SEVERITY` (100/200/300). |
| `priority` | Left at the default `5` for every row. The scale is now known (9 Critical … 1 Low, `im.md` §3.3); a future import should map the report's urgency onto it. |
| `reproducible` | Default `100` — these are code-review findings, not field-reported repro sessions. |
| `owner_id`/`owner`, `entered_by_id`/`entered_by` | `112` / `Sreekant Sreedharan` for both, on every row — the import was run by the repo maintainer and no other assignee signal exists in the reports. |
| `steps_to_reproduce`, `workaround`, `due_date`, `attached_file`, `release_notes`, `map_url` | Left `NULL` — not present in the source reports; the analysis already lives in `description`. |

### 10.4 Duplicate detection — and a real bug to avoid

Before inserting, check whether a ticket for this bug id already exists:

```sql
SELECT id FROM tickets
WHERE substr(short_name, 1, :prefix_len) = :prefix   -- :prefix = 'BUG_006: '
  AND released_product_id = :product;
```

**Use `substr(...) = ...` (exact match), never `short_name LIKE :prefix || '%'`.** In
SQLite `LIKE`, an underscore is a wildcard matching *any single character* — a real
mistake made during this import. `empact/pobj` uses underscored ids (`BUG_006`) while
`empact/core` uses hyphenated ids (`BUG-006`), both under the same product; the `LIKE`
pattern `'BUG_006:%'` matched the already-inserted `'BUG-006: ...'` ticket and caused
`BUG_006`, `BUG_018`, `BUG_027` to be silently skipped as false duplicates on the first
pass. They were caught by comparing the expected 212 against the actual insert count,
and inserted in a corrective follow-up transaction (tickets 1224–1226). **Always
reconcile the final ticket count against the number of source report files** — don't
trust an insert loop that reports "done" without that check.

### 10.5 Procedure

1. Parse every report into a record: bug id, title, severity, resolved flag, category,
   file, class, function, bug type, full body (§10.2).
2. Pre-flight, once, for every record before writing anything: confirm the mapped
   `released_product_id` exists and the mapped `product_component_id` belongs to it
   (§10.1 was hand-verified against the live `product_components` table, not assumed).
3. `cp im.s3db im.s3db.bak` before the first write.
4. One transaction: for each record, run the duplicate check (§10.4), skip if found,
   otherwise `INSERT` per §10.3, collecting the new `id` from `last_insert_rowid()`.
5. `COMMIT`.
6. Reconcile: total new rows must equal (source files − genuine duplicates, which should
   be zero on a first run). Re-check by product, by component, by status, by severity
   against independently-counted expectations, and spot-check a handful of full rows.
7. Delete the backup once the result is verified and nothing further is pending, or keep
   it briefly — but do not run any script that copies over an *existing* backup file a
   second time without checking it isn't overwriting the only remaining pre-change
   snapshot with a since-modified one. (This also happened during this import: a Python
   module written with top-level — i.e. not `if __name__ == "__main__":`-guarded — write
   code was `import`ed a second time to "dry run" it, which re-executed the backup copy
   and the insert pass for real, against the live file. It was harmless here because the
   insert pass was correctly idempotent and no-opped, but the pre-import backup was
   overwritten with a mid-import snapshot as a result. **Never give an import script
   top-level side effects; always gate execution behind `if __name__ == "__main__":`,
   and never `import` a script you intend to merely inspect.**)

### 10.6 Result of the 2026-08-16 run

212 reports → 212 tickets, ids 1015–1226 (no gaps). 205 Open, 7 Closed (the reports
carrying a `RESOLVED` field, all in `empact/pobj`). 204 Defect / 8 Enhancement. Severity:
20 Low, 74 Medium (incl. the 8 Enhancement rows), 85 High, 32 Critical, 1 Blocker
(`PYAPI-BUG-001`). Per-product: 54 → Empact Foundation Library (1002), 5 → Ceres IIoT
(1003), 153 → Cortex Cloud (1004). Verified: every `short_name` ≤ 80 chars, every
`description` non-empty, every ticket's component confirmed to belong to its product.

---

## 11. Maintaining this file

This document is the automation record for `im.s3db`. Keep it current:

- When a **new procedure** is worked out in a session (updating status, closing a
  ticket, adding a release, bulk import), add it here as a numbered section in the same
  style: inputs → pre-flight checks → transaction → verification.
- When a **code value's meaning is learned** (a `type`, `severity`, `reproducible`, or
  `link_type` number), record it in `im.md` §3 and update the "always fixed" table in §2
  here if the default changes.
- When a **step turns out to be wrong or unnecessary**, correct it in place rather than
  appending a caveat — this file is meant to be followed literally.
- **Verify before documenting.** Every SQL statement here was executed against a copy of
  `im.s3db` before being written down. Test new procedures on a copy
  (`cp im.s3db /tmp/test.s3db`), not on the live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-08-16 | Created. Ticket-insert procedure (§1–§8), verified against a copy of `im.s3db`: insert, component-mismatch rejection, idempotent umbrella link, first comment. |
| 2026-08-16 | Recorded confirmed status codes (`2000` = Fixed) from the maintainer; `im.md` §3.1 and §9 updated to match. |
| 2026-08-16 | Bulk-imported 212 source-tree bug reports as tickets (§10). Established `type=200` Enhancement and the `severity` 100–500 Low→Blocker scale in `im.md` §3.2/3.4. Noted the CLI is now installed (§1) and repurposed `config_info` (`im.md` §2.1) for import provenance. |
| 2026-10-22 | Codes synced with `lang.en.s3db`, now the authority for enumerations (`docs/webos/lang/lang.md`). Priority scale known (9 Critical … 1 Low). Severity is `100` Error or Fault, `200` No Work Around, `300` Work Around; the 2026-08-16 Low→Blocker scale is superseded and its `400`/`500` rows are flagged in `im.md` §3.4. |
| 2026-12-06 | Ticket types and the service state model decided (MPC001-171): types `400` Incident, `500` Service Request, `600` Problem (`300` is lang.en's Nice to Have), statuses `1500`/`1700`/`4500`, state categories, on-hold reasons and resolution codes in `im.md` §3.1, §3.2, §3.9, §3.10. §2: `type` is now a required input and `account_id` optional. Added §12 (change, move, comment, watch), as built in cerp's `im_write` pack (MPC001-173, -175, -176, -178). |

---

## 12. Changing, moving, commenting on and watching a ticket

Built into cerp's `im_write` tool pack (`im.update_ticket`, `im.transition_ticket`,
`im.add_comment`, `im.add_watcher`). Every procedure: read the ticket first (it must
exist), run the checks, then one `BEGIN IMMEDIATE` transaction that also sets
`modification_time`, then read the row back. Timestamps are `YYYY-MM-DD HH:MM:SS` local
time; `creation_time` is never changed.

### 12.1 Change a ticket's fields

Only `short_name` (≤ 80 characters, one line), `description`, `product_component_id`
(must belong to the ticket's own product, §4.2) and `due_date` are changed this way.
Status has its own procedure (§12.2); priority, severity, type, product and people are
not changed by an agent.

A new `description` **replaces** the old text and there is no history table to keep it
(`im.md` §8 rule 10), so show the user and get their confirmation first.

```sql
UPDATE tickets SET
  short_name = COALESCE(:short_name, short_name),
  description = CASE WHEN :set_description = 1 THEN :description ELSE description END,
  product_component_id = COALESCE(:component_id, product_component_id),
  due_date = COALESCE(:due_date, due_date),
  modification_time = :now
WHERE id = :id;
```

### 12.2 Move a ticket to another state

1. Find the ticket's type and status; the move must be listed for that type in `im.md`
   §3.9. Refuse anything else and offer the allowed moves.
2. Entering *on hold* (`1700`) needs an on-hold reason; entering *resolved* (`4000`,
   `4500`) needs a resolution code; closing a ticket that is not resolved needs a
   resolution code (`im.md` §3.10). Give neither when the move does not need it.
3. Closing (`5000`) is final: show the user and get their confirmation first.
4. In one transaction, set the status and record the reason or resolution, with the
   user's note, as a comment (until MPC001-172 adds columns for them):

```sql
BEGIN IMMEDIATE;
UPDATE tickets SET status = :new_status, modification_time = :now WHERE id = :id;
INSERT INTO ticket_comments (ticket_id, creation_time, owner_id, owner, body, source)
VALUES (:id, :now, :user_id, :user_name, '[On Hold: customer] ' || :note, 'claude-mcp');
COMMIT;
```

The tag is `[<state name>: <reason or resolution>]`, e.g. `[Resolved: workaround]`,
`[Closed: withdrawn]`, or just `[In Progress]` when the move needs neither.

### 12.3 Add a comment

As §6, with `owner_id` / `owner` the user who writes it and `source = 'claude-mcp'`;
also set the ticket's `modification_time`. Comments cannot yet be marked internal or
public (MPC001-172), so write nothing in one that the customer must not see.

### 12.4 Add a watcher

One `ticket_subscribers` row per address, never two for the same address (compared
without case); set the ticket's `modification_time` when a row is added:

```sql
INSERT INTO ticket_subscribers (ticket_id, email)
SELECT :ticket, :email
WHERE NOT EXISTS (SELECT 1 FROM ticket_subscribers
                  WHERE ticket_id = :ticket AND lower(email) = lower(:email));
```

Removing a watcher means deleting the row (the table has no status column); agents do not
delete (MPC001-169), so it is not done here.

<footer class="copyright" />
