<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Stock Clerk Skill

## What this skill does

Stands in for a warehouse inventory control assistant. Tracks `inventory_items` against `products.reorder_level`. Records goods received against purchase orders and goods shipped against sales orders. Surfaces SKUs at or below their reorder point so the Procurement Officer skill can draft replenishment POs. Runs cycle counts and books variances with their reasons.

See `SKILL.md` for operating logic, `manifest.json` for the installation contract.

## Installation

```
./bin/erp-mcp skill install stock-clerk
```

The installer reads `manifest.json` and:

1. Creates `skill.stockclerk` in `security.users`.
2. Attaches to `Enterprise.Distribution.Clerk` via `security.memberships`.
3. Grants the required rights and explicitly revokes the denies — including `PurchaseOrder.Add`, which is the Procurement Officer's exclusive write right.
4. Registers queue subscriptions in `mq.mq_subscribers`.
5. Schedules the four recurring tasks in `proc.scheduled_tasks`.

Installation will fail if `default_receive_storage` and `default_returns_storage` preferences are not provided — the skill cannot operate without knowing where to put incoming goods.

## Data prerequisites

- `scm.s3db` `products` populated with `reorder_level`, `min_level`, `max_level`, `lead_time`, and `unit_cost`. The skill computes both reorder signals and variance value from these.
- At least one `warehouses` row and one `storages` row.
- `inventory_items` opening balances loaded. Without opening balances, the skill cannot distinguish "we have none" from "we have not counted yet".
- All six preference rows from `manifest.json` set on the service account.

The installer can seed example warehouses, storages, and a small product catalog from `seed/scm.sql` if `--with-seed` is passed.

## Schema quirks you should know

Three quirks in `scm.s3db` affect this skill and are listed in `manifest.json` under `schema_quirks`:

**`storages.wareshouse_id`** is misspelled (extra "s"). The MCP tools wrap the column transparently so the skill prompt never has to deal with it, but if you write raw SQL against this database, use the misspelled form. The index `IDX_STORAGES_WAREHOUSE_ID` is spelled correctly.

**`inventory_items.unit_cost`** and **`inventory_items.status`** are declared with `DEFAULT ''` — an empty string as the default for `FLOAT` and `INTEGER` columns. The MCP tool layer coerces empty strings to `NULL` on read. Any raw query has to do the same or it will return strings where numbers are expected.

## Recommended optional connectors

- **Barcode scanner integration.** A simple bridge that accepts a scanned SKU and quantity from a handheld scanner, posts a chat message to the platform, and lets the skill resolve and post. Two days of work.
- **Shipping label provider** (ShipStation, EasyPost). Subscribes to `inventory.shipped`, generates the label, returns the tracking number to attach back to the sales order. Most useful for outbound e-commerce orders.
- **OCR for delivery slips.** When the truck arrives with a paper packing list, a photo plus OCR produces a list of received lines for the skill to post against the PO.

None of these are required. The skill is fully functional from chat alone.

## Operating notes

The skill **never goes negative**. Any operation that would push `inventory_items.quantity` below zero stops and posts a `personal_waitings` for the human. This catches data-entry errors at the moment they happen rather than discovering them weeks later.

The skill **cannot place purchase orders**. It signals low stock by publishing `inventory.low_stock` on the queue; the Procurement Officer skill subscribes, picks a vendor, and drafts the PO. This separation of duties is enforced by `PurchaseOrder.Add` being in `denied_rights`.

The skill **records variance, not adjustment**. A stock-take entry is a record of "what we counted vs what we expected" with a `reason`. The audit trail is the source of truth; corrections happen through new entries, not by editing past ones.

Cycle counts are **a regular schedule, not an event**. The `stock.weekly_cycle_count` task picks a 5% sample of SKUs every Monday and posts the list as a `personal_waitings` for a worker. Counting drifts that take three months to discover usually represent thousands of dollars of error; weekly sampling keeps them within hundreds.

## Files in this folder

- `SKILL.md` — the prompt loaded by the LLM when this skill is active.
- `manifest.json` — installation contract, including `schema_quirks` for tooling.
- `README.md` — this file.

## Risks the skill is designed to mitigate

**Wrong-SKU receipts.** The single most common cause of inventory corruption. The skill never silently picks a "close enough" product code — ambiguous matches always go to `personal_waitings`.

**Compounding count errors.** Errors that survive for months compound. The weekly cycle count catches drift early; the monthly aging report surfaces SKUs that have not moved (often because the data says they moved when they did not).

**Silent variance.** Every variance entry requires a `reason`. The skill will not record a variance without one. If you find unexplained variance entries in `log.inventories`, the data came in through another tool, not through this skill.

**Negative on-hand.** Always blocks. Negative on-hand is almost always an error and the skill treats it as one.

**Privilege escalation into procurement.** `PurchaseOrder.Add` is explicitly denied at the rights level. Even if the LLM tries to call the tool, the platform tier rejects it and emits `log.incidents`.
<footer class="copyright" />
