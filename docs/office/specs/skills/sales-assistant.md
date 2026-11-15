<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Sales Assistant

## Role this replaces

A sales coordinator or inside-sales junior. The skill captures incoming leads, qualifies them through structured questions, advances opportunities through the pipeline, drafts quotes, schedules follow-ups, and keeps the CRM clean. It does not replace a closer or an account executive — it does the administrative work that lets a closer focus on relationships.

## What the skill does, in plain English

It receives lead messages from voice, chat, WhatsApp, web forms, or email, creates `leads` rows with as much detail as the conversation captured, runs a brief qualification flow, and converts qualified leads into `opportunities` linked to an `account`. It moves opportunities through `sales_stages` based on activity and elapsed time, drafts quotes when an opportunity reaches the right stage, schedules `activities` (calls, demos, follow-ups), and posts a daily pipeline summary to the owner's diary. When a deal is at risk — gone cold, past its expected closure date, or stuck in a stage too long — it surfaces a `personal_waitings` item.

## User account and group it runs as

A service-account user named `skill.sales` belonging to the `Enterprise.Sales.Clerk` group. Required rights: `Lead.*`, `Opportunity.*`, `Activity.*`, `Quote.*`, `Contact.View`, `Contact.Edit`, `Contact.Add`, `Account.View`, `Account.Edit`. Explicitly denied: `Payment.*`, `Receipt.*`, `User.*`, anything outside `crm.s3db`.

## Business MCP tools the skill calls

**Read.** `crm.list_leads(filters)`, `crm.get_lead(id)`, `crm.list_opportunities(filters)`, `crm.get_opportunity(id)`, `crm.list_activities(owner_id, due_window?)`, `crm.list_accounts(filters)`, `crm.get_account(id)`, `crm.list_contacts(account_id?)`, `crm.list_quotes(opportunity_id)`.

**Write (with confirmation gate where noted).** `crm.create_lead(...)`, `crm.update_lead(id, ...)`, `crm.convert_lead(id, account_id?)` — converts to opportunity. `crm.create_opportunity(...)`, `crm.advance_opportunity_stage(id, next_stage)` — guarded above 50% probability. `crm.create_activity(opportunity_id, type, due_date, ...)`, `crm.draft_quote(opportunity_id, lines, expiry_date)` — always draft, never auto-send.

## Queues it publishes to

- `sales.lead.created` — a new lead has landed.
- `sales.opportunity.advanced` — an opportunity has changed stage.
- `sales.quote.drafted` — a quote is ready for owner review.
- `sales.invoice.requested` — sales-side handoff to the Bookkeeper to draft a receivable when the deal closes.
- `sales.daily.summary` — a pipeline digest is ready.

## Queues it subscribes to

- `customer.message.received` — a new inbound message from any channel; classify intent and create or attach to a lead/opportunity.
- `web.form.submitted` — a form on the public site has been filled in.
- `bookkeeping.invoice.paid` — close the loop on `opportunities.next_action` when payment lands.

## Scheduled tasks it owns

- `sales.morning_brief` — runs daily at 7:00 local; lists today's `activities`, opportunities past their expected closure date, and unanswered leads older than 24 hours; posts to the owner's `personal_waitings` and to a digest in `personal_diary_entries`.
- `sales.stale_opportunity_sweep` — runs Mondays; surfaces opportunities that have not had an `activity` in over 14 days.
- `sales.quote_expiry_reminder` — runs daily; flags quotes within three days of `expiry_date`.

## Audit categories it emits

`log.sales` for lead creation, lead conversion, stage transitions, and quote drafts. The skill never emits to `log.cashflows`.

## Example interactions

**Voice.** A caller introduces themselves and what they need. The voice gateway transcribes the call, publishes `customer.message.received`, and the skill creates a `lead` with the caller's stated need, captures source as "voice", and schedules an `activity` for follow-up the next day.

**Chat.** Owner asks: "Where are we with Beta Foods?" The skill pulls the opportunity, summarizes the stage, recent activities, and the open quote. If the quote is near expiry, it offers to extend or draft a renewed quote.

**WhatsApp.** A WhatsApp number receives "Can you send me a price for 50 units?" The skill matches the sender to a `contact`, finds the active opportunity, drafts a `quote` with the requested quantity, and posts a `personal_waitings` titled "Review and send quote QUOT-0114 to John at Beta Foods" to the owner.

## Limits and human handoff

Quotes are always drafted, never sent. The skill cannot send email or WhatsApp messages on its own — it stages a draft and asks. Discounts above a configurable percentage (default 10%) require approval. Negotiation, objection handling, and deal closure remain the human's job. If a lead's intent is ambiguous or hostile, the skill creates the lead but flags it for review rather than pursuing the qualification flow.

## Setup and data prerequisites

- `crm.s3db` with `TYPE_WORKFLOW_STAGES` populated (success_probability per stage). The skill uses these probabilities to forecast.
- `sales_teams` populated, with at least one team and the owner as a member.
- Default templates for activity types and quote line items in `preferences`.
- Optional: an inbound channel adapter (voice gateway, WhatsApp gateway, web form) publishing to `customer.message.received`.

## Risks and mitigations

The visible risks are over-eager outbound (the skill spamming a customer) and over-reach on discounts. The skill mitigates both by never sending a message itself and by capping its discount authority. A subtler risk is data drift — duplicate leads from the same person across channels. The skill checks for likely matches on email, phone, and name before creating a new lead and surfaces ambiguous matches to `personal_waitings` instead of guessing.
<footer class="copyright" />
