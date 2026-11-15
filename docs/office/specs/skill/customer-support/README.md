<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Customer Support Rep Skill

## What this skill does

Stands in for a first-line customer support agent. Listens for inbound messages from voice, chat, WhatsApp, and email adapters, identifies the customer, opens or updates a `ticket` with the right product, component, severity, and account context, answers from the documented knowledge base when the answer is clear, collects reproduction steps for bugs, and escalates anything needing human judgement — refunds, contractual matters, critical severity, unresolved bugs — to a named owner's inbox. It produces a daily ticket brief and a weekly top-issues digest. It never sends a customer message itself; it drafts, and a channel adapter sends.

See `SKILL.md` for the operating logic, `manifest.json` for the machine-readable installation contract.

## Installation

The platform installer reads `manifest.json` and performs five steps:

1. **Creates the service-account user** `skill.support` in `security.users` with `enabled = 1` and a generated API key written to the operator's `.env`.
2. **Attaches the user** to the `Enterprise.Support.Clerk` group via `security.memberships`.
3. **Grants the required rights** via `security.privileges`. Any right named in `denied_rights` — including `Ticket.Delete`, `Receivable.*`, and `Payment.*` — is explicitly revoked even if the group implies it.
4. **Registers subscriptions** in `mq.mq_subscribers` for `customer.message.received`, `release.published`, and `bookkeeping.refund.processed`, and ensures the publish queues `support.ticket.created`, `support.ticket.escalated`, `support.message.outbound`, `support.return.received`, `support.expense.logged`, and `support.daily.summary` exist with dead-letter queues.
5. **Schedules the recurring tasks** in `proc.scheduled_tasks` using the cron strings in `manifest.json` — `support.morning_brief`, `support.weekly_top_issues`, `support.csat_followup`.

Activation is a single command:

```
./bin/erp-mcp skill install customer-support
```

Deactivation is also one command — it sets `users.enabled = 0` on the service account, unsubscribes from queues, and disables scheduled tasks. The audit trail in `log.incidents` is preserved.

## Data prerequisites

The skill will refuse to start unless these are in place:

- `im.s3db` has `released_products`, `releases`, and `product_components` populated for every active product. Without components, tickets land unclassified and the weekly top-issues digest is meaningless.
- `dms.s3db` `resources` holds a usable knowledge base — articles, common-question answers, procedures. With an empty knowledge base the skill can only triage and escalate; it cannot answer.
- A `respond_within_hours` preference per `released_product_id` (`respond_within_hours.<released_product_id>`), plus the preference rows from the `preferences` block of `manifest.json` in `security.preferences` for `user_id = skill.support`. `default_owner_id` must be set — escalations have nowhere to go without it.
- At least one channel adapter publishing to `customer.message.received` and consuming `support.message.outbound`. The skill is inert without one.
- `crm.s3db` `accounts` and `contacts` populated with the phone numbers and email addresses customers actually contact from, so inbound senders resolve.

## Recommended optional connectors

These are not required, but the skill is materially more useful with them:

- **Voice gateway** with transcription that publishes the caller's number in the message properties; without it, voice calls arrive unattributed and every one escalates for identification.
- **WhatsApp Business adapter** that keeps thread identity stable, so follow-ups land on the conversation the customer started.
- **Shipping/tracking connector** (carrier API or a CSV adapter) so "where is my order" can be answered from the record rather than escalated.
- **Email adapter** that preserves `Message-ID` threading and writes the ticket number into the subject, so replies attach to the right ticket instead of creating duplicates.

## Operating notes

The skill is never the sender. Every customer-facing reply is published on `support.message.outbound`; the adapter delivers it. Drafts on tickets at or above `outbound_approval_priority` (default "high") wait in the owner's `personal_waitings` first. Raising that preference widens what goes out unreviewed — change it deliberately.

The skill cannot close a ticket. It marks `resolved-pending-confirmation` and lets the customer or a human close. It cannot set `severity = critical` or raise `priority` above "high" without approval, so a customer insisting on critical produces an owner inbox item, not a silent reclassification.

Tickets past their product's `respond_within_hours` without progress escalate automatically and appear in the morning brief. Tune SLA and staleness in `preferences` rather than in code.

## Files in this folder

- `SKILL.md` — the prompt loaded by the LLM when this skill is active.
- `manifest.json` — installation contract: user, group, rights, queues, scheduled tasks, preferences.
- `README.md` — this file.

## Risks the skill is designed to mitigate

The most damaging mistake a support skill can make is putting a wrong promise to a customer in writing. Mitigations:

1. The skill is never the sender — it drafts on `support.message.outbound` and a channel adapter delivers.
2. Drafts on high-priority tickets pass through `personal_waitings` for human approval before any adapter may send them.
3. `Receivable.*` and `Payment.*` are explicitly denied, so the skill cannot see or move money and cannot substantiate a refund promise.
4. It cannot close a ticket, set critical severity, or raise priority above "high" — those are owner decisions.
5. Complaints cannot be silently swallowed: every creation and escalation emits `log.incidents`, and `support.morning_brief` surfaces tickets that are stale or awaiting a reply.
6. Privacy leakage is bounded: the skill is scoped to the requesting customer's records and will neither confirm nor list a ticket belonging to another account.
7. Legal, regulatory, and safety mentions bypass the answer path entirely and go straight to the owner's inbox.
8. `User.*` and `Group.*` are explicitly denied, so privilege escalation is impossible, and no ticket or comment can be deleted — corrections are additive.
<footer class="copyright" />
