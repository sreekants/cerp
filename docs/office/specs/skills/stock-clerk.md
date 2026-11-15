<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Stock Clerk

## Role this replaces

A warehouse stock clerk or inventory control assistant. The skill keeps inventory levels accurate, watches reorder points, drafts purchase requisitions when stock runs low, processes incoming and outgoing goods, and produces stock-take variance reports. It does not replace a warehouse manager who makes purchasing strategy decisions, but it removes nearly all the day-to-day record-keeping load.

## What the skill does, in plain English

It tracks `inventory_items` against `products.reorder_level`, `min_level`, and `max_level`. When a SKU drops to or below its reorder point, it drafts an `item_request` and notifies the Procurement Officer skill via the queue. It records goods received against `purchase_orders` and goods shipped against `sales_orders`, updating the on-hand quantity in the right `storages` location. It runs periodic stock takes by walking through `inventory_items` in a `storages` row and asks the human to confirm any variances above a threshold.

## User account and group it runs as

A service-account user named `skill.stockclerk` belonging to the `Enterprise.Distribution.Clerk` group. Required rights: `Product.View`, `Product.List`, `InventoryItem.*`, `Storage.View`, `Storage.List`, `Warehouse.View`, `ItemRequest.*`, `ItemRequirement.*`, `PurchaseOrderDetail.View`, `SalesOrderDetail.View`, `Bom.View`. Explicitly denied: `PurchaseOrder.Add` (the Procurement skill owns that), anything in `cfm.s3db`, anything in `crm.s3db` writes.

## Business MCP tools the skill calls

**Read.** `scm.list_low_stock(threshold?)`, `scm.get_product(id)`, `scm.list_inventory(product_id?, storage_id?)`, `scm.get_storage(id)`, `scm.list_open_purchase_orders`, `scm.list_open_sales_orders`, `scm.get_bom(id)`.

**Write (with confirmation gate).** `scm.create_item_request(product_id, qty, project_id?)`, `scm.create_item_requirement(item_request_id, ...)`, `scm.receive_inventory(purchase_order_id, lines)` — increments inventory, posts a goods-received record. `scm.ship_inventory(sales_order_id, lines)` — decrements inventory, marks the SO line shipped. `scm.record_stock_take_variance(storage_id, product_id, expected, counted, reason)`.

## Queues it publishes to

- `inventory.low_stock` — a SKU has crossed its reorder point.
- `inventory.received` — goods received and posted.
- `inventory.shipped` — goods shipped and posted.
- `inventory.variance.detected` — a stock-take found a discrepancy.
- `inventory.daily.summary` — daily on-hand and movement digest.

## Queues it subscribes to

- `procurement.purchase_order.delivery_arrived` — physical receipt; trigger `receive_inventory`.
- `sales.sales_order.shipping_requested` — outbound shipment; trigger `ship_inventory`.
- `support.return.received` — a customer return; book it back into stock.

## Scheduled tasks it owns

- `stock.daily_low_stock_sweep` — runs daily; walks `products.reorder_level` against current `inventory_items.quantity`; publishes `inventory.low_stock` per SKU.
- `stock.weekly_cycle_count` — runs weekly; selects 5% of SKUs for a sample stock take and posts the list to a worker's `personal_waitings`.
- `stock.monthly_aging` — runs monthly; flags SKUs with no movement in over 90 days for review.

## Audit categories it emits

`log.inventories` for every increment, decrement, and variance posting. Variance entries always include the `reason` and the user (or skill) who counted.

## Example interactions

**Voice.** Owner asks the warehouse: "How many units of Product 123 do we have left?" The voice gateway routes to the Stock Clerk skill, which calls `scm.list_inventory(product_id=123)` and reports per-storage quantities.

**Chat.** "Receive PO-2046 — 50 of P-001 and 25 of P-002 arrived." The skill validates the PO, posts the receive, updates `inventory_items` in the default storage, and replies with the new on-hand totals.

**WhatsApp.** A worker sends a barcode photo. The OCR skill extracts the SKU. The Stock Clerk replies with current quantity, location, and any open POs or SOs that touch that SKU.

## Limits and human handoff

The skill drafts but does not approve purchase orders. Variance corrections above a configurable threshold (default 5% of on-hand value) require owner approval through `personal_waitings`. The skill cannot transfer between warehouses without confirmation. Negative on-hand quantities are not silently accepted — if a shipment would go negative, the skill stops and asks.

## Setup and data prerequisites

- `scm.s3db` populated with `products` (including `reorder_level`, `min_level`, `max_level`, `lead_time`).
- `warehouses` and `storages` populated with at least one row each.
- `inventory_items` opening balances loaded.
- A reorder threshold preference in `prefs` for the `skill.stockclerk` user, plus a default `storage_id` to receive into when not specified.

## Risks and mitigations

The classic risk is silently corrupting inventory accuracy — a wrong quantity, a wrong product, the wrong storage — and the error compounding over weeks. The skill mitigates this by always emitting `log.inventories` events with the before-and-after quantities, requiring human confirmation on any operation that would push on-hand negative or that exceeds the variance threshold, and running a weekly cycle count that catches drift early. Because the skill cannot approve purchase orders or post payments, the worst-case impact is restricted to inventory records that can be corrected with a counter-entry.
<footer class="copyright" />
