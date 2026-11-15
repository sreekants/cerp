<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Asset & Facilities Coordinator Skill

## What this skill does

Stands in for a facilities coordinator or asset administrator. Maintains the register of physical assets — equipment, vehicles, tools, facilities, infrastructure, assemblies — and their subtype records, keeps each asset tied to a location, watches service and expiry dates, takes bookings for rooms, vehicles and equipment, and dispatches work orders when something needs repair. It does not plan capital expenditure, negotiate leases, or decide what to buy or retire, and it cannot create or delete an asset — those stay with Procurement and a human.

See `SKILL.md` for the operating logic, `manifest.json` for the machine-readable installation contract.

## Installation

The platform installer reads `manifest.json` and performs five steps:

1. **Creates the service-account user** `skill.assets` in `security.users` with `enabled = 1` and a generated API key written to the operator's `.env`.
2. **Attaches the user** to the `Enterprise.Infrastructure.Clerk` group via `security.memberships`.
3. **Grants the required rights** via `security.privileges`. Any right named in `denied_rights` — including `Asset.Add`, `Asset.Delete`, and every `.Delete` on the subtype tables — is explicitly revoked even if the group implies it.
4. **Registers subscriptions** in `mq.mq_subscribers` for `customer.message.received`, `support.ticket.physical`, and `procurement.asset.received`.
5. **Schedules the recurring tasks** in `proc.scheduled_tasks` using the cron strings in `manifest.json`: the daily service sweep, the Monday reservation sweep, and the month-start health report.

Activation is a single command:

```
./bin/erp-mcp skill install asset-facilities
```

Deactivation is also one command — it sets `users.enabled = 0` on the service account, unsubscribes from queues, and disables scheduled tasks. The audit trail in `log.incidents` is preserved, as are open reservations and work orders.

## Data prerequisites

The skill will refuse to start unless these are in place:

- `am.s3db` contains `assets` with a populated `asset_class_id` on each row, and a matching row in the appropriate subtype table (`equipments`, `vehicles`, `tools`, `facilities`, `infrastructures`, `assemblies`) for every asset. An asset with no subtype row cannot be dispatched against.
- `loc.s3db` is populated with sites, subdivisions, and locations, and every asset's `location_id` resolves to one of them.
- A service interval and a reservation lead-time policy exist in `preferences` — the five rows from the `preferences` block in `manifest.json` are present in `security.preferences` for `user_id = skill.assets`.
- Vehicles have registration and VIN populated; equipment has serial numbers populated. Without these, the skill cannot confirm which physical unit a message refers to and will escalate instead of acting.

The installer can seed the location hierarchy and asset classes from `seed/am.sql` and `seed/loc.sql` if `--with-seed` is passed.

## Recommended optional connectors

These are not required, but the skill is materially more useful with them:

- **Calendar connector** (Google, Microsoft 365) that mirrors `asset_reservations` for rooms and vehicles, so bookings made in the calendar and bookings made by the skill do not diverge.
- **Maintenance-vendor channel** — email or WhatsApp adapter that turns vendor service confirmations into `asset.service.due` acknowledgements and work-order closures.
- **Telematics or meter feed** for vehicles and high-duty equipment, so `next_service_date` can be driven by hours or kilometres rather than the calendar alone.
- **Barcode or QR scan endpoint** that resolves an asset by `asset_guid` from a phone, which removes most free-text matching ambiguity.

## Operating notes

The skill is read-heavy and writes narrowly. Of the asset record, only `last_service_date`, `next_service_date`, `status`, `location_id`, `image`, `description`, and `metadata` are writable; cost, criticality, and `failure_cost_factor` are rejected at the tool boundary, not merely discouraged.

Reservations are refused — not queued — on assets whose service is overdue. Set `block_booking_when_service_overdue` to `false` only if the business accepts that risk explicitly; the better fix is to let the daily sweep raise the work order and clear the service date.

Safety-flagged faults never reach a vendor through this skill. They land in the owner's `personal_waitings` and stay there until a human moves them. Tune `service_window_days` and `reservation_lead_time_hours` in `preferences` rather than in code.

## Files in this folder

- `SKILL.md` — the prompt loaded by the LLM when this skill is active.
- `manifest.json` — installation contract: user, group, rights, queues, scheduled tasks, preferences.
- `README.md` — this file.

## Risks the skill is designed to mitigate

The largest risk is an asset being treated as serviceable when it is unsafe to use — a forklift overdue for service that keeps getting booked. The second is location drift, where the register says one place and the asset is in another. Mitigations:

1. Work orders are created automatically when `next_service_date` falls inside `service_window_days`, so overdue service surfaces without anyone asking.
2. Reservations on assets past their `next_service_date` are refused, and an override requires explicit owner approval in `personal_waitings`.
3. Every asset status transition emits `log.incidents`, so an audit can reconstruct who returned a machine to service and on whose word.
4. Safety-flagged faults escalate to the owner instead of being routed to a maintenance vendor.
5. The weekly reservation sweep surfaces assets with no movement records and asks for a physical location confirmation.
6. `Asset.Add` and `Asset.Delete` are denied, so the register cannot gain or lose a unit without a human; financial and criticality fields are outside the skill's write scope entirely.
7. `User.*` and `Group.*` are explicitly denied, and only `am`, `loc`, and `im` are in scope, so privilege escalation and reach into `cfm.s3db` or `hrm.s3db` are impossible.
<footer class="copyright" />
