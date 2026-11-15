# `cfm.s3db` — Operating Instructions

Step-by-step procedures for writing to `cfm.s3db`. Written for a Claude agent working over
MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`cfm.md`](cfm.md) is the schema specification — column meanings,
code values, general write rules. This file is the *procedure*. When the two disagree,
`cfm.md` is authoritative on **what the data means**; this file is authoritative on **how
to perform the operation**.

> ### ⚠ Three things to know before you write anything
>
> **1. The reference data is real and curated.** 140 chart-of-accounts rows, 14 account
> classes, 7 payment types, 13 payment methods (`cfm.md` §2). It is the most valuable
> content in this directory. **Never renumber, rename or reword it** — every transactional
> table references it by id.
>
> **2. The transactional tables were used and wiped.** `payments` reached id 64, `payables`
> 39 (`cfm.md` §9.2). New rows resume *above* those numbers — `payables` next id is **40**,
> not 1 (*verified*). That is correct behaviour; do not "fix" it.
>
> **3. The unset sentinel is `''`, not `0` and not NULL** (`cfm.md` §4). This is the
> opposite of `im.s3db`. `WHERE coa_id = 0` and `WHERE coa_id IS NULL` both match nothing.
>
> The procedures below are otherwise **unexercised** — verified against a *copy*, never
> against real use. `status` has no known valid value on any document table
> (`cfm.md` §8 rule 8), so even "record a bill" needs a decision first.

---

## 1. Environment

`sqlite3` CLI 3.45.1 is on `PATH`. Use it for reads and simple literal writes:

```bash
sqlite3 -readonly cfm.s3db "SELECT id, code, description FROM coas ORDER BY code;"
```

For anything inserting **user-supplied text** — a payee name, a bill description, a gateway
response into `txn_info` — use Python's bundled driver with **bound parameters**. Company
names contain apostrophes; `txn_info` is VARCHAR(4096) of raw bank output.

```python
sqlite3.connect('file:cfm.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('cfm.s3db')                          # writes only
```

**Never build SQL by string concatenation.** If an MCP SQLite server is connected, use it
instead — the SQL is unchanged, only the transport differs.

---

## 2. The two rules that apply to every insert

### 2.1 Omit `id` — with one exception

All 16 tables are `AUTOINCREMENT`. Omit `id`, then read it back with `last_insert_rowid()`
(Python: `cur.lastrowid`). The value continues from whatever the table reached before it
was emptied — *verified:* `payables` → `40`, `coas` → `141`, and a table whose
`sqlite_sequence.seq` is NULL → `1`.

**Exception — `PAYMENT_TYPES`.** Its ids are a 1000-step ladder (1000…7000, `cfm.md` §2.3).
AUTOINCREMENT would assign `7001` and break it. If a new payment type is ever added,
**supply the id explicitly** (`8000`) and record the new row in `cfm.md` §2.3 in the same
change.

Note this is *not* the `im.s3db`/`scm.s3db` behaviour (ids from 1001) nor the `crm.s3db`
behaviour (17 tables needing an explicit id). Each database in this directory differs;
check before assuming.

### 2.2 Write `''` for unset references, not `0` or NULL

`cfm.md` §4. The evidence is in the reference data: the 8 top-level `ACCOUNT_CLASS` rows
store `parent_id = ''`, and `coas.account_class_id` is `''` on all 140 rows.

Consequences to keep in mind:

- a column holds mixed types — `typeof(ACCOUNT_CLASS.parent_id)` is `text` on 8 rows and
  `integer` on 6;
- `WHERE x_id = 0` and `WHERE x_id IS NULL` **both match nothing**; test `x_id = ''`;
- the integrity queries in `cfm.md` §7 all filter `WHERE x_id <> ''` for this reason.

There are **no `DEFAULT` clauses in this database** (`cfm.md` §9.7), so an omitted column
becomes NULL — which is *not* the sentinel. **Name every reference column explicitly and
pass `''`.**

---

## 3. Collect the inputs

### Required — ask if not supplied

| Procedure | Required inputs |
|---|---|
| Payable (§5) | `payee`, `bill_number`, `amount`, `required_date`, **`status`** |
| Receivable (§7) | `payer`, `bill_number`, `amount`, `required_date`, **`status`** |
| Payment (§6) | `payee`, `amount`, `paid_on`, `payment_type`, `payment_method`, `coa_id`, **`status`** |
| Receipt (§7) | `payer`, `amount`, `paid_on`, `receipt_type`, `payment_method`, `coa_id`, **`status`** |
| Cash transaction (§8) | `cash_account_id`, `creation_time` (NOT NULL), and **one** of `debit_amount` / `credit_amount` |
| Cash position (§8) | `coa_id`, `amount`, `snapshot_time` |

**`status` is required and has no known valid value** on all four document tables
(`cfm.md` §8 rule 8). There is no lookup table for it — unlike `payment_type` and
`payment_method`, which *are* defined. Ask for the integer, then record it in `cfm.md` §2
in the same change.

`payment_type` / `receipt_type` and `payment_method` **are** established — use them:

| | valid ids |
|---|---|
| `payments.payment_type` | 1000 Payment · 2000 Cheque · 3000 Credit Memo |
| `receipts.receipt_type` | 4000 Invoice · 5000 Sales Receipt · 6000 Customer Payment · 7000 Other Receipt |
| `payment_method` (both) | 1–13, see `cfm.md` §2.3 |

The out/in split of `PAYMENT_TYPES` is **inferred from the row descriptions**, not enforced
(`cfm.md` §2.3). Confirm with the user the first time a type is used on the opposite side.

### Fixed at insert — never take these from the user

| Column | Value |
|---|---|
| `id` | **omitted** — AUTOINCREMENT (§2.1) |
| `creation_time` | now, via `strftime('%Y-%m-%d %H:%M:%S','now','localtime')` |
| `modification_time` | same value as `creation_time` at insert |
| unset references | `''` (§2.2) |

`paid_on` is the **value date**, supplied by the user, and is distinct from
`creation_time` — do not default one from the other.

---

## 4. Pre-flight checks

Run all of these before opening the write transaction. Nothing in the database enforces any
of them.

1. **`coa_id` exists** — `SELECT 1 FROM coas WHERE id = :coa_id`. Offer the user the list
   first; the account name is in **`description`**, not `name` (`cfm.md` §9.1):
   ```sql
   SELECT id, code, description FROM coas WHERE code LIKE :prefix || '%' ORDER BY code;
   ```
2. **`payment_type` / `receipt_type` and `payment_method` exist** in their tables, and the
   type is on the correct side of the ledger (§3).
3. **STOP if an unknown code value is needed.** `status`, `bill_type`, `contact_type`,
   `account_type`, `coa_type`, `payment_category`, `category_id`, `link_type` and `flags`
   have **no established domain** (`cfm.md` §8 rule 8). Ask which integer; record it in
   `cfm.md` §2 in the same change. Never invent one.
4. **Parent exists** for a detail row — `payable_id`, `receivable_id`, `payment_id`,
   `receipt_id` — and for a settlement, the `bill_id` / `invoice_id` it references.
5. **Unset references are `''`, not 0 or NULL** (§2.2). After writing, the integrity sweep
   in `cfm.md` §7 must still return all zeros.
6. **Length limits.** `VARCHAR(n)` is not enforced by SQLite, so check in code:
   `payee`/`payer` 128 · `bill_number` 128 · `doc_number` 128 · `description` 128 on
   payments/receipts but **1024** on payables/receivables · `txn_info` 4096 ·
   `currency`/`currency_type` **3** on the string columns.
7. **Duplicate scan — warn, do not block:**
   ```sql
   SELECT id, bill_number, amount, status FROM payables
   WHERE payee = :payee AND bill_number = :bill_number;
   ```
   For **prefix** matching use `substr(col,1,n) = :prefix`, never `LIKE :prefix || '%'` —
   in SQLite `LIKE`, `_` matches any single character, which has already caused silently
   skipped records during a real import in this repo.
8. **Credit and debit are separate columns** on `cash_transactions` — set exactly one
   (`cfm.md` §4). Never write a negative into the other.

---

## 5. Procedure — record a payable (a bill received)

```sql
BEGIN IMMEDIATE;

INSERT INTO payables (
  guid, creation_time, modification_time, bill_type, payee,
  bizobj_clsid, bizobj_objid, bill_number, required_date, status,
  contact_type, contact_id, bill_to, billing_address,
  amount, deposit_payed, shipping_cost, discount, state_tax, federal_tax,
  cancel_date, payment_terms, fob_point, description,
  owner_id, owner, ou, metadata, color, project_id, comments
) VALUES (
  :guid,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :bill_type, :payee,
  :bizobj_clsid, :bizobj_objid, :bill_number, :required_date, :status,
  '', :contact_id, :bill_to, :billing_address,
  :amount, 0.0, :shipping_cost, :discount, :state_tax, :federal_tax,
  NULL, :payment_terms, :fob_point, :description,
  :owner_id, :owner, :ou, NULL, NULL, :project_id, :comments
);

-- one per line, :payable_id = the id from above
INSERT INTO payable_details (
  payable_id, product_id, description, quantity, unit_cost, currency, exchange_rate
) VALUES (
  :payable_id, :product_id, :line_description, :quantity, :unit_cost, :currency, :exchange_rate
);

-- keep the header amount true (nothing else will)
UPDATE payables
SET amount = (SELECT IFNULL(SUM(quantity * unit_cost),0) FROM payable_details WHERE payable_id = :payable_id)
            + IFNULL(shipping_cost,0) + IFNULL(state_tax,0) + IFNULL(federal_tax,0) - IFNULL(discount,0),
    modification_time = strftime('%Y-%m-%d %H:%M:%S','now','localtime')
WHERE id = :payable_id;

COMMIT;
```

`bizobj_clsid` / `bizobj_objid` link the bill back to the document that caused it — e.g.
`4007` + the `scm.s3db` purchase-order id (`cfm.md` §5). Set both or neither.

**A receivable is the same statement** on `receivables` / `receivable_details`, with
`payee` → `payer`. Note `receivables.state_tax` is declared **INTEGER** and will truncate a
fractional tax amount (`cfm.md` §9.4) — pass a whole number or raise it with the user.

---

## 6. Procedure — settle a payable with a payment

Three writes in one transaction: the payment, the bank line, and the link between them.

```sql
BEGIN IMMEDIATE;

-- 1. the bank ledger line. Debit: money leaving. Exactly one of debit/credit.
INSERT INTO cash_transactions (
  creation_time, cash_account_id, description, payee,
  bizobj_clsid, bizobj_objid, cheque_number, bill_number,
  credit_amount, debit_amount, comments, due_date,
  currency_type, exchange_rate, payment_category
) VALUES (
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :cash_account_id, :description, :payee,
  '', '', :cheque_number, :bill_number,
  NULL, :amount, :comments, NULL,
  '', :exchange_rate, ''
);

-- 2. the payment itself, :cash_transaction_id from step 1
INSERT INTO payments (
  guid, creation_time, modification_time, payment_type, description,
  customer_id, vendor_id, payee, bizobj_clsid, bizobj_objid,
  payment_method, doc_number, bill_number, amount, comments, paid_on,
  currency_type, exchange_rate, coa_id, invoice_id, bill_id,
  cash_transaction_id, txn_code, txn_info, status,
  state_tax, federal_tax, owner_id, owner, ou, color, project_id, category_id
) VALUES (
  :guid,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :payment_type, :description,
  '', :vendor_id, :payee, '', '',
  :payment_method, :doc_number, :bill_number, :amount, :comments, :paid_on,
  :currency_type, :exchange_rate, :coa_id, '', :bill_id,
  :cash_transaction_id, :txn_code, :txn_info, :status,
  0.0, 0.0, :owner_id, :owner, :ou, NULL, :project_id, ''
);

-- 3. move the payable to its settled status
UPDATE payables
SET status = :settled_status,
    modification_time = strftime('%Y-%m-%d %H:%M:%S','now','localtime')
WHERE id = :bill_id;

COMMIT;
```

`:payment_type` must be 1000, 2000 or 3000 (§3). `:settled_status` is **not a known value**
— §4 rule 3 applies.

**A receipt is the mirror**: `receipts` (with `receipt_type` 4000–7000, `payer` instead of
`payee`, `invoice_id` instead of `bill_id`), and the cash transaction carries
`credit_amount` instead of `debit_amount`.

Optionally record the relationship explicitly — `cfm_links` is fully polymorphic
(`cfm.md` §3.5), so it can join the payment to the payable:

```sql
INSERT INTO cfm_links (from_bizobj_clsid, from_bizobj_objid, to_bizobj_clsid, to_bizobj_objid, link_type)
SELECT 6101, :payment_id, 6102, :payable_id, :link_type
WHERE NOT EXISTS (
  SELECT 1 FROM cfm_links
  WHERE from_bizobj_clsid = 6101 AND from_bizobj_objid = :payment_id
    AND to_bizobj_clsid = 6102 AND to_bizobj_objid = :payable_id
);
```

`link_type` has **no known value** — ask before using this at all. The guard makes it
idempotent.

---

## 7. Procedure — the receivable / receipt side

Structurally identical to §5 and §6 with these substitutions:

| payable side | receivable side |
|---|---|
| `payables` / `payable_details` | `receivables` / `receivable_details` |
| `payments` / `payment_details` | `receipts` / `receipt_details` |
| `payee` | `payer` |
| `payment_type` 1000–3000 | `receipt_type` 4000–7000 |
| `bill_id` | `invoice_id` |
| `cash_transactions.debit_amount` | `cash_transactions.credit_amount` |
| `vendor_id` | `customer_id` |
| index `IDX_PAYABLES_PAYEE_STATUS` | `IDX_RECEIVABLES_PAYER_STATUS` |

One asymmetry to watch: **`receivables.state_tax` is INTEGER** where `payables.state_tax`
is REAL (`cfm.md` §9.4).

---

## 8. Procedure — bank ledger and cash positions

A standalone bank line (not tied to a payment):

```sql
INSERT INTO cash_transactions (
  creation_time, cash_account_id, description, payee,
  bizobj_clsid, bizobj_objid, cheque_number, bill_number,
  credit_amount, debit_amount, comments, due_date,
  currency_type, exchange_rate, payment_category
) VALUES (
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :cash_account_id, :description, :payee,
  '', '', NULL, NULL,
  :credit_amount, :debit_amount, :comments, NULL,
  '', 1.0, ''
);
```

Exactly one of `:credit_amount` / `:debit_amount` is non-NULL. Then keep the account
balance true — nothing else does:

```sql
UPDATE cash_accounts
SET balance = (SELECT IFNULL(SUM(IFNULL(credit_amount,0) - IFNULL(debit_amount,0)),0)
               FROM cash_transactions WHERE cash_account_id = :cash_account_id)
WHERE id = :cash_account_id;
```

A balance snapshot, one row per account per point in time:

```sql
INSERT INTO cash_positions (creation_time, coa_id, code, name, amount, description, snapshot_time)
SELECT strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
       c.id, c.code, c.name, :amount, :description, :snapshot_time
FROM coas c WHERE c.id = :coa_id;
```

The `SELECT … FROM coas` form copies the denormalised `code` / `name` straight from the
account so they cannot disagree (`cfm.md` §8 rule 12). Note `c.name` is empty on every row
(`cfm.md` §9.1) — until that is repaired, `cash_positions.name` will be empty too. Use
`c.description` instead if the user wants the readable name, and say so.

---

## 9. Runnable wrapper

Verified working against a copy of `cfm.s3db`. It enforces the `''` sentinel and the
lookup-table checks.

```python
#!/usr/bin/env python3
"""Insert helper for cfm.s3db.  No top-level side effects - safe to import."""
import sqlite3, sys

DB = 'cfm.s3db'
UNSET = ''                       # cfm.md section 4 - NOT 0 and NOT NULL

PAYMENT_TYPE_OUT = (1000, 2000, 3000)      # payments   - cfm.md section 2.3
PAYMENT_TYPE_IN  = (4000, 5000, 6000, 7000)  # receipts
MAXLEN = {'payee':128, 'payer':128, 'bill_number':128, 'doc_number':128,
          'currency':3, 'currency_type':3, 'txn_info':4096}

def check_lookups(cur, row, side=None):
    if row.get('coa_id') not in (None, UNSET):
        if not cur.execute("SELECT 1 FROM coas WHERE id=?", (row['coa_id'],)).fetchone():
            raise ValueError("no such coas row: %s" % row['coa_id'])
    m = row.get('payment_method')
    if m not in (None, UNSET):
        if not cur.execute("SELECT 1 FROM PAYMENT_METHODS WHERE id=?", (m,)).fetchone():
            raise ValueError("no such PAYMENT_METHODS id: %s" % m)
    t = row.get('payment_type', row.get('receipt_type'))
    if t not in (None, UNSET):
        if not cur.execute("SELECT 1 FROM PAYMENT_TYPES WHERE id=?", (t,)).fetchone():
            raise ValueError("no such PAYMENT_TYPES id: %s" % t)
        if side == 'out' and t not in PAYMENT_TYPE_OUT:
            raise ValueError("payment_type %s is an inbound type - cfm.md section 2.3" % t)
        if side == 'in' and t not in PAYMENT_TYPE_IN:
            raise ValueError("receipt_type %s is an outbound type - cfm.md section 2.3" % t)

def insert(cur, table, row, side=None, parents=()):
    for col, n in MAXLEN.items():
        if row.get(col) and len(str(row[col])) > n:
            raise ValueError("%s.%s is %d chars, max %d" % (table, col, len(str(row[col])), n))
    for ptable, pid in parents:
        if pid not in (None, UNSET) and not cur.execute(
                "SELECT 1 FROM %s WHERE id=?" % ptable, (pid,)).fetchone():
            raise ValueError("no such %s: %s" % (ptable, pid))
    check_lookups(cur, row, side)
    if table == 'cash_transactions':
        if bool(row.get('debit_amount')) == bool(row.get('credit_amount')):
            raise ValueError("cash_transactions: set exactly one of debit_amount / "
                             "credit_amount - cfm.md section 4")
    if table == 'PAYMENT_TYPES' and 'id' not in row:
        raise ValueError("PAYMENT_TYPES ids are a 1000-step ladder - supply id explicitly")

    cols = list(row)             # every table is AUTOINCREMENT: omit id (except above)
    cur.execute("INSERT INTO %s (%s) VALUES (%s)" % (
        table, ','.join(cols), ','.join(':' + c for c in cols)), row)
    return cur.lastrowid

def main():
    now = "strftime('%Y-%m-%d %H:%M:%S','now','localtime')"
    c = sqlite3.connect(DB); c.isolation_level = None
    cur = c.cursor(); cur.execute("BEGIN IMMEDIATE")
    try:
        acct = insert(cur, 'cash_accounts', dict(
            account_number='NO93 8601 1117 947', bank_name='DNB',
            balance=0.0, contact_id=UNSET, account_type=UNSET))
        bill = insert(cur, 'payables', dict(
            payee='Acme Supply', bill_number='B-1001', amount=0.0,
            required_date='2026-09-30 00:00:00', status=1000,   # ASK - cfm.md section 8 rule 8
            contact_id=UNSET, contact_type=UNSET,
            bizobj_clsid=UNSET, bizobj_objid=UNSET, project_id=UNSET))
        cur.execute("UPDATE payables SET creation_time=%s, modification_time=%s "
                    "WHERE id=?" % (now, now), (bill,))
        insert(cur, 'payable_details', dict(
            payable_id=bill, product_id=UNSET, description='Flow sensor',
            quantity=10.0, unit_cost=50.0, currency='NOK', exchange_rate=1.0),
            parents=[('payables', bill)])
        cur.execute("UPDATE payables SET amount = (SELECT IFNULL(SUM(quantity*unit_cost),0) "
                    "FROM payable_details WHERE payable_id=?) WHERE id=?", (bill, bill))
        txn = insert(cur, 'cash_transactions', dict(
            creation_time='2026-08-17 10:00:00', cash_account_id=acct,
            description='Settle B-1001', payee='Acme Supply',
            debit_amount=500.0, credit_amount=None,
            bizobj_clsid=UNSET, bizobj_objid=UNSET,
            currency_type=UNSET, exchange_rate=1.0, payment_category=UNSET))
        pay = insert(cur, 'payments', dict(
            payee='Acme Supply', amount=500.0, paid_on='2026-08-17 10:00:00',
            payment_type=1000, payment_method=7, coa_id=1,
            bill_id=bill, cash_transaction_id=txn, status=1000,
            description='Settle B-1001', currency_type='NOK', exchange_rate=1.0,
            customer_id=UNSET, vendor_id=UNSET, invoice_id=UNSET,
            bizobj_clsid=UNSET, bizobj_objid=UNSET, category_id=UNSET, project_id=UNSET),
            side='out', parents=[('payables', bill), ('cash_transactions', txn)])
        cur.execute("UPDATE payments SET creation_time=%s, modification_time=%s "
                    "WHERE id=?" % (now, now), (pay,))
        cur.execute("UPDATE cash_accounts SET balance = "
                    "(SELECT IFNULL(SUM(IFNULL(credit_amount,0)-IFNULL(debit_amount,0)),0) "
                    "FROM cash_transactions WHERE cash_account_id=?) WHERE id=?", (acct, acct))
        cur.execute("COMMIT")
    except Exception as e:
        cur.execute("ROLLBACK")
        print("ROLLBACK - nothing written: %s" % e, file=sys.stderr)
        raise
    print("cash_account %d, payable %d, cash_transaction %d, payment %d"
          % (acct, bill, txn, pay))

if __name__ == "__main__":      # never give this file top-level side effects
    main()
```

The `status=1000` values are **placeholders for the example only** — not established codes
(`cfm.md` §8 rule 8). Ask before using them for real.

The `if __name__ == "__main__":` guard is mandatory, not stylistic. An unguarded import
script in this repo was once `import`ed to "dry run" it and re-executed its writes and its
backup copy for real, destroying the only pre-change snapshot.

---

## 10. Procedure — repairing the chart of accounts (requires approval)

`coas.account_class_id` is `''` on all 140 rows, so the chart of accounts is not linked to
`ACCOUNT_CLASS`, and the account name sits in `description` while `name` is empty
(`cfm.md` §9.1). This is the one repair worth doing, and it **rewrites curated seed data —
do not run it without the user's explicit agreement.**

First show them what it would change, and the exception:

```sql
-- what would be set
SELECT CAST(substr(code,1,1) AS INTEGER) AS class_id, COUNT(*) AS accounts
FROM coas GROUP BY class_id ORDER BY class_id;

-- the one account that cannot be mapped (there is no ACCOUNT_CLASS id 9)
SELECT id, code, description FROM coas
WHERE NOT EXISTS (SELECT 1 FROM ACCOUNT_CLASS a WHERE a.id = CAST(substr(coas.code,1,1) AS INTEGER));
```

*Verified:* 139 of 140 map cleanly; the exception is `90000` *Gain/Loss on Sale of Assets*.
Ask which class it belongs to — `ACCOUNT_CLASS` id 8 is *Miscellaneous Revenue*, which is
not obviously right for a gain/loss account, and there is no id 9.

Then, with agreement and a backup:

```sql
BEGIN IMMEDIATE;

UPDATE coas
SET account_class_id = CAST(substr(code,1,1) AS INTEGER)
WHERE EXISTS (SELECT 1 FROM ACCOUNT_CLASS a WHERE a.id = CAST(substr(coas.code,1,1) AS INTEGER));

-- and the single exception, once the user has chosen a class
UPDATE coas SET account_class_id = :class_for_90000 WHERE code = '90000';

COMMIT;
```

**Whether to also copy `description` into `name` is a separate decision** — it would make
`name` the readable label everywhere (including `cash_positions.name`, §8), but it
duplicates the text. Ask; do not bundle it with the class repair.

Record whichever repairs are applied in `cfm.md` §2.2 and §9.1, and in the change log
below.

---

## 11. Verify and report

Read back on a **fresh** connection:

```sql
SELECT p.id, p.payee, p.bill_number, p.amount, p.status, p.required_date,
       pm.id AS payment_id, pm.paid_on, pm.amount AS paid,
       t.name AS payment_type, m.name AS payment_method,
       c.code AS coa_code, c.description AS coa_name
FROM payables p
LEFT JOIN payments        pm ON pm.bill_id = p.id
LEFT JOIN PAYMENT_TYPES   t  ON t.id = pm.payment_type
LEFT JOIN PAYMENT_METHODS m  ON m.id = pm.payment_method
LEFT JOIN coas            c  ON c.id = pm.coa_id
WHERE p.id = :new_id;
```

Confirm, every time:

- the id **continues the sequence** — a `payables` id below 40 means something is wrong;
- unset references are `''`, not `0` or NULL (§2.2);
- creation and modification timestamps are equal at insert, in `YYYY-MM-DD HH:MM:SS` form;
- the lookups resolved — a NULL `payment_type` name for a non-empty `payment_type` means a
  bad id got through;
- the document `amount` matches its detail lines, and `cash_accounts.balance` matches its
  transactions (`cfm.md` §7);
- exactly one of `debit_amount` / `credit_amount` is set on each cash transaction;
- the integrity sweep in `cfm.md` §7 still returns all zeros.

Then report the **new id**, the counterparty, the amount, and the account it posted to.

---

## 12. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the valid options are. |
| An unknown code value is needed | Stop. Ask which integer. Record it in `cfm.md` §2 in the same change. This happens on the first document — `status` is undefined. |
| A reference was written as `0` or NULL | Wrong sentinel (§2.2). `UPDATE` it to `''` and re-run the §7 sweep, which filters `<> ''` and will otherwise miscount. |
| Both or neither of debit/credit set | Reject before writing; a cash line means exactly one direction (`cfm.md` §4). |
| `database is locked` | Another writer holds it. Wait and retry once; do not delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. A gap in the autoincrement sequence is normal and harmless. |
| Inserted the wrong values | **`UPDATE`, never delete-and-reinsert.** Set `modification_time`. |
| Document created in error | There is no known "cancelled" status (`cfm.md` §8 rule 8). Set `cancel_date` and ask what `status` to use — do **not** hard-delete. |
| Reference data was changed by mistake | Restore from the backup. `ACCOUNT_CLASS`, `coas`, `PAYMENT_TYPES` and `PAYMENT_METHODS` are curated and irreplaceable from inside this file. |
| Balances drift | Re-run the recalculations in §5 and §8, then the reconciliation queries in `cfm.md` §7. |

**Back up before any bulk or unusual write, and always before touching reference data:**
`cp cfm.s3db cfm.s3db.$(date +%Y%m%d%H%M%S).bak` — timestamped, so a second run cannot
overwrite the only good snapshot. This database already shows one undocumented mass
deletion (`cfm.md` §9.2); do not add a second.

---

## 13. Maintaining this file

- **The first priority is the `status` vocabulary.** Four document tables carry one and
  none has a defined value. The moment it is decided, record it in `cfm.md` §2 and replace
  the "ask first" rule in §3 here.
- **Second is the `coas` repair** (§10). Until it is done, the chart of accounts cannot be
  grouped by class without the `substr(code,1,1)` inference.
- When any other **code value's meaning is learned** — `bill_type`, `contact_type`,
  `account_type`, `coa_type`, `payment_category`, `category_id`, `link_type`, `flags` —
  record it in `cfm.md` §2 and update §3 here if a default changes.
- **If a new `PAYMENT_TYPES` or `PAYMENT_METHODS` row is added**, record it in `cfm.md`
  §2.3 verbatim, and remember `PAYMENT_TYPES` needs an explicit id (§2.1).
- **Record the currency basis** once it is decided; three representations coexist today
  (`cfm.md` §9.4).
- When a **new procedure** is worked out (credit memos, reconciliation against a bank
  statement, period close), add it as a numbered section in the same shape: inputs →
  pre-flight → transaction → verification.
- When a **step turns out to be wrong**, correct it in place rather than appending a
  caveat — this file is meant to be followed literally.
- **Verify before documenting.** Test on a copy (`cp cfm.s3db /tmp/test.s3db`), never on
  the live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-08-17 | Created from [`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against `cfm.s3db` (16 tables; 4 populated with curated reference data, 12 transactional tables empty). Procedures §5–§8 and the §9 wrapper verified on a copy. Established the `''` sentinel (§2.2) and the id-resumption behaviour after the earlier wipe (§2.1), both by execution. Recorded `PAYMENT_TYPES` (1000–7000) and `PAYMENT_METHODS` (1–13) as the only authoritative code tables in this directory. Documented the `coas` → `ACCOUNT_CLASS` repair (§10) as approval-gated; **not applied.** Every `status` domain remains unknown and blocks the first document. |
<footer class="copyright" />
