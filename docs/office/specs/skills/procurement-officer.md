<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Procurement Officer

## Role this replaces

A junior procurement or purchasing assistant. The skill turns demand signals (low stock, item requests from projects, ad-hoc requisitions) into draft purchase orders with the right vendor, expected price, and delivery terms; tracks order acknowledgement, expected delivery, and arrival; and reconciles received goods against the PO. It does not replace a procurement manager who negotiates contracts, vets new vendors, or signs off on spend.

## What the skill does, in plain English

It listens on `inventory.low_stock` from the Stock Clerk and on the `item_requests` table for project-driven demand. For each demand it picks the best-fit vendor based on `products.vendor_id` and recent purchase history, drafts a `purchase_order` with the right shipment and billing addresses pulled from `vendors`, and posts a `personal_waitings` item to the owner asking for approval. After approval, it monitors expected `required_date` against actual delivery, chases vendors when shipments are late (via the Office Admin skill), and reconciles received quantities against PO line items when the goods arrive.

## User account and group it runs as

A service-account user named `skill.procurement` belonging to the `Enterprise.Distribution.Clerk` group, with elevated rights for purchase-order management. Required rights: `PurchaseOrder.*`, `PurchaseOrderDetail.*`, `Vendor.View`, `Vendor.Edit`, `Product.View`, `ItemRequest.View`, `ItemRequest.Edit`, `ItemRequirement.*`. Explicitly denied: `Payable.Add`, `Payment.*` (Bookkeeper owns those), `User.*`.

## Business MCP tools the skill calls

**Read.** `scm.list_item_requests(status?)`, `scm.get_item_request(id)`, `scm.list_purchase_orders(filters)`, `scm.get_purchase_order(id)`, `scm.list_purchase_order_history(vendor_id, product_id, limit?)`, `crm.get_vendor(id)`, `crm.list_vendors(filters)`, `scm.get_product(id)`.

**Write (with confirmation gate).** `scm.draft_purchase_order(vendor_id, lines, required_date, shipment_address, billing_address)`, `scm.update_purchase_order(id, ...)` — restricted to `comment`, `required_date`, `tracking_number` only. `scm.cancel_purchase_order(id, reason)` requires approval. `scm.fulfill_item_request(item_request_id, purchase_order_id)`. `scm.record_invoice_received(purchase_order_id, invoice_data)` — hands off to Bookkeeper rather than booking directly.

## Queues it publishes to

- `procurement.purchase_order.drafted` — a new draft PO is awaiting approval.
- `procurement.purchase_order.sent` — a PO has been approved and dispatched.
- `procurement.purchase_order.delivery_arrived` — physical receipt at the warehouse.
- `procurement.vendor.late` — a PO is past its `required_date` without delivery.
- `procurement.daily.summary` — pipeline of open POs and pending requests.

## Queues it subscribes to

- `inventory.low_stock` — a SKU has hit its reorder point.
- `project.item_request` — a project has requested goods.
- `vendor.invoice.received` — a vendor invoice has arrived; reconcile and hand off to Bookkeeper.
- `vendor.delivery.notification` — a tracking update from a vendor or carrier.

## Scheduled tasks it owns

- `procurement.morning_brief` — runs daily; lists open `item_requests` without a PO, draft POs awaiting approval, sent POs past their `required_date`, and delivered POs awaiting reconciliation.
- `procurement.vendor_followup` — runs every two days; surfaces any sent PO older than its `lead_time + 2` days for chase-up.
- `procurement.monthly_spend` — runs monthly; produces a per-vendor and per-category spend digest in `personal_diary_entries`.

## Audit categories it emits

`log.cashflows` is **not** used here — that is the Bookkeeper's domain. The skill emits to `log.inventories` for goods-received reconciliation, and the platform's auto-emit covers privilege checks.

## Example interactions

**Voice.** Owner asks: "Did the order from Acme arrive?" The skill calls `scm.list_purchase_orders(vendor_name="Acme", status="open")` and reads back the most recent — its tracking number, expected date, and current status.

**Chat.** Stock Clerk publishes `inventory.low_stock` for SKU P-001. The Procurement skill checks recent purchase history for P-001, picks the lowest-cost vendor with acceptable lead time, drafts a PO for the reorder quantity, and writes a `personal_waitings` titled "Approve PO-2118 to Acme Supplies — 200x P-001, $3,400, ETA 6 days" for the owner.

**WhatsApp.** A vendor sends "delivery delayed by 3 days." The skill matches the sender's number to a `vendor`, finds the open PO, updates `comment` with the delay, and posts a `personal_waitings` to the owner about the impact on dependent sales orders.

## Limits and human handoff

The skill never sends a PO; it drafts and asks. Adding a new `vendor` requires owner approval — the skill cannot grow the vendor list silently. Any PO above a configurable spend threshold (default $5,000) requires explicit owner approval even if a draft exists. Cancellations and partial fulfillment changes always go to `personal_waitings`. The skill does not enter into multi-quarter contracts or open standing orders.

## Setup and data prerequisites

- `scm.s3db` with `products.lead_time`, `vendor_id`, and price fields populated.
- `crm.s3db` `vendors` table with at least one vendor per active product.
- A spend-approval threshold and a default `shipment_address` in `preferences` for the `skill.procurement` user.
- Optional: a vendor-portal or email-parsing adapter publishing `vendor.invoice.received` and `vendor.delivery.notification`.

## Risks and mitigations

The most expensive procurement mistake is double-ordering — placing two POs against the same demand because two events fired in close succession. The skill mitigates this by deduplicating against the originating `item_request_id` and the `inventory.low_stock` message ID before drafting. The second risk is using a stale price; the skill always references the most recent purchase order line from the same vendor for the same `product_id` and flags any price change above 10% for owner review. The third risk is locking in a single vendor through habit; the monthly spend digest is structured to surface concentration and prompt periodic review.
<footer class="copyright" />
