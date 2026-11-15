# `scm.s3db` — Operating Instructions

Step-by-step procedures for writing to `scm.s3db`. Written for a Claude agent working over
MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`scm.md`](scm.md) is the schema specification — column meanings,
code values, general write rules. This file is the *procedure*. When the two disagree,
`scm.md` is authoritative on **what the data means**; this file is authoritative on **how
to perform the operation**.

> ### ⚠ Two things to know before you write anything
>
> **1. Every procedure here is unexercised.** `scm.s3db` has **0 rows in all 26 tables**.
> Every statement below was verified against a *copy*, never against real use. Order
> `status` has **no known valid value at all** (`scm.md` §3.2), so even "create a purchase
> order" cannot be completed without asking first.
>
> **2. Four tables have corrupt `DEFAULT` clauses.** On `inventory_items`,
> `product_categories`, `item_requests` and `item_requirements`, an omitted column is
> filled with **text** — `''`, `'NULL'`, or a run of apostrophes — in numeric and
> reference columns (`scm.md` §9.1). **Name every column in every INSERT.** §2 below is
> not optional.

---

## 1. Environment

`sqlite3` CLI 3.45.1 is on `PATH`. Use it for reads and simple literal writes:

```bash
sqlite3 -readonly scm.s3db "SELECT id, short_name, code FROM products ORDER BY id;"
```

For anything inserting **user-supplied text** — a product name, an address, an order
comment — use Python's bundled driver with **bound parameters**. Vendor and product names
contain apostrophes; `comment` and `metadata` columns run to 1024–4096 characters and
contain newlines.

```python
sqlite3.connect('file:scm.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('scm.s3db')                          # writes only
```

**Never build SQL by string concatenation.** If an MCP SQLite server is connected, use it
instead — the SQL is unchanged, only the transport differs.

---

## 2. The two rules that apply to every insert

### 2.1 Omit `id` — always

All 26 tables are `AUTOINCREMENT` with `sqlite_sequence` seeded at 1000, so ids start at
**1001** and are never reused after a delete. Let SQLite assign, then read back with
`last_insert_rowid()` (Python: `cur.lastrowid`).

This is unlike [`crm.s3db`](../crm/crm.md), where 17 of 21 tables need an explicitly
assigned id. Do not carry that habit across.

### 2.2 Name every column — always

Never write `INSERT INTO inventory_items (item_code) VALUES (...)` and let the rest
default. On four tables the defaults are corrupt (`scm.md` §9.1):

| Table | Omitted column becomes | Consequence |
|---|---|---|
| `inventory_items` (12 cols) | text `''` | `status = 0` is **false**; `quantity` is a string in a FLOAT column; `product_id`/`storage_id` join to nothing |
| `product_categories` (4 cols) | text `NULL` (4 chars) | `parent_id IS NULL` is **false** — the category tree breaks silently |
| `item_requests` (3 cols) | text `'NULL'` (9 chars) | same |
| `item_requirements` (7 cols + `short_name`) | text `'NULL'`, and 14 apostrophes for `short_name` | same |

*Verified on a copy:* inserting one `inventory_items` row with only `item_code` set gives
`typeof(status) = 'text'` and `status = 0` evaluating false.

The habit that makes this safe is simply **listing every column of the table in the INSERT
and passing an explicit value or `NULL` for each**. The wrapper in §9 enforces it.

---

## 3. Collect the inputs

### Required — ask if not supplied

| Procedure | Required inputs |
|---|---|
| Product (§5) | `short_name`, `product_category_id` |
| Inventory item (§6) | `product_id`, `storage_id`, `quantity`, **`status`** |
| Purchase order (§7) | `vendor_id` + `vendor_name`, **`status`**, and at least one line |
| Sales order (§7) | `customer_id` + `customer_name`, **`status`**, and at least one line |
| BOM (§8) | the order it attaches to, and therefore its **`type`** (§8) |
| Item request (§10) | `short_name`, `owner_id` + `owner`, **`status`** |

**`status` is required and has no known valid value** on every document table
(`scm.md` §3.2). There is no lookup table in this database and no source enum. You cannot
insert an order without deciding what "open" is — **ask for the integer, then record it in
`scm.md` §3.2 in the same change.** This is the first thing to resolve before the module
can be used at all.

### Fixed at insert — never take these from the user

| Column | Value |
|---|---|
| `id` | **omitted** — AUTOINCREMENT assigns it (§2.1) |
| `creation_time` | now, via `strftime('%Y-%m-%d %H:%M:%S','now','localtime')` |
| `modification_time` | same value as `creation_time` at insert |
| unset integer references | `0` (provisional — `scm.md` §4) |

Use the same `YYYY-MM-DD HH:MM:SS` text form everywhere, including on the columns declared
`TIME` (`inventory_items.creation_time`/`consumption_time`, `item_requests.creation_time`)
and `DATE` (`item_requirements.start_date`/`end_date`).

---

## 4. Pre-flight checks

Run all of these before opening the write transaction. Nothing in the database enforces any
of them.

1. **Parent exists** — `SELECT 1 FROM products WHERE id = :product_id`, and likewise for
   `product_category_id`, `storage_id`, `purchase_order_id`, `sales_order_id`, `bom_id`,
   `item_request_id`.
2. **`storages` uses `wareshouse_id`**, not `warehouse_id` (`scm.md` §9.2). A query
   written with the correct spelling fails with `no such column`.
3. **STOP if an unknown code value is needed.** `status` (nine tables), `type`
   (`product_attributes`, `product_matrix_values`, `product_statistics`), `code_type`,
   `product_type`, `usage`, `sale_or_purchase`, `link_type` and the eleven `products` flags
   all have **no established domain**. Ask which integer; record the answer in `scm.md` §3
   in the same change. Never invent one, and never copy a value from `im.s3db` or `pm`
   because the ladder pattern looks similar.
4. **`boms.type` is the one exception** — it is established: `1000` for a sales-order BOM,
   `2018` for a purchase-order BOM (§8, `scm.md` §3.1).
5. **Every column is named in the INSERT** (§2.2). On the four affected tables, confirm
   after writing that `typeof()` is right — the detection query is in `scm.md` §7.
6. **Length limits.** `VARCHAR(n)` is not enforced by SQLite, so check in code:
   `products.short_name` 80 · `products.code` 128 · `products.description` 256 ·
   `inventory_items.short_name` 80 · `inventory_items.item_code` 128 ·
   `item_requests.description` **64** (note: much shorter than
   `item_requirements.description` at 255) · `purchase_orders.vendor_name` 128 ·
   `warehouses.name` 256. Too long ⇒ ask for a shorter value; put the full text in a
   `description` or `comment` column.
7. **Duplicate scan — warn, do not block:**
   ```sql
   SELECT id, short_name, code FROM products
   WHERE lower(short_name) LIKE '%' || lower(:keyword) || '%' OR code = :code;
   ```
   For **prefix** matching use `substr(col,1,n) = :prefix`, never `LIKE :prefix || '%'` —
   in SQLite `LIKE`, `_` matches any single character, which has already caused silently
   skipped records during a real import in this repo. Product codes here are full of
   underscores and hyphens, so this matters.
8. **Self-reference guard** on `product_categories.parent_id` and `product_links`: the
   parent must exist and must not be the row being created.

---

## 5. Procedure — create a product

Every column named, per §2.2. `products` has 36 columns; the ones left `NULL` here are
optional and safe to omit only because `products` is **not** one of the four broken-default
tables — but naming them is still the house habit.

```sql
BEGIN IMMEDIATE;

INSERT INTO products (
  short_name, code, code_type, description, unit_type,
  product_category_id, vendor_id,
  upc, ean, unspsc, barcode, metadata, image,
  reorder_level, lead_time, min_level, max_level, stock,
  product_type, sale_or_purchase, usage,
  wholesale_price, retail_price, special_price,
  sold_instore, store_pickup, available_online, pre_release,
  on_sale, special_offers, free_shipping, financing_offers,
  for_sale, for_purchase, for_inventory
) VALUES (
  :short_name, :code, 0, :description, :unit_type,
  :product_category_id, :vendor_id,
  NULL, NULL, NULL, :barcode, NULL, NULL,
  :reorder_level, :lead_time, :min_level, :max_level, 0,
  0, 0, 0,
  :wholesale_price, :retail_price, 0.0,
  0, 0, 0, 0,
  0, 0, 0, 0,
  0, 0, 0
);

COMMIT;
```

`stock` starts at `0` and is maintained by §6 — nothing in the schema does it for you
(`scm.md` §4). The eleven flag columns and the four `*_type` columns are set to `0` only if
the user has agreed `0` means "unset"; otherwise §4 rule 3 applies.

`vendor_id` points at **`crm.s3db` `vendors`** and cannot be validated from this file
(`scm.md` §5).

---

## 6. Procedure — receive stock (create an inventory item)

`inventory_items` is the worst-affected table for broken defaults — **all 12 of its
defaulted columns must be named** (§2.2).

```sql
BEGIN IMMEDIATE;

INSERT INTO inventory_items (
  short_name, description, item_code, barcode, serial_number,
  product_id, storage_id, quantity, unit_type,
  unit_cost, disposal_cost, status,
  creation_time, consumption_time,
  bom_detail_id, purchase_order_id
) VALUES (
  :short_name, :description, :item_code, :barcode, :serial_number,
  :product_id, :storage_id, :quantity, :unit_type,
  :unit_cost, 0.0, :status,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'), NULL,
  0, :purchase_order_id
);

-- keep the denormalised stock column true (nothing else will)
UPDATE products
SET stock = (SELECT IFNULL(SUM(quantity),0) FROM inventory_items WHERE product_id = :product_id)
WHERE id = :product_id;

COMMIT;
```

Then confirm the defaults did not bite:

```sql
SELECT id, typeof(status), typeof(quantity), typeof(product_id)
FROM inventory_items WHERE id = :new_id;
```

All three must read `integer` or `real`. A `text` means a column was omitted (§2.2).

**Consuming stock** is a `consumption_time` update, not a delete — then re-run the `stock`
recalculation above:

```sql
UPDATE inventory_items
SET consumption_time = strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
    status = :consumed_status,
    bom_detail_id = :bom_detail_id
WHERE id = :id;
```

---

## 7. Procedure — create a purchase or sales order

The two are the same statement with the party columns and detail table swapped
(`scm.md` §2.5). Purchase-order form:

```sql
BEGIN IMMEDIATE;

-- 1. the header
INSERT INTO purchase_orders (
  vendor_id, vendor_name, creation_time, modification_time,
  required_date, cancel_date, status,
  shipment_address, billing_address, bill_to, delivery_service,
  shipping_cost, tax, discount, deposit_payed,
  guid, comment, sales_person, metadata,
  bill_time, invoice_time, invoice_id, color
) VALUES (
  :vendor_id, :vendor_name,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :required_date, NULL, :status,
  :shipment_address, :billing_address, :bill_to, :delivery_service,
  :shipping_cost, :tax, :discount, 0.0,
  :guid, :comment, :sales_person, NULL,
  NULL, NULL, NULL, NULL
);

-- 2. one per line, :po_id = the id from step 1
INSERT INTO purchase_order_details (
  purchase_order_id, product_id, description, quantity, unit_cost,
  currency, exchange_rate, item_requirement_id, bom_id,
  ship_date, comment, back_ordered
) VALUES (
  :po_id, :product_id, :description, :quantity, :unit_cost,
  :currency, :exchange_rate, :item_requirement_id, 0,
  :ship_date, :comment, 0
);

COMMIT;
```

For a sales order: `sales_orders` / `sales_order_details`, `vendor_*` → `customer_*`, plus
the extra `sales_person_id` and `opportunity_id` columns (→ `crm.s3db`). For a return:
`returns` / `return_details`, which has no `item_requirement_id` or `back_ordered`.

**No header stores a total.** Unlike `crm.quotes.total_cost` there is nothing to keep in
step — order value is always computed. The query is in `scm.md` §7.

**Record the currency basis.** `currency` is per line and `exchange_rate` has no recorded
base currency (`scm.md` §4). Decide once and write it into `scm.md` §4 before the first
priced line.

---

## 8. Procedure — attach a BOM to an order

`boms.type` is the **only** code value this database establishes (`scm.md` §3.1):

| Attaching to | `boms.type` | `boms.order_id` → |
|---|---|---|
| a sales order | `1000` | `sales_orders.id` |
| a purchase order | **`2018`** | `purchase_orders.id` |

```sql
BEGIN IMMEDIATE;

INSERT INTO boms (
  type, order_id, order_guid, vendor_id, customer_name,
  creation_time, modification_time, required_date, cancel_date,
  status, shipment_address_id, delivery_service, shipping_cost,
  guid, tracking_number, comment, color
) VALUES (
  :type, :order_id, :order_guid, :vendor_id, :customer_name,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :required_date, NULL,
  :status, 0, :delivery_service, :shipping_cost,
  :guid, :tracking_number, :comment, NULL
);

INSERT INTO bom_details (
  bom_id, product_id, inventory_item_id, quantity,
  weight, length, width, height, color, currency, comment, status
) VALUES (
  :bom_id, :product_id, :inventory_item_id, :quantity,
  :weight, :length, :width, :height, :color, :currency, :comment, :status
);

COMMIT;
```

**Write `2018`, not `2000`, for a purchase-order BOM.** It looks like the copyright-year
typo that has corrupted three other places in this codebase, and it probably is — but
`LogBuilder.cpp:1263` queries `boms.type=2018`, so a row written with `2000` will never be
matched to its purchase order. If the source is ever corrected, existing rows must be
migrated in the same change (`scm.md` §3.1).

Note `boms` pairs `vendor_id` with `customer_name` (`scm.md` §9.6) — the id and the name
refer to different parties. Fill whichever matches the order you are attaching to, and say
in `comment` which you used.

---

## 9. Runnable wrapper

Verified working against a copy of `scm.s3db`. It enforces §2.2 by refusing to insert into
a broken-default table unless every affected column is named.

```python
#!/usr/bin/env python3
"""Insert helper for scm.s3db.  No top-level side effects - safe to import."""
import sqlite3, sys

DB = 'scm.s3db'

# Columns whose DEFAULT is corrupt (scm.md section 9.1) - must always be named.
BROKEN_DEFAULTS = {
    'inventory_items': {'short_name','unit_cost','item_code','description','status',
                        'quantity','storage_id','product_id','serial_number','unit_type',
                        'disposal_cost','barcode'},
    'product_categories': {'short_name','description','parent_id','avg_cost'},
    'item_requests': {'project_id','short_name','description'},
    'item_requirements': {'short_name','start_date','end_date','description','status',
                          'inventory_item_id','item_request_id','product_id'},
}
MAXLEN = {('products','short_name'):80, ('products','code'):128,
          ('products','description'):256, ('inventory_items','short_name'):80,
          ('inventory_items','item_code'):128, ('item_requests','description'):64,
          ('item_requirements','description'):255, ('purchase_orders','vendor_name'):128,
          ('sales_orders','customer_name'):128, ('warehouses','name'):256}

def insert(cur, table, row, parents=()):
    """parents: iterable of (parent_table, id_value) to verify before writing."""
    missing = BROKEN_DEFAULTS.get(table, set()) - set(row)
    if missing:
        raise ValueError("%s: these columns have corrupt DEFAULTs and must be named "
                         "explicitly: %s" % (table, ', '.join(sorted(missing))))
    for (t, c), n in MAXLEN.items():
        if t == table and row.get(c) and len(str(row[c])) > n:
            raise ValueError("%s.%s is %d chars, max %d" % (t, c, len(str(row[c])), n))
    for ptable, pid in parents:
        if pid and not cur.execute("SELECT 1 FROM %s WHERE id=?" % ptable, (pid,)).fetchone():
            raise ValueError("no such %s: %s" % (ptable, pid))

    cols = list(row)                      # every table here is AUTOINCREMENT: omit id
    cur.execute("INSERT INTO %s (%s) VALUES (%s)" % (
        table, ','.join(cols), ','.join(':' + c for c in cols)), row)
    return cur.lastrowid

def restock(cur, product_id):
    """products.stock is denormalised and nothing else maintains it (scm.md section 4)."""
    cur.execute("UPDATE products SET stock = "
                "(SELECT IFNULL(SUM(quantity),0) FROM inventory_items WHERE product_id=?) "
                "WHERE id=?", (product_id, product_id))

def main():
    now = "strftime('%Y-%m-%d %H:%M:%S','now','localtime')"
    c = sqlite3.connect(DB); c.isolation_level = None
    cur = c.cursor(); cur.execute("BEGIN IMMEDIATE")
    try:
        cat = insert(cur, 'product_categories', dict(
            short_name='Sensors', description='Flow and level sensors',
            parent_id=0, avg_cost=0.0))
        prod = insert(cur, 'products', dict(
            short_name='Flow Sensor', code='FS-1', description='DN50 flow sensor',
            unit_type='ea', product_category_id=cat, vendor_id=0,
            reorder_level=5, stock=0, wholesale_price=50.0, retail_price=90.0),
            parents=[('product_categories', cat)])
        wh = insert(cur, 'warehouses', dict(name='Oslo DC', city='Oslo', country='NO'))
        st = insert(cur, 'storages', dict(
            short_name='Rack A', wareshouse_id=wh))    # note the schema typo
        item = insert(cur, 'inventory_items', dict(
            short_name='FS-1 unit', description='', item_code='FS-1', barcode='',
            serial_number='SN-0001', product_id=prod, storage_id=st,
            quantity=10.0, unit_type='ea', unit_cost=50.0, disposal_cost=0.0,
            status=1000),                              # ASK first - scm.md section 3.2
            parents=[('products', prod), ('storages', st)])
        cur.execute("UPDATE inventory_items SET creation_time=%s WHERE id=?" % now, (item,))
        restock(cur, prod)
        cur.execute("COMMIT")
    except Exception as e:
        cur.execute("ROLLBACK")
        print("ROLLBACK - nothing written: %s" % e, file=sys.stderr)
        raise
    print("category %d, product %d, warehouse %d, storage %d, item %d"
          % (cat, prod, wh, st, item))

if __name__ == "__main__":      # never give this file top-level side effects
    main()
```

The `status=1000` above is a **placeholder for the example only** — it is not an
established code (`scm.md` §3.2). Ask before using it for real.

The `if __name__ == "__main__":` guard is mandatory, not stylistic. An unguarded import
script in this repo was once `import`ed to "dry run" it and re-executed its writes and its
backup copy for real, destroying the only pre-change snapshot.

---

## 10. Procedure — record demand (item request and requirements)

Both tables have corrupt defaults — name every column (§2.2).

```sql
BEGIN IMMEDIATE;

INSERT INTO item_requests (
  project_id, ticket_id, owner_id, owner, short_name, description, comments,
  creation_time, modification_time, status, priority, flags, metadata
) VALUES (
  :project_id, :ticket_id, :owner_id, :owner, :short_name, :description, :comments,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :status, :priority, 0, NULL
);

INSERT INTO item_requirements (
  item_request_id, product_id, inventory_item_id, short_name, description,
  start_date, end_date, status, quantity, flags, metadata, comments
) VALUES (
  :item_request_id, :product_id, 0, :short_name, :description,
  :start_date, :end_date, :status, :quantity, 0, NULL, :comments
);

COMMIT;
```

`project_id` → `pm.s3db` and `ticket_id` → `im.s3db`; neither can be validated here
(`scm.md` §5). A requirement is fulfilled when a `purchase_order_details` or
`sales_order_details` row carries its id in `item_requirement_id` — the "demand not yet
ordered" query in `scm.md` §7 finds the gap.

---

## 11. Verify and report

Read back on a **fresh** connection:

```sql
SELECT i.id, i.short_name, i.quantity, i.status,
       p.short_name AS product, s.short_name AS storage, w.name AS warehouse,
       i.creation_time
FROM inventory_items i
LEFT JOIN products   p ON p.id = i.product_id
LEFT JOIN storages   s ON s.id = i.storage_id
LEFT JOIN warehouses w ON w.id = s.wareshouse_id
WHERE i.id = :new_id;
```

Confirm, every time:

- the id is **≥ 1001**;
- `typeof()` is `integer`/`real` on every column of the four broken-default tables — the
  detection query is in `scm.md` §7 and **must return no rows**;
- creation and modification timestamps are equal and in `YYYY-MM-DD HH:MM:SS` form;
- the parents joined (a NULL `product` for a non-zero `product_id` means a bad id got
  through);
- `products.stock` matches the inventory count (`scm.md` §7);
- the integrity sweep in `scm.md` §7 still returns all zeros.

Then report the **new id**, the name, the parent, and the quantity.

---

## 12. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the valid options are. |
| An unknown code value is needed | Stop. Ask which integer. Record it in `scm.md` §3 in the same change. This will happen on the very first order. |
| A column on a broken-default table was omitted | The row is already damaged. `ROLLBACK` if still in the transaction; otherwise `UPDATE` it to the correct typed value and re-run the §7 detection query. |
| `no such column: warehouse_id` | The column is `wareshouse_id` (`scm.md` §9.2). |
| `database is locked` | Another writer holds it. Wait and retry once; do not delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. A gap in the autoincrement sequence is normal and harmless. |
| Inserted the wrong values | **`UPDATE`, never delete-and-reinsert.** Set `modification_time`. |
| Order created in error | There is no known "cancelled" status value yet (`scm.md` §3.2). Set `cancel_date` and ask the user what `status` to use — do not hard-delete. |
| Stock counts drift | Re-run the `products.stock` recalculation in §6, and the reconciliation query in `scm.md` §7. |

**Back up before any bulk or unusual write:**
`cp scm.s3db scm.s3db.$(date +%Y%m%d%H%M%S).bak` — timestamped, so a second run cannot
overwrite the only good snapshot.

---

## 13. Maintaining this file

- When a **new procedure** is worked out (returns, stock transfer between storages, a
  product-matrix load, a catalogue import), add it as a numbered section in the same
  shape: inputs → pre-flight → transaction → verification.
- **The first priority is the `status` vocabulary.** Nine tables carry one and none has a
  defined value (`scm.md` §3.2). The moment it is decided, record it in `scm.md` §3.2 and
  replace the "ask first" rule in §3 here.
- When any other **code value's meaning is learned** — `type`, `link_type`, `code_type`,
  `product_type`, the `products` flags — record it in `scm.md` §3 and update §4 here if a
  default changes.
- **If the `boms.type = 2018` typo is ever corrected in `LogBuilder.cpp`**, existing rows
  must be migrated in the same change. Note it here and in `scm.md` §3.1.
- When a **step turns out to be wrong**, correct it in place rather than appending a
  caveat — this file is meant to be followed literally.
- **Verify before documenting.** Test on a copy (`cp scm.s3db /tmp/test.s3db`), never on
  the live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-08-17 | Created from [`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against a schema-only `scm.s3db` (26 tables, 0 rows). Procedures §5–§10 and the §9 wrapper verified on a copy. Documented the corrupt `DEFAULT` clauses on four tables (§2.2, `scm.md` §9.1) after confirming by execution what they store, and the `wareshouse_id` misspelling (§4). Recorded `boms.type` 1000/2018 from `LogBuilder.cpp:1261-1263` — the only code value this database establishes. Every `status` domain remains unknown and blocks the first order. |
<footer class="copyright" />
