<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Bookkeeper Skill

## What this skill does

Stands in for a junior bookkeeper. Drafts customer invoices and vendor bills, records receipts and payments, reconciles bank transactions, and produces month-end summaries. Hands off any decision above the approval threshold to a human via the owner's inbox.

See `SKILL.md` for the operating logic, `manifest.json` for the machine-readable installation contract.

## Installation

The platform installer reads `manifest.json` and performs five steps:

1. **Creates the service-account user** `skill.bookkeeper` in `security.users` with `enabled = 1` and a generated API key written to the operator's `.env`.
2. **Attaches the user** to the `Enterprise.Finance.Clerk` group via `security.memberships`.
3. **Grants the required rights** via `security.privileges`. Any right named in `denied_rights` is explicitly revoked even if the group implies it.
4. **Registers subscriptions** in `mq.mq_subscribers` for each queue listed under `queues_subscribe`.
5. **Schedules the recurring tasks** in `proc.scheduled_tasks` using the cron strings in `manifest.json`.

Activation is a single command:

```
./bin/erp-mcp skill install bookkeeper
```

Deactivation is also one command — it sets `users.enabled = 0` on the service account, unsubscribes from queues, and disables scheduled tasks. The audit trail in `log.cashflows` is preserved.

## Data prerequisites

The skill will refuse to start unless these are in place:

- `cfm.s3db` contains the standard chart of accounts. At minimum, the `ACCOUNT_CLASS` table is populated with the eight top-level GAAP categories, and `coas` has rows for cash (10100), accounts receivable (11000), accounts payable (20000), and a default revenue and expense account.
- At least one row in `cfm.cash_accounts` representing the operating bank account.
- The three preference rows from the `preferences` block in `manifest.json` are present in `security.preferences` for `user_id = skill.bookkeeper`.

The installer can seed these from `seed/cfm.sql` if `--with-seed` is passed.

## Recommended optional connectors

These are not required, but the skill is materially more useful with them:

- **Bank-feed connector** that imports `cash_transactions` from Plaid, TrueLayer, MX, or a CSV adapter. Without this, reconciliation only sees transactions entered by hand.
- **OCR adapter** that turns vendor-bill images received via WhatsApp or email into `bookkeeping.bill.drafted` queue messages.
- **Accounting handoff** (QuickBooks, Xero) for businesses where the skill produces drafts and the upstream system remains the system of record.

## Operating notes

The skill writes drafts with `status = pending`. Drafts above the approval threshold appear on the owner's `personal_waitings`; drafts below it are auto-posted after a configurable grace period (default 24 hours) unless the owner intervenes. Adjust both thresholds in `preferences` rather than in code.

The skill never deletes records. Mistakes are corrected with a reversing entry. The `log.cashflows` audit trail is the source of truth for "what changed when and by whom."

## Files in this folder

- `SKILL.md` — the prompt loaded by the LLM when this skill is active.
- `manifest.json` — installation contract: user, group, rights, queues, scheduled tasks, preferences.
- `README.md` — this file.

## Risks the skill is designed to mitigate

The classic bookkeeping risk is the wrong account being debited or credited at scale. Mitigations:

1. Every write is a draft first.
2. Every post above the threshold requires explicit owner approval.
3. The skill is scoped to `cfm.*` rights only.
4. `User.*` and `Group.*` are explicitly denied so privilege escalation is impossible.
5. Every action emits `log.cashflows` so a reversal is straightforward to construct.
6. The skill cannot delete records — only mark them void — so audit trails survive corrections.
<footer class="copyright" />
