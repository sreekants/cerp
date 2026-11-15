<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Sales Assistant Skill

## What this skill does

Stands in for a junior inside-sales coordinator. Captures inbound leads from voice, chat, WhatsApp, web forms, and email; runs a brief qualification flow; advances opportunities through the pipeline; drafts quotes; schedules follow-up activities; and produces a morning brief of what needs the human's attention today.

This is the **recommended MVP skill**. It has the broadest day-one utility, requires no external connectors to be useful, and demonstrates the platform's core value (a missing role filled, the CRM staying clean) in a five-minute demo.

See `SKILL.md` for operating logic, `manifest.json` for the installation contract.

## Installation

```
./bin/erp-mcp skill install sales-assistant
```

The installer reads `manifest.json` and performs five steps:

1. Creates `skill.sales` in `security.users` with `enabled = 1`.
2. Attaches it to `Enterprise.Sales.Clerk` via `security.memberships`.
3. Grants `required_rights` and explicitly revokes `denied_rights` via `security.privileges`.
4. Registers `queues_subscribe` in `mq.mq_subscribers`.
5. Schedules `scheduled_tasks` in `proc.scheduled_tasks`.

Deactivation is a single command — it sets `users.enabled = 0`, unsubscribes from queues, and disables the scheduled tasks. The `log.sales` audit trail is preserved.

## Data prerequisites

The skill refuses to start unless these are present:

- `crm.s3db` `TYPE_WORKFLOW_STAGES` populated with at least three stages and `success_probability` values (the skill uses these to forecast).
- `crm.s3db` `TYPE_ACTIVITIES` and `TYPE_PRIORITY` populated.
- At least one `sales_teams` row, with the owner as a member.
- The four preference rows from `manifest.json` present in `security.preferences` for `user_id = skill.sales`.

The installer can seed sample workflow stages, activity types, and priorities from `seed/crm.sql` if `--with-seed` is passed.

## Recommended optional channel adapters

- **Web form adapter** — accepts POSTs from the public website's contact form and publishes `web.form.submitted`. About a day of work; unlocks the most common lead source for a small business.
- **WhatsApp Business adapter** — receives messages and publishes `customer.message.received` with `channel = "whatsapp"`. Subscribes to `sales.message.outbound` for owner-approved replies.
- **Voice gateway** (Twilio, LiveKit, Vapi) — transcribes inbound calls and publishes `customer.message.received` with `channel = "voice"` and the caller's phone number.
- **Email poller** — polls IMAP and publishes incoming customer emails; the skill responds via `sales.message.outbound`.

None of these are required. With Claude Desktop alone, the skill is usable from day one for "tell me where we are with X", "draft a quote", and "log this lead I just heard about".

## Operating notes

The skill **never sends** a message. Every outbound response is staged on `sales.message.outbound` for the channel adapter to send after the owner approves the draft on their `personal_waitings`.

The skill **always deduplicates** leads. The deduplication rules are in `SKILL.md` under "Lead deduplication rules". If two leads share an email but differ in company name, the skill asks rather than guessing.

The skill **caps its own authority on discounts**. The `discount_cap` preference (default 10%) is the maximum line-item discount it can apply without owner approval. Increase or decrease in `preferences`, not in code.

Opportunity advancement to "closed-won" or "closed-lost" is always a human action. The skill cannot mark a deal closed on its own.

## Files in this folder

- `SKILL.md` — the prompt loaded by the LLM when this skill is active.
- `manifest.json` — installation contract.
- `README.md` — this file.

## Risks the skill is designed to mitigate

**Spamming a customer.** The skill never sends a message; the channel adapter does, after human approval. Even auto-acknowledgements are drafted and reviewed.

**Over-discounting.** The discount cap is enforced before `crm.draft_quote` is called; line-level discounts above the cap require approval.

**Duplicate leads from the same person across channels.** The deduplication rules check email, phone, and name+company; ambiguous matches go to `personal_waitings` rather than being silently resolved.

**Pipeline pollution.** The skill emits `log.sales` on every stage transition and every new opportunity, so a runaway can be traced and reversed.

**Closing deals the human didn't agree to.** The skill is explicitly denied any path to "closed-won" or "closed-lost" without approval.
<footer class="copyright" />
