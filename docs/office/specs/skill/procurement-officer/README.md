<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Procurement Officer Skill

## What this skill does

Stands in for a junior procurement or purchasing assistant. Listens for low-stock signals from the Stock Clerk and item requests from projects, picks a best-fit vendor from `products.vendor_id` and recent purchase history, drafts a purchase order with the right shipment and billing addresses, and asks the owner to approve it. After approval it tracks `required_date` against actual delivery, chases late vendors, and reconciles received quantities against the PO line items. It never sends a PO, never adds a vendor, and never books a bill — invoices are handed to the Bookkeeper skill.

See `SKILL.md` for the operating logic, `manifest.json` for the machine-readable installation contract.

## Installation

The platform installer reads `manifest.json` and performs five steps:

1. **Creates the service-account user** `skill.procurement` in `security.users` with `enabled = 1` and a generated API key written to the operator's `.env`.
2. **Attaches the user** to the `Enterprise.Distribution.Clerk` group via `security.memberships`.
3. **Grants the required rights** via `security.privileges` — the `PurchaseOrder`, `PurchaseOrderDetail`, and `ItemRequirement` sets plus `Vendor.View`, `Vendor.Edit`, `ItemRequest.View`, `ItemRequest.Edit`, and `Product.View`. Any right named in `denied_rights` is explicitly revoked even if the group implies it, including `Payable.Add` and the whole `Payment.*` set that the Bookkeeper owns.
4. **Registers subscriptions** in `mq.mq_subscribers` for `inventory.low_stock`, `project.item_request`, `vendor.invoice.received`, and `vendor.delivery.notification`.
5. **Schedules the recurring tasks** in `proc.scheduled_tasks` using the cron strings in `manifest.json` — the daily morning brief, the two-day vendor follow-up, and the monthly spend digest.

Activation is a single command:

```
./bin/erp-mcp skill install procurement-officer
```

Deactivation is also one command — it sets `users.enabled = 0` on the service account, unsubscribes from queues, and disables scheduled tasks. The audit trail in `log.inventories` is preserved.

```
./bin/erp-mcp skill uninstall procurement-officer
```

## Data prerequisites

The skill will refuse to start unless these are in place:

- `scm.s3db` with `products.lead_time`, `products.vendor_id`, and the product price fields populated. A product with no `vendor_id` and no purchase history cannot be sourced, and the skill will escalate rather than guess.
- `crm.s3db` `vendors` table with at least one vendor per active product, including billing address and payment terms.
- The preference rows from the `preferences` block in `manifest.json` present in `security.preferences` for `user_id = skill.procurement`. `default_shipment_address` has no usable default and must be set at install; `spend_approval_threshold` defaults to $5,000.

## Recommended optional connectors

These are not required, but the skill is materially more useful with them:

- **Vendor-portal or email-parsing adapter** publishing `vendor.invoice.received` and `vendor.delivery.notification`. Without it, delivery tracking depends on someone telling the skill that goods arrived.
- **WhatsApp or SMS gateway** so a vendor's "delayed three days" message lands as a queue event that can be matched to a vendor by sender number.
- **Carrier tracking connector** that writes `tracking_number` updates against open POs, so `procurement.vendor.late` fires on real transit data rather than on the calendar alone.

## Operating notes

Every purchase order is written as a draft and surfaced on the owner's `personal_waitings`. There is no auto-send grace period: unlike the Bookkeeper's small-value drafts, a PO is a commitment to an outside party, so nothing leaves without a human. Adjust the spend and price-change thresholds in `preferences` rather than in code.

The skill owns two queue contracts with its siblings. It publishes `procurement.purchase_order.delivery_arrived`, which the Stock Clerk subscribes to in order to receive goods into storage, and it publishes `scm.purchase_order.received`, which the Bookkeeper subscribes to in order to book the payable. Renaming either breaks a sibling skill.

Deduplication state matters. The skill keys on the originating `item_request_id` and on the `inventory.low_stock` message ID within `dedupe_window_hours`; if queue history is purged inside that window, double-ordering becomes possible again.

## Files in this folder

- `SKILL.md` — the prompt loaded by the LLM when this skill is active.
- `manifest.json` — installation contract: user, group, rights, queues, scheduled tasks, preferences.
- `README.md` — this file.

## Risks the skill is designed to mitigate

The classic procurement risk is money committed twice, or committed at the wrong price, without anyone noticing until the invoice arrives. Mitigations:

1. Double-ordering is prevented by deduplicating against the originating `item_request_id` and the `inventory.low_stock` message ID before any draft is written.
2. Stale pricing is prevented by referencing the most recent purchase order line from the same vendor for the same `product_id`; any change above 10% is flagged for owner review rather than drafted silently.
3. Vendor lock-in through habit is surfaced by the monthly spend digest, which reports per-vendor and per-category concentration to prompt periodic review.
4. Unbounded spend is capped by the approval threshold — no PO above $5,000 advances without explicit owner approval.
5. Silent vendor-list growth is impossible: `Vendor.Add` is denied, so a new supplier requires a human.
6. Financial scope creep is impossible: `Payable.Add` and `Payment.*` are denied, so the skill can only hand an invoice to the Bookkeeper, never book or pay it.
7. `User.*` and `Group.*` are explicitly denied so privilege escalation is impossible, and `.Delete` is denied on every object the skill touches so the audit trail in `log.inventories` survives corrections.
<footer class="copyright" />
