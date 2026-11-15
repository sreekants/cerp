# `crm.s3db` — Operating Instructions

Step-by-step procedures for writing to `crm.s3db`. Written for a Claude agent working
over MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`crm.md`](crm.md) is the schema specification — column meanings,
code values, general write rules. This file is the *procedure*. When the two disagree,
`crm.md` is authoritative on **what the data means**; this file is authoritative on
**how to perform the operation**.

> ### ⚠ Every procedure here is unexercised
>
> `crm.s3db` has **0 rows in all 21 tables**. Every statement below was verified against a
> *copy* of the schema, never against real use. Nothing here has survived contact with
> production data, and several inputs (`status`, `type`, `priority`) have **no known
> valid values at all** — see `crm.md` §3.
>
> **The first real insert is a decision about how the module will be run**, not a routine
> write. Confirm it with the user, then record what it established in `crm.md` §3/§4 and
> in the change log below.

---

## 1. Environment

`sqlite3` CLI 3.45.1 is on `PATH`. Use it for reads and for simple, fully-literal writes:

```bash
sqlite3 -readonly crm.s3db "SELECT id, name FROM accounts ORDER BY id;"
```

For anything inserting **user-supplied text** — a company name, a description, a quote
line — use Python's bundled driver with **bound parameters**. Company names contain
apostrophes (`O'Brien Ltd`), descriptions contain newlines and quotes.

```python
sqlite3.connect('file:crm.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('crm.s3db')                          # writes only
```

**Never build SQL by string concatenation.** If an MCP SQLite server is connected, use it
instead — the SQL is unchanged, only the transport differs.

---

## 2. The id rule — read this before any insert

`crm.s3db` is **not** uniformly autoincrement (`crm.md` §4). Which branch you take
depends on the table:

| Table | `id` handling |
|---|---|
| `commissions`, `contact_categories`, `opportunity_reminders`, `project_contacts` | **Omit `id`.** AUTOINCREMENT assigns it, starting at 1001. Read back with `last_insert_rowid()`. |
| **All 17 others** — `accounts`, `activities`, `addresses`, `contacts`, `contact_details`, `inventory_items`, `leads`, `opportunities`, `quotes`, `quote_details`, `sales_teams`, `sales_team_members`, `vendors`, `TYPE_*` | **Assign `id` explicitly:** `ifnull((SELECT MAX(id) FROM <table>),1000)+1` |

Why: a plain `INTEGER PRIMARY KEY` is a rowid alias. Left to itself it starts at **1**,
not 1001, and **reuses the id of a deleted row**. Both verified on a copy — two `accounts`
inserts produced ids `1, 2`; deleting id `2` and inserting again produced id `2` a second
time. The `ifnull(MAX(id),1000)+1` idiom restores the 1001 origin and never hands back a
dead id **provided nothing is ever hard-deleted** (§11).

Compute the id **inside the INSERT**, in the same statement, so a concurrent writer cannot
slot in between:

```sql
INSERT INTO accounts (id, name, ...)
SELECT ifnull((SELECT MAX(id) FROM accounts),1000)+1, :name, ... ;
```

---

## 3. Collect the inputs

### Required — ask if not supplied

| Procedure | Required inputs |
|---|---|
| Account (§5) | `name` |
| Contact (§6) | `first_name` (NOT NULL), and the account or vendor it belongs to |
| Lead (§7) | `title`, **`status`** (NOT NULL, no default, **no known valid value** — §4) |
| Opportunity (§8) | `title`, `account_id` |
| Quote (§9) | `opportunity_id`, and at least one line item |

Owner (`owner_id` + `owner`) is required on every procedure in practice: both, or
neither. Take the id **and** the exact display-name spelling from the user — the user
directory is empty everywhere (`crm.md` §5), so nothing can be looked up or validated.

### Fixed at insert — never take these from the user

| Column | Value |
|---|---|
| `creation_date` / `creation_time` | now, via `strftime('%Y-%m-%d %H:%M:%S','now','localtime')` |
| `modification_date` / `modification_time` | same value as creation at insert |
| unset integer references | `0` (see §4 — provisional) |
| `opportunities.sales_stage` | `10000` (the DDL default, `crm.md` §3.2) |
| `opportunity_reminders.status` | **always explicit** — never let it default (§4) |

**Check the timestamp column name per table.** It is `modification_date` on accounts,
vendors, leads and activities, but `modification_time` on opportunities. `opportunities`
has `creation_date` *and* `modification_time` in the same row.

---

## 4. Pre-flight checks

Run all of these before opening the write transaction. Nothing in the database enforces
any of them.

1. **Parent exists** — `SELECT 1 FROM accounts WHERE id = :account_id`, and likewise for
   `opportunity_id`, `quote_id`, `contact_id`, `sales_team_id`.
2. **NOT NULL columns with no default are supplied.** These reject the insert outright:
   `contacts.first_name` · `contact_details.department` · `leads.status` ·
   `activities.status` · `quote_details.quote_id` ·
   `commissions.{opportunity_id, employee_id, creation_date}` · `TYPE_*.name`.
3. **STOP if an unknown code value is needed.** `status`, `type`, `priority`, `rating` and
   `source` have **no established domain in this database** (`crm.md` §3.3–3.5) and the
   `TYPE_*` vocabulary tables are empty. `leads.status` and `activities.status` are NOT
   NULL, so they *must* be given a value — **ask which integer**, then record the answer
   in `crm.md` §3 in the same change. Never invent one; never copy a value across from
   `im.s3db` or `pm` because the ladder pattern looks similar.
4. **`opportunity_reminders.status` is set explicitly.** Its DDL default writes the text
   `'0'`, which no integer comparison matches (`crm.md` §9). Verify after insert with
   `SELECT typeof(status) FROM opportunity_reminders WHERE id = :id` — it must be
   `integer`.
5. **Length limits.** `VARCHAR(n)` is not enforced by SQLite, so check in code:
   `accounts.name` 128 · `opportunities.title` 128 · `leads.title` 80 ·
   `contacts.first_name`/`last_name` 64 · `quote_details.part_number` 64 · `product` 128.
   Too long ⇒ ask for a shorter value and put the full text in `description`.
6. **Duplicate scan — warn, do not block:**
   ```sql
   SELECT id, name FROM accounts WHERE lower(name) LIKE '%' || lower(:keyword) || '%';
   ```
   Use `substr(col,1,n) = :prefix` for **prefix** matching, never
   `LIKE :prefix || '%'` — in SQLite `LIKE`, `_` matches any single character, which has
   already caused silently-skipped records during a real import in this repo.
7. **Self-reference guard** where a table has `parent_id` (`contact_details`,
   `contact_categories`): the parent must exist and must not be the row being created.

---

## 5. Procedure — create an account

```sql
BEGIN IMMEDIATE;

INSERT INTO accounts (
  id, owner_id, owner, name, description,
  creation_date, modification_date,
  contact_id, type, status, rating, sales_team_id, gl_account, credit_limit,
  address, shipping_address, billing_address, bill_to,
  website, phone, ticker, tax_code, code, comments
)
SELECT ifnull((SELECT MAX(id) FROM accounts),1000)+1,
  :owner_id, :owner, :name, :description,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :contact_id, :type, :status, :rating, :sales_team_id, 0, 0.0,
  :address, :shipping_address, :billing_address, :bill_to,
  :website, :phone, NULL, NULL, NULL, :comments;

COMMIT;
```

`:type`, `:status` and `:rating` have no known domain — pass `0` only if the user has
agreed that `0` means "unset" for this database, and record that decision (§4 rule 3).

`vendors` is the same statement with `sales_team_id` → `purchasing_team_id`
(`crm.md` §2.3).

---

## 6. Procedure — create a contact

`first_name` is NOT NULL. Attach to an account **or** a vendor, not both.

```sql
BEGIN IMMEDIATE;

INSERT INTO contacts (
  id, first_name, last_name, title, company, description,
  email, mobile, business_phone, home_phone,
  business_address, home_address, webpage,
  account_id, vendor_id, status, location
)
SELECT ifnull((SELECT MAX(id) FROM contacts),1000)+1,
  :first_name, :last_name, :title, :company, :description,
  :email, :mobile, :business_phone, :home_phone,
  :business_address, :home_address, :webpage,
  :account_id, :vendor_id, :status, :location;

COMMIT;
```

To make it the account's primary contact, update the parent in the same transaction:

```sql
UPDATE accounts
SET contact_id = :new_contact_id,
    modification_date = strftime('%Y-%m-%d %H:%M:%S','now','localtime')
WHERE id = :account_id;
```

### 6.1 Change, link and delete contacts, accounts and vendors (decision 0004)

Every change is one short `BEGIN IMMEDIATE` transaction. Pre-flight: the row exists and its status is not
`-1`. Codes: `status` is `OPTIONS.ACTIVE` (`1000` Active, `5000` Inactive; vendors too) and `-1` deleted;
`accounts.type` is `OPTIONS.BUSINESS.TYPE` (`crm.md` §3.4). Never write personal contact fields
(home address and phone; `contact_details`), never change `owner_id`, `owner` or creation dates.

```sql
-- update: name only the columns that change; touch the modification column on accounts and vendors
UPDATE accounts SET phone = :phone, modification_date = :now WHERE id = :id;
UPDATE contacts SET email = :email, mobile = :mobile WHERE id = :id;          -- contacts have no modification column
-- delete (soft): never DELETE these plain-PK tables (crm.md §8 rule 3)
UPDATE accounts SET status = -1, modification_date = :now WHERE id = :id;
UPDATE contacts SET status = -1 WHERE id = :id;
UPDATE accounts SET contact_id = 0, modification_date = :now WHERE contact_id = :id;   -- same transaction
UPDATE vendors  SET contact_id = 0, modification_date = :now WHERE contact_id = :id;
```

### 6.2 Duplicate check before creating

Run the duplicate check (MPC001-256: name, website and phone for companies; email, phone and name for people).
If any candidate scores 0.7 or more, **do not insert**: show the candidates and create only when the user
confirms. Then insert as in §5 (accounts, vendors) or §6 (contacts), with `status = 1000`, the owner from the
caller, `contact_id = 0`, `sales_team_id` / `purchasing_team_id = 0`. A contact may be created without an
account or vendor and linked later (§6.3).

### 6.3 Link a contact with an account or vendor

A contact belongs to **one** account **or** one vendor. Refuse to link to a vendor while `account_id` is set
(or the reverse); unlink first.

```sql
UPDATE contacts SET account_id = :account_id WHERE id = :contact_id;             -- link
UPDATE accounts SET contact_id = :contact_id, modification_date = :now WHERE id = :account_id;  -- only if primary
UPDATE contacts SET account_id = 0 WHERE id = :contact_id;                       -- unlink
UPDATE accounts SET contact_id = 0, modification_date = :now WHERE id = :account_id AND contact_id = :contact_id;
```

Vendors: the same with `vendor_id` and `vendors`.

### 6.4 Link a contact with a project

`project_contacts` (AUTOINCREMENT, `crm.md` §2.9) bridges a `pm` project to a contact. Check that the project
exists in `pm.s3db` and the contact in `crm.s3db`. If the pair is already linked, update its `role` instead of
inserting a second row.

```sql
INSERT INTO project_contacts (project_id, contact_id, role) VALUES (:project_id, :contact_id, :role);
UPDATE project_contacts SET role = :role WHERE project_id = :project_id AND contact_id = :contact_id;
DELETE FROM project_contacts WHERE project_id = :project_id AND contact_id = :contact_id;  -- unlink
```

The unlink `DELETE` is allowed **only** here: the table has no status column and its AUTOINCREMENT ids are
never reused (decision 0004). Every other table keeps the no-delete rule.

---

## 7. Procedure — create a lead

`leads.status` is **NOT NULL with no default and no known valid value** — §4 rule 3
applies before you start. A lead carries its own contact fields, so no `contacts` row is
needed until it qualifies.

```sql
BEGIN IMMEDIATE;

INSERT INTO leads (
  id, title, description, status, type, source,
  owner_id, owner, creation_date, modification_date, modified_by,
  company, first_name, last_name, email, phone, mobile, address,
  account_id, contact_id, sales_team_id, product_id, product_name, comments
)
SELECT ifnull((SELECT MAX(id) FROM leads),1000)+1,
  :title, :description, :status, :type, :source,
  :owner_id, :owner,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'), :owner_id,
  :company, :first_name, :last_name, :email, :phone, :mobile, :address,
  0, 0, :sales_team_id, 0, :product_name, :comments;

COMMIT;
```

---

## 8. Procedure — promote a lead to an opportunity

The pipeline step. `opportunities.lead_id` records where it came from; the lead is
**not** deleted (§11 — hard deletes are unsafe here).

```sql
BEGIN IMMEDIATE;

INSERT INTO opportunities (
  id, account_id, lead_id, owner_id, owner, title, description,
  sales_stage, next_sales_stage, amount, probability,
  expected_closure_date, creation_date, modification_time,
  sales_team_id, project_id, quote_id, source, priority, rating,
  is_new, is_late, is_risk, icon_flags, comments, next_action
)
SELECT ifnull((SELECT MAX(id) FROM opportunities),1000)+1,
  :account_id, :lead_id, :owner_id, :owner, :title, :description,
  10000, 0, :amount, :probability,
  :expected_closure_date,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :sales_team_id, 0, 0, :source, 0, 0,
  0, 0, 0, 0, :comments, :next_action;

COMMIT;
```

`sales_stage = 10000` is the DDL default and the only stage value this repository
establishes. **`< 900000` means open**, per `ActivitySummary.cpp:235`; `>= 900000` is
terminal. The intermediate stage names are **not available in the tree**
(`crm.md` §3.2) — do not invent them. Advancing a deal is therefore currently only
safe as *"still open"* vs *"closed"*:

```sql
UPDATE opportunities
SET sales_stage = :new_stage,        -- from the user. 900000+ closes the deal
    modification_time = strftime('%Y-%m-%d %H:%M:%S','now','localtime')
WHERE id = :id;
```

---

## 9. Procedure — create a quote with line items

One transaction: the quote, its details, and the recomputed total. **`quotes.total_cost`
is not maintained by anything in the schema** — if you write details without updating it,
the two disagree silently (`crm.md` §7 has the reconciliation query).

```sql
BEGIN IMMEDIATE;

-- 1. the quote
INSERT INTO quotes (
  id, opportunity_id, owner_id, owner, title, description,
  creation_date, expiry_date, status,
  billing_address_id, shipping_address_id, total_cost, tax, shipping_cost
)
SELECT ifnull((SELECT MAX(id) FROM quotes),1000)+1,
  :opportunity_id, :owner_id, :owner, :title, :description,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'), :expiry_date, :status,
  0, 0, 0.0, :tax, :shipping_cost;

-- 2. one per line item, :quote_id = the id from step 1
INSERT INTO quote_details (id, quote_id, quantity, part_number, product, list_price, unit_price)
SELECT ifnull((SELECT MAX(id) FROM quote_details),1000)+1,
  :quote_id, :quantity, :part_number, :product, :list_price, :unit_price;

-- 3. recompute the stored total — never skip this
UPDATE quotes
SET total_cost = (SELECT ifnull(SUM(quantity * unit_price),0)
                  FROM quote_details WHERE quote_id = :quote_id)
WHERE id = :quote_id;

COMMIT;
```

Repeat step 3 after **any** change to `quote_details`, including a delete.

To mark a quote as the winning one, point the opportunity at it in the same transaction:

```sql
UPDATE opportunities
SET quote_id = :quote_id,
    modification_time = strftime('%Y-%m-%d %H:%M:%S','now','localtime')
WHERE id = :opportunity_id;
```

---

## 10. Runnable wrapper

Verified working against a copy of `crm.s3db`. Handles both id branches, the pre-flight
checks, and the `opportunity_reminders` default trap.

```python
#!/usr/bin/env python3
"""Insert helper for crm.s3db.  No top-level side effects — safe to import."""
import sqlite3, sys

DB = 'crm.s3db'

AUTOINC = {'commissions', 'contact_categories', 'opportunity_reminders', 'project_contacts'}
REQUIRED = {                       # NOT NULL, no default
    'contacts':       ['first_name'],
    'contact_details':['department'],
    'leads':          ['status'],
    'activities':     ['status'],
    'quote_details':  ['quote_id'],
    'commissions':    ['opportunity_id', 'employee_id', 'creation_date'],
}
MAXLEN = {('accounts','name'):128, ('opportunities','title'):128, ('leads','title'):80,
          ('contacts','first_name'):64, ('contacts','last_name'):64,
          ('quote_details','part_number'):64, ('quote_details','product'):128}

def insert(cur, table, row, parents=()):
    """parents: iterable of (parent_table, id_value) to verify before writing."""
    for col in REQUIRED.get(table, []):
        if row.get(col) is None:
            raise ValueError("%s.%s is NOT NULL with no default" % (table, col))
    for (t, c), n in MAXLEN.items():
        if t == table and row.get(c) and len(str(row[c])) > n:
            raise ValueError("%s.%s is %d chars, max %d" % (t, c, len(str(row[c])), n))
    for ptable, pid in parents:
        if pid and not cur.execute("SELECT 1 FROM %s WHERE id=?" % ptable, (pid,)).fetchone():
            raise ValueError("no such %s: %s" % (ptable, pid))
    if table == 'opportunity_reminders' and 'status' not in row:
        raise ValueError("opportunity_reminders.status must be explicit "
                         "(its DDL default stores the TEXT \"'0'\")")

    cols = list(row)
    if table in AUTOINC:                       # let SQLite assign
        sql = "INSERT INTO %s (%s) VALUES (%s)" % (
            table, ','.join(cols), ','.join(':' + c for c in cols))
        cur.execute(sql, row)
        return cur.lastrowid
    # plain PK: allocate explicitly, inside the statement
    sql = "INSERT INTO %s (id,%s) SELECT ifnull((SELECT MAX(id) FROM %s),1000)+1,%s" % (
        table, ','.join(cols), table, ','.join(':' + c for c in cols))
    cur.execute(sql, row)
    return cur.execute("SELECT MAX(id) FROM %s" % table).fetchone()[0]

def main():
    c = sqlite3.connect(DB); c.isolation_level = None
    cur = c.cursor(); cur.execute("BEGIN IMMEDIATE")
    try:
        now = "strftime('%Y-%m-%d %H:%M:%S','now','localtime')"
        acct = insert(cur, 'accounts', dict(
            name='Acme Water Utilities', description='Municipal utility',
            owner_id=112, owner='Sreekant Sreedharan', status=0, type=0))
        cur.execute("UPDATE accounts SET creation_date=%s, modification_date=%s "
                    "WHERE id=?" % (now, now), (acct,))
        opp = insert(cur, 'opportunities', dict(
            account_id=acct, title='Pilot rollout', sales_stage=10000,
            amount=50000.0, probability=0.0,
            owner_id=112, owner='Sreekant Sreedharan'),
            parents=[('accounts', acct)])
        cur.execute("COMMIT")
    except Exception as e:
        cur.execute("ROLLBACK")
        print("ROLLBACK — nothing written: %s" % e, file=sys.stderr)
        raise
    print("account %d, opportunity %d" % (acct, opp))

if __name__ == "__main__":      # never give this file top-level side effects
    main()
```

The `if __name__ == "__main__":` guard is mandatory, not stylistic. An unguarded import
script in this repo was once `import`ed to "dry run" it and re-executed its writes and its
backup copy for real, destroying the only pre-change snapshot.

---

## 11. Verify and report

Read back on a **fresh** connection:

```sql
SELECT o.id, o.title, o.sales_stage, o.amount,
       a.name AS account, o.owner, o.creation_date, o.modification_time
FROM opportunities o LEFT JOIN accounts a ON a.id = o.account_id
WHERE o.id = :new_id;
```

Confirm, every time:

- the id is **≥ 1001** — a value of 1 or 2 means §2 was not followed;
- creation and modification timestamps are equal, and in `YYYY-MM-DD HH:MM:SS` form;
- the parent joined (a NULL `account` for a non-zero `account_id` means a bad id got through);
- `typeof(status) = 'integer'` on any `opportunity_reminders` row you wrote;
- `quotes.total_cost` equals the sum of its details (`crm.md` §7);
- the integrity sweep in `crm.md` §7 still returns all zeros.

Then report the **new id**, the title, the parent, and the owner. The id is what the user
will refer to.

---

## 12. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the valid options are. |
| A NOT NULL column was omitted | SQLite raises `NOT NULL constraint failed`. Fix the input; do not paper over it with a guessed code value (§4 rule 3). |
| An unknown code value is needed | Stop. Ask which integer. Record the answer in `crm.md` §3 in the same change. |
| `database is locked` | Another writer holds it. Wait and retry once; do not delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. On AUTOINCREMENT tables a gap in ids is normal; on plain-PK tables `MAX(id)+1` simply retries the same number. |
| Inserted the wrong values | **`UPDATE`, never delete-and-reinsert.** Set the modification timestamp (check its name per table). |
| Record created in error | There is no known "closed" status value yet (`crm.md` §3.3). Ask the user what to set, or leave the row and note it — do **not** hard-delete. |
| A hard delete is unavoidable | Only on the four AUTOINCREMENT tables. On the other 17 the id is recycled and any reference to it silently re-points (`crm.md` §4). Back up first, delete children explicitly in the same transaction, then re-run the §7 integrity sweep. |

**Back up before any bulk or unusual write:**
`cp crm.s3db crm.s3db.$(date +%Y%m%d%H%M%S).bak` — timestamped, so a second run cannot
overwrite the only good snapshot.

---

## 13. Maintaining this file

- When a **new procedure** is worked out (an activity, a commission, a sales team, a bulk
  import), add it as a numbered section in the same shape: inputs → pre-flight →
  transaction → verification.
- When a **code value's meaning is learned** — any `status`, `type`, `priority`, `rating`,
  `source`, or a `sales_stage` label — record it in `crm.md` §3 and update §3/§4 here if a
  default changes. This is the single biggest gap in both documents.
- When the **`TYPE_*` tables are populated**, they become the authority for that
  vocabulary; say so in `crm.md` §3.1 and point the procedures at them.
- When a **step turns out to be wrong**, correct it in place rather than appending a
  caveat — this file is meant to be followed literally.
- **Verify before documenting.** Test on a copy (`cp crm.s3db /tmp/test.s3db`), never on
  the live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-08-17 | Created from [`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against a schema-only `crm.s3db` (21 tables, 0 rows). Procedures §5–§9 and the §10 wrapper verified on a copy. Established the explicit-id rule (§2) after confirming 17 of 21 tables lack AUTOINCREMENT and recycle ids, and the mandatory-explicit-`status` rule for `opportunity_reminders` (§4). No code value was established — every `status`/`type`/`priority` domain remains unknown. |
| 2026-11-09 | Added §6.1–§6.4: change, soft-delete, duplicate check, links to accounts, vendors and projects (decision 0004). `OPTIONS.ACTIVE` now covers vendors; the one allowed `DELETE` is the project-link row. |
<footer class="copyright" />
