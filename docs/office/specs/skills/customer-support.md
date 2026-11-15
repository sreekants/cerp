<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Customer Support Rep

## Role this replaces

A first-line customer support agent. The skill receives inbound customer questions across voice, chat, WhatsApp, and email; opens or updates `tickets` with the right product, severity, and account context; answers from documented knowledge when the answer is clear; collects reproduction steps for bugs; routes to the right human when the question exceeds its competence; and keeps the customer informed through the same channel they reached out on.

## What the skill does, in plain English

It listens on `customer.message.received` from every channel adapter. For each message it identifies the customer (matching against `accounts` and `contacts`), looks for an existing open ticket on the topic, and either updates that ticket or creates a new one. It tries to answer from the knowledge base and from the customer's own ticket history. If the answer needs human judgment — refunds, contractual matters, an unresolved bug — it escalates by writing a `personal_waitings` for the right owner and tells the customer who will follow up and when. It produces a daily ticket summary and a weekly "top issues" digest.

## User account and group it runs as

A service-account user named `skill.support` belonging to the `Enterprise.Support.Clerk` group. Required rights: `Ticket.*` (except `Ticket.Delete`), `TicketComment.*`, `TicketSubscriber.*`, `Contact.View`, `Contact.Edit`, `Account.View`, `Lead.View`. Explicitly denied: `Ticket.Delete`, `Receivable.*`, `Payment.*`.

## Business MCP tools the skill calls

**Read.** `im.list_tickets(filters)`, `im.get_ticket(id)`, `im.list_ticket_comments(ticket_id)`, `im.get_release_notes(release_id)`, `im.list_components(released_product_id)`, `crm.find_contact(phone? email? name?)`, `crm.get_account(id)`, `crm.list_recent_activities(account_id)`, `dms.search_resources(query)` — knowledge-base lookup.

**Write (with confirmation gate where noted).** `im.create_ticket(...)`, `im.update_ticket(id, ...)` — restricted to status, priority, severity, owner, comments. `im.add_comment(ticket_id, body, source)`. `im.subscribe_to_ticket(ticket_id, email)`. The skill cannot reassign priority above "high" without approval; cannot mark `severity = critical` without approval; and cannot close a ticket on the customer's behalf — only mark it `resolved-pending-confirmation`.

## Queues it publishes to

- `support.ticket.created` — a new ticket was opened.
- `support.ticket.escalated` — a ticket needs human attention.
- `support.message.outbound` — a message has been drafted for a channel adapter to send.
- `support.return.received` — the customer says they want to return goods (handed off to Stock Clerk).
- `support.daily.summary` — a digest of new and resolved tickets.

## Queues it subscribes to

- `customer.message.received` — every inbound message from voice, chat, WhatsApp, email.
- `release.published` — a new product `release` has shipped; check open tickets for matches.
- `bookkeeping.refund.processed` — close the loop on tickets where a refund was issued.

## Scheduled tasks it owns

- `support.morning_brief` — runs daily; lists open tickets older than 48 hours, escalations awaiting human reply, and any tickets where the customer responded but no one followed up.
- `support.weekly_top_issues` — clusters open and recently resolved tickets by `released_product_id` and `product_component_id`; posts a digest to `personal_diary_entries`.
- `support.csat_followup` — runs weekly; sends a satisfaction-check `personal_waitings` to the owner for tickets resolved more than 7 days ago.

## Audit categories it emits

`log.incidents` for ticket creation, escalation, and reassignment. Comments and informational updates emit at trace level only.

## Example interactions

**Voice.** A caller says: "My order didn't arrive." The voice gateway transcribes and publishes. The skill matches the caller's phone to a `contact`, finds the recent `sales_order`, sees the tracking number, and either reads the tracking status (if a connector is available) or opens a ticket linked to the order and tells the caller "I've opened ticket TKT-1042 — Maria from our team will call you back today before 5."

**Chat.** A widget on the website sends "the export button doesn't work." The skill matches the user's session to a contact, opens a `ticket` with `released_product_id` set to the active product, severity "low", and asks for the steps to reproduce.

**WhatsApp.** A customer sends "where's my refund". The skill checks the recent `payment` for a refund line, replies with the status, and if it's processed but not received, opens a ticket and escalates to the Bookkeeper queue.

## Limits and human handoff

The skill never commits to a refund, a discount, or a contractual remedy. It cannot send a message — the channel adapter does, after the message is drafted on `support.message.outbound`. Anything tagged `severity = critical` or that mentions legal, regulatory, or safety concerns goes straight to a `personal_waitings` for the owner. Tickets older than the configured "respond within" SLA without progress are escalated automatically.

## Setup and data prerequisites

- `im.s3db` with `released_products`, `releases`, and `product_components` populated for the active products.
- `dms.s3db` `resources` table populated with a knowledge base — articles, common-question answers, procedures.
- A configurable SLA per `released_product_id` in `preferences`.
- Channel adapters publishing to `customer.message.received` and consuming `support.message.outbound`.

## Risks and mitigations

The most damaging mistake a support skill can make is sending a wrong promise to a customer in writing. The skill mitigates this by never being the sender — the channel adapter sends, and `support.message.outbound` messages destined for high-priority tickets pass through `personal_waitings` for human approval first. A second risk is silently swallowing complaints; the skill emits `log.incidents` on every creation and escalation and runs the morning brief that surfaces stale tickets. A third risk is privacy leakage; the skill is strictly scoped to the requesting customer's records and cannot list other customers' tickets.
<footer class="copyright" />
