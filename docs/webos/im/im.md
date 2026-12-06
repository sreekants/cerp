# `im.s3db` — Issue & Incident Management Schema

SQLite 3 database used for bug tracking and incident management. It is the storage
format of the **odesk / Cortex "incidents" module** (object types 3001–3005 in
`ObjectTypeInfo.h`), reduced to a single file so it can be edited directly.

This document is both the human reference and the working contract for a Claude agent
that maintains the file over MCP. Section 8 is the part an agent should follow when
writing.

**Companion document:** [`im.INSTRUCTIONS.md`](im.INSTRUCTIONS.md) holds the step-by-step
operating procedures (how to insert a ticket, and further procedures as they are
established). This file defines what the data means; that one defines how to change it.

- **File:** `im.s3db` (SQLite 3, UTF-8, `journal_mode=delete`, `user_version=0`)
- **Objects:** 12 tables, 9 indexes, no views, no triggers, **no foreign-key constraints**
- **Live content today:** 6 released products, 12 components, 226 tickets, 5 ticket links
  (14 original + 212 imported from source-tree bug reports on 2026-08-16 — see §10 of
  `im.INSTRUCTIONS.md`)

---

## 1. Model at a glance

```
released_products (a product line that ships)
  ├── product_components   (subsystem within the product)
  ├── releases             (a shipped version)          [empty]
  ├── released_product_subscribers (email watchers)     [empty]
  └── tickets ──────────── the issue / incident record
        ├── ticket_comments      (discussion thread)    [empty]
        ├── ticket_subscribers   (email watchers)       [empty]
        ├── ticket_expenses      (cost / time charged)  [empty]
        └── ticket_links         (ticket ↔ ticket, e.g. umbrella → child)

work_orders (field-service job)                         [empty]
  └── work_order_links
```

`tickets` is the centre of the model. Everything else is either something a ticket
points at (product, component, release) or something that hangs off a ticket
(comments, links, subscribers, expenses). The `work_orders` side is the field-service
half of the same product and is currently unused.

**Relationships are by convention only.** SQLite foreign keys are not declared, so
nothing stops an orphan row. The agent is responsible for referential integrity.

---

## 2. Core tables

### 2.1 `tickets`

One row per bug, feature request, or incident. 29 columns; most are inherited from the
full CRM product and stay at their zero default.

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | Ticket number. Current rows are 1001–1014. |
| `short_name` | VARCHAR(80) | Title. **Always set.** Keep ≤ 80 chars. |
| `description` | TEXT | Body. Wiki/markdown-ish markup (see §6). |
| `creation_time` | TIMESTAMP (text) | `YYYY-MM-DD HH:MM:SS`, local time. Set once. |
| `modification_time` | TIMESTAMP (text) | Same format. **Update on every write.** |
| `due_date` | TIMESTAMP | Target date. Currently NULL on every row. |
| `status` | INTEGER | Lifecycle state — see §3.1. |
| `type` | INTEGER | Ticket class — see §3.2. |
| `priority` | INTEGER | 1–9, `5` is the default — see §3.3. |
| `severity` | INTEGER | Impact — see §3.4. |
| `released_product_id` | INTEGER | → `released_products.id`. **Always set.** |
| `product_component_id` | INTEGER | → `product_components.id`, or `0` for none. |
| `release_id` | INTEGER | → `releases.id` (fix version), or `0`. |
| `owner_id` | INTEGER | Assignee's user id (external — see §5). |
| `owner` | VARCHAR(128) | Assignee display name, denormalised copy. |
| `entered_by_id` | INTEGER | Reporter's user id. |
| `entered_by` | VARCHAR(128) | Reporter display name, denormalised copy. |
| `reproducible` | INTEGER | Reproducibility — see §3.5. |
| `steps_to_reproduce` | TEXT | Repro steps. |
| `test_config_id` | INTEGER | → external test configuration, or `0`. |
| `config_info` | TEXT | Free-text environment description. Repurposed by the 2026-08-16 bulk import to hold `Category`/`File`/`Class`/`Function`/`Bug Type`/`Source report` lines extracted from each report, for quick reference without parsing the full `description`. |
| `attached_file` | VARCHAR(256) | Attachment path/name. |
| `workaround` | TEXT | Temporary mitigation. |
| `release_notes` | VARCHAR(256) | Customer-facing note for the fix release. |
| `map_url` | VARCHAR(256) | Geographic location of the incident. |
| `case_id` | INTEGER | → external support case, or `0`. |
| `account_id` | INTEGER | → external customer account, or `0`. |
| `asset_id` | INTEGER | → external asset/equipment, or `0`. |
| `work_order_id` | INTEGER | → `work_orders.id`, or `0`. |

Indexes: `(description)`, `(release_id, released_product_id)`,
`(status, entered_by_id)`, `(status, owner_id)`,
`(status, severity, released_product_id)`.

The last three exist because the natural queries are *"open tickets for a person"* and
*"open tickets by severity for a product"* — prefer filtering on `status` first so the
indexes are used.

### 2.2 `released_products`

The product a ticket belongs to. Six rows, ids 1001–1006.

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `name` | VARCHAR(128) | e.g. `Cortex Cloud` |
| `description` | VARCHAR(256) | Empty string on all current rows. |
| `status` | INTEGER | `100` = active on all current rows. |
| `project_id` | INTEGER | → external project (odesk `TypeProject`). |
| `team_id` | INTEGER | → external team (odesk `TypeTeam`). |

Current rows:

| id | name | project_id | team_id |
|---|---|---|---|
| 1001 | BlueGrid - WaterDesk | 1 | 6 |
| 1002 | Empact Foundation Library | 1 | 6 |
| 1003 | Ceres IIoT | 1 | 6 |
| 1004 | Cortex Cloud | 1 | 6 |
| 1005 | Nyun- Data Platrorm | 1 | 3 |
| 1006 | Nyun - Webdesk | 16 | 6 |

*(The `Platrorm` typo in 1005 is in the data; do not silently "fix" stored names — a
rename is a user decision.)*

### 2.3 `product_components`

Subsystem within a product. Name is unique only within its product — `platform` exists
under both 1002 and 1003.

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `name` | VARCHAR(128) | Lower-case short name. |
| `released_product_id` | INTEGER | → `released_products.id` |

| product | components |
|---|---|
| 1002 Empact Foundation Library | `core` (1001), `system` (1002), `platform` (1003), `pobj` (1004) |
| 1003 Ceres IIoT | `platform` (1012) |
| 1004 Cortex Cloud | `central` (1005), `cluster` (1006), `edge` (1007), `kernel` (1008), `network` (1009), `pyapi` (1010), `webos` (1011) |

Products 1001, 1005, 1006 have no components — their tickets carry
`product_component_id = 0`.

### 2.4 `releases`

A shipped version of a product. **Currently empty**; every ticket has `release_id = 0`.

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `name` | VARCHAR(128) | Version label. |
| `description` | TEXT | |
| `released_product_id` | INTEGER | → `released_products.id` |
| `release_date` | TIMESTAMP | Added later than the other columns (no brackets in DDL). |

### 2.5 `ticket_links`

Directed ticket-to-ticket relationship.

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `link_type` | INTEGER | `1` on every row — see §3.6. |
| `linked_from` | INTEGER | → `tickets.id` — the **parent / umbrella**. |
| `linked_to` | INTEGER | → `tickets.id` — the **child**. |

Indexed on `(linked_from, linked_to)`. Direction matters: ticket 1002
(*"Rio Demo Release"*, described as `Umbrella ticket`) is the `linked_from` of 1001,
1005, 1006, 1007; ticket 1004 (*"Digital Twin - Umbrella Ticket"*) is the `linked_from`
of 1003. So **`linked_from` contains, `linked_to` is contained**.

Nothing enforces acyclicity or uniqueness — check for an existing row before inserting a
duplicate link, and never link a ticket to itself.

### 2.6 `ticket_comments`

Discussion thread. **Currently empty.**

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `ticket_id` | INTEGER | → `tickets.id` (indexed) |
| `creation_time` | TIME | Declared `TIME`, but SQLite is untyped — store the full `YYYY-MM-DD HH:MM:SS` timestamp, same as everywhere else. |
| `owner_id` | INTEGER | Author user id. |
| `owner` | VARCHAR(128) | Author display name. |
| `body` | TEXT | Comment text. |
| `source` | VARCHAR(128) | Where the comment came from (e.g. web, email, agent). |

### 2.7 `ticket_subscribers` / `released_product_subscribers`

Email watch lists, both **currently empty**. Same shape: `id`, the parent id
(`ticket_id` / `released_product_id`, indexed), and `email VARCHAR(128)`.

### 2.8 `ticket_expenses`

Cost or effort charged against a ticket. **Currently empty**, and *not* in
`sqlite_sequence` — nothing has ever been inserted.

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `ticket_id` | INTEGER | → `tickets.id` |
| `owner_id` / `owner` | INTEGER / VARCHAR(128) | Who logged it. |
| `amount` | REAL | Cost or hours. |
| `description` | VARCHAR(256) | |
| `logged_on` | TIMESTAMP | |
| `business_object_type` | INTEGER | odesk object-type code — see §3.7. |
| `business_object_id` | INTEGER | Id within that object type. |
| `note` | VARCHAR(256) | |

### 2.9 `work_orders` / `work_order_links`

Field-service jobs, both **currently empty**. Present because incidents can dispatch
physical work (`tickets.work_order_id`, `tickets.asset_id`).

`work_orders`: `id`, `title` VARCHAR(256), `description` VARCHAR(4096), `type`,
`status`, `creation_time`, `owner_id`, `owner`, `asset_id`, `start_time`,
`completion_time`, `priority`, `failure_date`, `asset_class_id`, `phone` VARCHAR(64),
`account_id`.

`work_order_links`: identical shape to `ticket_links`, over `work_orders.id`.

No code enum for work-order status/type is available. Leave these tables alone unless
asked, and if you must populate them, record the code meanings you choose in this file.

---

## 3. Code values

> **Enumerations (2026-10-22).** `lang.en.s3db` is the authority for code labels; the web UI shows them, so this section must match it. The lists and their evidence are in [`docs/webos/lang/lang.md`](../lang/lang.md). Where stored data disagrees with a list, the data is flagged here, not the list changed.

Codes are plain integers with no lookup table in this database. The status ladder below
comes from the application source (`LogBuilder.cpp`, `GetStatusValue`); the rest is
inferred from stored data and is marked as such.

### 3.1 `tickets.status` — `OPTIONS.TICKET.STATUS`

| Code | Label |
|---|---|
| `1000` | Open |
| `2000` | Fixed |
| `3000` | Reviewed |
| `4000` | Tested |
| `5000` | Closed |
| `1500` | In Progress — service types only; decided 2026-12-06 (MPC001-171), not yet in lang.en |
| `1700` | On Hold — service types only; decided 2026-12-06, not yet in lang.en |
| `4500` | Resolved — service types only; decided 2026-12-06, not yet in lang.en |

Normal progression `1000 → 2000 → 3000 → 4000 → 5000`; steps may be skipped. The application derives its
activity-log verb from the new status (Fixed / Reviewed / Tested / Closed, else "Updated"; a new ticket is
"Reported", `LogBuilder.cpp`). Service types (§3.2) call `1000` **New** and use the states in §3.9.

### 3.2 `tickets.type` — `OPTIONS.TICKET.TYPE`

| Code | Label |
|---|---|
| `100` | Defect |
| `200` | Feature Requirement |
| `250` | Feature Request |
| `300` | Nice to Have |
| `350` | Cosmetic |
| `400` | Incident — decided 2026-12-06 (MPC001-171), not yet in lang.en |
| `500` | Service Request — decided 2026-12-06, not yet in lang.en |
| `600` | Problem — decided 2026-12-06, not yet in lang.en |

`100`–`350` follow the development ladder; `400`–`600` (the service types) follow the service states (§3.9).
The 2026-08-16 bulk import (§10 of `im.INSTRUCTIONS.md`) used `200` for findings it called "Enhancement";
the web UI shows them as **Feature Requirement**.

### 3.3 `tickets.priority` — `OPTIONS.PRIORITY`

| Code | Label |
|---|---|
| `9` | Critical |
| `7` | High |
| `5` | Medium |
| `1` | Low |

**9 is the most urgent.** `5` (Medium) is the default for new tickets. Values outside the list (e.g. `8`)
have no label in the web UI; do not write them.

### 3.4 `tickets.severity` — `OPTIONS.TICKET.SEVERITY`

| Code | Label |
|---|---|
| `100` | Error or Fault |
| `200` | No Work Around |
| `300` | Work Around |

The ticket edit dialog (`support/ticket/view/dlg.edit.cfmx`) shows exactly these three values.

> **Data conflict.** The 2026-08-16 bulk import stored a different scale (100 Low, 200 Medium, 300 High,
> 400 Critical, 500 Blocker) that is **not** what the web UI shows. Imported rows at 100–300 display the
> labels above, which do not match what the import meant, and 33 rows at `400`/`500` have no label at all.
> Correcting those rows needs an owner decision and a reviewed migration. Until then: write only
> `100`/`200`/`300`, never `400`/`500`.

### 3.5 `tickets.reproducible` — `OPTIONS.TICKET.REPRODUCIBLE`

| Code | Label |
|---|---|
| `100` | Always |
| `200` | Sometimes |
| `300` | Rarely |
| `400` | Could Not |
| `500` | Not Tested |

### 3.6 `ticket_links.link_type` / `work_order_links.link_type` — `OPTIONS.TICKET.LINKAGE`

| Code | Label |
|---|---|
| `1` | Linked To |
| `11` | Links |
| `2` | Cloned By |
| `12` | Clones |
| `3` | Duplicated By |
| `13` | Duplicates |

Codes come in pairs, one per direction (`n` from the source side, `10 + n` from the other). Existing rows
all use `1`, written umbrella → child; read them as "linked to". No screen was found that edits link types,
so confirm before writing `2`/`3`/`1x`.

### 3.7 `ticket_expenses.business_object_type` — authoritative

odesk object-type codes from `ObjectTypeInfo.h`. Incident-module values:

| Code | Object |
|---|---|
| `3001` | ReleasedProduct |
| `3002` | Release |
| `3003` | Ticket |
| `3004` | TicketComment |
| `3005` | ProductComponent |

Other ranges in the same enum: 1001–1016 projects, 2011–2020 sales, 4001–4016 inventory,
5001–5003 marketing, 6003–6202 cashflow, 9001–9006 security.

### 3.8 `released_products.status` — `OPTIONS.SERVICE.PRODUCT_STATUS`

| Code | Label |
|---|---|
| `100` | Active |
| `500` | Maintained |
| `800` | Support |
| `900` | PhasedOut |
| `910` | Retired |

### 3.9 State categories and transitions — decided 2026-12-06 (MPC001-171)

| Category | Codes |
|---|---|
| open | `1000` |
| in progress | `1500`, `2000`, `3000` |
| on hold | `1700` |
| resolved | `4000`, `4500` |
| closed | `5000` |

Allowed moves (enforced by cerp's `im.transition_ticket`):

| Types | From | To |
|---|---|---|
| `100`–`350` | `1000` Open | `2000`, `3000`, `4000`, `5000` |
| | `2000` Fixed | `1000`, `3000`, `4000`, `5000` |
| | `3000` Reviewed | `1000`, `4000`, `5000` |
| | `4000` Tested | `1000`, `5000` |
| `400`–`600` | `1000` New | `1500`, `1700`, `4500`, `5000` |
| | `1500` In Progress | `1700`, `4500`, `5000` |
| | `1700` On Hold | `1500`, `4500`, `5000` |
| | `4500` Resolved | `1500` (reopen), `5000` |
| any | `5000` Closed | none |

Entering *on hold* needs an on-hold reason; entering *resolved* (`4000` or `4500`) needs a resolution code;
closing an unresolved ticket needs a resolution code; closing always needs the user's confirmation. A ticket of
any other type (including NULL), or in a status that is not a state of its type, is not moved by cerp.

### 3.10 On-hold reasons and resolution codes — decided 2026-12-06 (MPC001-171)

On-hold reasons: `100` customer, `200` vendor, `300` change, `400` other. Resolution codes: `100` fixed,
`200` workaround, `300` duplicate, `400` cannot reproduce, `500` not a fault, `600` withdrawn.

No column holds them until the MPC001-172 migration. Until then the transition writes them into a
`ticket_comments` row in the same transaction, as `[On Hold: customer] <note>`, `[Resolved: fixed] <note>` or
`[Closed: withdrawn] <note>` (`source = 'claude-mcp'`).

---

## 4. Conventions that apply everywhere

**`0` means "not set", not NULL.** Every optional foreign key on `tickets`
(`product_component_id`, `release_id`, `test_config_id`, `case_id`, `account_id`,
`asset_id`, `work_order_id`) stores `0` when unset. Match that. A query for
"tickets with no component" is `product_component_id = 0`, not `IS NULL`.

**Empty string vs NULL.** `released_products.description` is `''` on every row, while an
unset `tickets.description` is NULL (ticket 1004). Both appear; prefer NULL for unset
ticket text and `''` for the product description, matching existing rows.

**Timestamps are text**, `YYYY-MM-DD HH:MM:SS`, 24-hour, local time, no timezone suffix,
no fractional seconds. Produce them with `strftime('%Y-%m-%d %H:%M:%S','now','localtime')`.

**Ids start at 1001.** Every `sqlite_sequence` entry was seeded at 1000, so autoincrement
hands out 1001 upward. Insert without an `id` and let SQLite assign it; never hardcode
one. `AUTOINCREMENT` also guarantees ids are never reused after a delete.

**Denormalised names.** `owner`/`entered_by` on tickets, and `owner` on comments and
expenses, duplicate a display name that lives in the external user directory. When you
change an `*_id`, change the matching name string in the same statement or the row goes
inconsistent.

**No cascades.** Deleting a ticket leaves its comments, links, subscribers and expenses
behind. Delete children explicitly, in a transaction.

---

## 5. People

User ids reference an external directory (odesk `TypeUser`, the "pm" database), not a
table in this file. Only two appear so far:

| user_id | name |
|---|---|
| 112 | Sreekant Sreedharan |
| 192 | Melih Akdag |

There is no way to validate a new id from inside this database — take the id and the
exact display-name spelling from the user.

---

## 6. Text markup

`tickets.description` holds MediaWiki-flavoured markup, not plain markdown:
`== Heading ==`, `* bullet`, `[https://url Label]`, HTML entities (`&#35;`) and raw HTML
(`<div>`, `<pre>`, `<nowiki>`) all occur in current rows. Descriptions run long — the
largest is ~4.5 KB — and embedded newlines are literal `\n` in the text.

Two open tickets (1010, 1011) are about gaps in this renderer, so assume markup support
is imperfect and keep new text conservative.

Note the index on `tickets(description)` — an index over a full TEXT column. It makes
exact-match and prefix lookups cheap and every write more expensive. Don't rewrite
descriptions casually.

---

## 7. Ready-made queries

```sql
-- Open tickets, most severe first (uses IDX_TICKETS_STATUS_SEVERITY_RELEASED_PRODUCT_ID)
SELECT t.id, t.short_name, t.priority, t.owner, p.name AS product
FROM tickets t JOIN released_products p ON p.id = t.released_product_id
WHERE t.status = 1000
ORDER BY t.severity, t.priority, t.id;

-- One ticket, fully resolved
SELECT t.id, t.short_name, t.status, t.description,
       p.name AS product, c.name AS component
FROM tickets t
LEFT JOIN released_products  p ON p.id = t.released_product_id
LEFT JOIN product_components c ON c.id = t.product_component_id
WHERE t.id = ?;

-- Umbrella ticket and its children
SELECT l.linked_to AS child_id, c.short_name, c.status
FROM ticket_links l JOIN tickets c ON c.id = l.linked_to
WHERE l.linked_from = ? AND l.link_type = 1;

-- Which umbrellas contain this ticket
SELECT l.linked_from AS parent_id, p.short_name
FROM ticket_links l JOIN tickets p ON p.id = l.linked_from
WHERE l.linked_to = ?;

-- Comment thread
SELECT creation_time, owner, body, source
FROM ticket_comments WHERE ticket_id = ? ORDER BY creation_time, id;

-- Open count per product
SELECT p.name, COUNT(*) AS open_tickets
FROM tickets t JOIN released_products p ON p.id = t.released_product_id
WHERE t.status = 1000 GROUP BY p.name ORDER BY open_tickets DESC;

-- Valid components for a product (offer these before setting product_component_id)
SELECT id, name FROM product_components WHERE released_product_id = ? ORDER BY name;
```

---

## 8. Rules for an agent writing to this file

1. **Read before you write.** Confirm the row exists and check its current values;
   there are no constraints to catch a mistake for you.
2. **Wrap every multi-statement change in a transaction** (`BEGIN IMMEDIATE` … `COMMIT`)
   so a ticket and its links never land half-written.
3. **Never supply `id`.** Let AUTOINCREMENT assign it, then read it back with
   `last_insert_rowid()` and report the new ticket number to the user.
4. **Touch `modification_time` on every update to a `tickets` row**, and never alter
   `creation_time` after insert.
5. **Validate foreign keys yourself** before inserting: the `released_product_id` must
   exist, and a non-zero `product_component_id` must belong to *that same product*.
6. **Only use code values documented in §3.** If the user needs a status, type, severity
   or link kind that is not listed, ask which number to use, then add it to §3 in this
   file in the same change. Never invent a code and never repurpose an existing one.
7. **Keep the denormalised name in sync with its id** — `owner`/`owner_id`,
   `entered_by`/`entered_by_id`.
8. **Use `0`, not NULL, for unset numeric references**, matching every existing row.
9. **Prefer status changes to deletion.** `5000` (Closed) is how a ticket goes away. If
   a real delete is required, remove the child rows in `ticket_comments`,
   `ticket_links` (both directions), `ticket_subscribers` and `ticket_expenses` in the
   same transaction.
10. **Confirm before destructive or bulk writes** — deletes, status changes across many
    tickets, or anything rewriting `description`.
11. **Empty tables are empty on purpose.** `releases`, `ticket_comments`,
    `work_orders` and the subscriber tables have never been used here. Populating one
    is a change in how the tracker is run, so ask first.
12. **Update this document** whenever you learn a code's meaning, add a table, or change
    a convention. It is the only schema documentation there is.

### Insert template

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
  1000, 100, 5, 100, 100,
  :released_product_id, :product_component_id,   -- 0 if none
  :owner_id, :owner, :entered_by_id, :entered_by,
  0, 0, 0, 0, 0, 0
);

COMMIT;
```

### Status-change template

```sql
UPDATE tickets
SET status = :new_status,          -- an allowed move for the ticket's type (§3.9)
    modification_time = strftime('%Y-%m-%d %H:%M:%S','now','localtime')
WHERE id = :id;
```

### Link template (umbrella :parent contains :child)

```sql
INSERT INTO ticket_links (link_type, linked_from, linked_to)
SELECT 1, :parent, :child
WHERE NOT EXISTS (
  SELECT 1 FROM ticket_links
  WHERE linked_from = :parent AND linked_to = :child AND link_type = 1
);
```

---

## 9. Known rough edges

- **No foreign keys, no `NOT NULL` on any data column, no unique constraints.** Every
  column except the primary keys is nullable — including `short_name`.
- **`tickets.id` and `ticket_expenses.id`** are declared `INTEGER PRIMARY KEY
  AUTOINCREMENT NULL`; the stray `NULL` is harmless and SQLite treats them as normal
  autoincrement primary keys.
- **`ticket_comments.creation_time` is declared `TIME`** while every other timestamp is
  `TIMESTAMP`. Cosmetic — SQLite stores what you give it.
- **The index on `tickets(description)`** indexes an unbounded TEXT column.
- **`ticket_expenses` has no `sqlite_sequence` row**, confirming it has never received
  an insert.
- **Codes for `type`, `severity`, `reproducible` and `link_type` are single-valued in
  the data**, so their full domains are unknown. Section 3 says so explicitly rather
  than guessing.

---

*Derived from the schema and contents of `im.s3db` as of 2026-08-16. Status codes
confirmed by the maintainer; the object-type enum comes from the Cortex odesk source
(`code/webos/include/odesk/portable/ObjectTypeInfo.h`).*
<footer class="copyright" />
