<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Asset & Facilities Coordinator

## Role this replaces

A facilities coordinator or asset administrator. The skill maintains the inventory of physical assets — equipment, vehicles, tools, facilities, infrastructure, assemblies — schedules preventive maintenance, manages bookings and reservations, dispatches work orders for repairs, and tracks each asset against its location and cost center. It does not replace a facilities manager who plans capital expenditure or negotiates leases.

## What the skill does, in plain English

It owns maintenance of `assets`, `asset_classes`, the asset-subtype tables (`equipments`, `vehicles`, `tools`, `facilities`, `infrastructures`, `assemblies`) in `am.s3db`, plus `asset_reservations` and the location-side records in `loc.s3db`. It watches `assets.next_service_date` and `expiry_date` and creates `work_orders` in `im.s3db` when service is due. It accepts asset booking requests (a meeting room, a vehicle, a piece of equipment) from any channel, checks `asset_reservations` for conflicts, and either books or proposes alternatives. It produces a monthly digest of assets nearing end of life, overdue services, and high-failure-cost items.

## User account and group it runs as

A service-account user named `skill.assets` belonging to the `Enterprise.Infrastructure.Clerk` group. Required rights: `Asset.View`, `Asset.Edit`, `AssetClass.View`, `AssetReservation.*`, `Equipment.*`, `Vehicle.*`, `Tool.*`, `Facility.*`, `Infrastructure.*`, `Assembly.*`, `WorkOrder.View`, `WorkOrder.Add`, `WorkOrder.Edit`, `Location.View`, `Site.View`, `Subdivision.View`. Explicitly denied: `Asset.Delete`, `Asset.Add` (new assets are a procurement event that flows through Procurement Officer), anything in `cfm.s3db` or `hrm.s3db`.

## Business MCP tools the skill calls

**Read.** `am.list_assets(filters)`, `am.get_asset(id)`, `am.list_assets_by_class(asset_class_id)`, `am.list_reservations(asset_id?, owner_id?, window?)`, `am.get_asset_subtype(asset_id)` — returns the subtype-specific row, `loc.get_location(id)`, `loc.list_subdivisions(site_id)`, `im.list_work_orders(asset_id)`, `im.get_work_order(id)`.

**Write (with confirmation gate where noted).** `am.update_asset(id, ...)` — restricted to `last_service_date`, `next_service_date`, `status`, `location_id`, `image`, `description`, `metadata`. Cost-related fields (`original_cost`, `replacement_cost`, `criticality`, `failure_cost_factor`) cannot be changed by the skill. `am.create_reservation(asset_id, owner_id, start_date, due_date, subject, ticket_id?)`. `am.cancel_reservation(id, reason)` requires confirmation when not the owner. `im.create_work_order(asset_id, type, priority, description, ...)`. `im.update_work_order(id, ...)` — restricted to `status`, `start_time`, `completion_time`, `priority`, `phone`.

## Queues it publishes to

- `asset.service.due` — an asset's `next_service_date` is approaching.
- `asset.reservation.confirmed` — a booking has been created.
- `asset.reservation.conflict` — a booking request conflicts; alternatives offered.
- `asset.work_order.created` — a new work order has been dispatched.
- `asset.monthly.digest` — month-end asset health summary.

## Queues it subscribes to

- `customer.message.received` (filtered) — a booking request from any channel.
- `support.ticket.physical` — a support ticket flagged as needing on-site work.
- `procurement.asset.received` — a new asset has arrived (the Procurement Officer hands off; the skill registers the asset with subtype-specific fields after human-confirmed creation).

## Scheduled tasks it owns

- `assets.daily_service_sweep` — runs daily; finds assets with `next_service_date` within a configurable window (default 14 days) and creates `work_orders`.
- `assets.weekly_reservation_sweep` — runs Mondays; surfaces unused reservations that should be released, and assets booked beyond their `expiry_date`.
- `assets.monthly_health` — runs monthly; lists assets past their expected life, those with high `failure_cost_factor`, and reservations vs. utilization.

## Audit categories it emits

`log.incidents` for work-order creation and asset status changes. The platform tier auto-emits on every privileged tool call.

## Example interactions

**Voice.** "Is the cargo van free Thursday?" The skill calls `am.list_reservations(asset_id=van_id, window="thursday")`, sees a half-day reservation in the morning, and offers an afternoon slot or proposes the second van.

**Chat.** Worker writes "the forklift is making a grinding noise." The skill matches the worker's description to a forklift asset, creates a `work_order` with priority "high" linked to the asset, and asks whether the forklift should be marked out of service in the meantime.

**WhatsApp.** A vendor sends "service complete on unit AS-7011, next service due in 90 days." The skill matches the asset by `asset_guid`, updates `last_service_date` and `next_service_date`, and posts a confirmation to the asset owner.

## Limits and human handoff

The skill cannot add or delete assets — those are physical events that belong with Procurement and the human. It cannot change financial fields. Reservations that conflict with a senior user's existing booking always require approval. Work orders flagged for safety (worker injury risk, regulatory compliance, hazardous material) escalate immediately to `personal_waitings` for the owner instead of being routed to a maintenance vendor.

## Setup and data prerequisites

- `am.s3db` populated with `assets` and the appropriate subtype rows for each asset.
- `loc.s3db` populated with sites, subdivisions, and locations.
- A service interval and a reservation lead-time policy in `preferences`.
- For vehicles: registration and VIN populated. For equipment: serial numbers populated.

## Risks and mitigations

The largest risk is assets being marked "in service" when they are unsafe to use — for example, a forklift overdue for service that the skill silently keeps booking. The skill mitigates this by (a) creating `work_orders` automatically when service is overdue, (b) refusing to confirm reservations on assets whose `next_service_date` is past unless explicitly overridden, and (c) emitting `log.incidents` on every asset status transition so an audit can reconstruct the history. The second risk is location drift — assets recorded in the wrong place — and the weekly sweep surfaces assets with no movement records and asks for a physical confirmation.
<footer class="copyright" />
