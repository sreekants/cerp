<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Bookkeeper

## Role this replaces

A junior bookkeeper or accounting clerk. The skill records day-to-day financial transactions, keeps the chart of accounts tidy, drafts invoices and bills, applies payments, reconciles cash accounts, and produces month-end summaries. It does not replace a qualified accountant for tax filing, audit, or financial statements.

## What the skill does, in plain English

It watches incoming invoice and bill events on the queue, classifies each one against the chart of accounts, drafts the corresponding receivable or payable, and records receipts and payments as they arrive. It reconciles bank transactions against expected cash movements weekly. It opens a `personal_waitings` item for any transaction it cannot match with confidence above a threshold. Once a month, it posts a closing summary to the owner's diary and lists any open items that need a decision.

## User account and group it runs as

A service-account user named `skill.bookkeeper` belonging to the `Enterprise.Finance.Clerk` group. Required rights: `Receivable.*`, `Payable.*`, `Receipt.*`, `Payment.*`, `CashAccount.View`, `CashAccount.Edit` (for reconciliation only), `Coa.View`, `Coa.List`. Explicitly denied: `User.*`, `Group.*`, anything outside `cfm.s3db`.

## Business MCP tools the skill calls

**Read.** `cfm.list_open_receivables`, `cfm.list_open_payables`, `cfm.list_unmatched_cash_transactions`, `cfm.get_coa(code)`, `cfm.get_account_balance(coa_id, as_of?)`, `cfm.list_recent_receipts`, `cfm.list_recent_payments`, `crm.get_account(id)`, `crm.get_vendor(id)`.

**Write (with confirmation gate).** `cfm.draft_receivable(payer, lines, due_date)`, `cfm.draft_payable(payee, lines, due_date)`, `cfm.record_receipt(receivable_id, amount, method, paid_on)`, `cfm.record_payment(payable_id, amount, method, paid_on)`, `cfm.match_cash_transaction(cash_txn_id, payment_or_receipt_id)`, `cfm.post_journal_entry(coa_debits, coa_credits, description)`.

Drafts are written but flagged with `status = pending`. Posting an entry above a configurable threshold (default $1,000) requires a `personal_waitings` confirmation from the owner.

## Queues it publishes to

- `bookkeeping.invoice.drafted` — a new draft receivable is ready for review.
- `bookkeeping.bill.drafted` — a new draft payable is ready for review.
- `bookkeeping.reconciliation.done` — a weekly reconciliation pass has completed.
- `bookkeeping.month_close.summary` — the month-end summary is ready.

## Queues it subscribes to

- `crm.invoice.requested` — a sales-side request to invoice an account.
- `scm.purchase_order.received` — goods received from a vendor; book the bill.
- `cash.transaction.imported` — a new bank transaction has arrived from an import.
- `support.expense.logged` — an expense from a ticket needs booking.

## Scheduled tasks it owns

- `bookkeeper.weekly_reconciliation` — runs weekly, attempts to match every `cash_transactions` row against a payment or receipt; surfaces unmatched.
- `bookkeeper.month_end_close` — runs on the first of each month for the prior month; produces a diary entry and a list of open items in `personal_waitings`.
- `bookkeeper.aging_report` — runs Mondays; flags receivables and payables past their due dates onto the owner's homepage.

## Audit categories it emits

`log.cashflows` for every receipt, payment, and journal entry. `log.sales` for every receivable created. The platform tier auto-emits a denied-access entry on any rejected privilege check.

## Example interactions

**Voice.** Owner says: "How much do we owe Acme Supplies?" The skill calls `cfm.list_open_payables(vendor_name="Acme")` and replies with the total and the breakdown.

**Chat.** "Draft an invoice to Beta Foods for last week's order." The skill pulls the relevant sales order, drafts the receivable as a `personal_waitings` item titled "Approve invoice INV-0421 for Beta Foods — $2,140.50", and waits for approval before posting.

**WhatsApp.** A photo of a vendor bill arrives. The platform's OCR skill extracts line items and publishes `bookkeeping.bill.drafted`. The Bookkeeper subscribes, books a draft payable in `payables`, and asks for approval before scheduling payment.

## Limits and human handoff

Tax decisions, depreciation schedules, foreign-currency adjustments above a configurable size, and any journal entry that crosses retained earnings always go to `personal_waitings` for human review. The skill never finalizes the year-end close and never files anything. If a transaction cannot be classified with confidence above 85%, it goes to the inbox unposted with the skill's best guess and reasoning attached.

## Setup and data prerequisites

- `cfm.s3db` populated with at least the standard chart of accounts (`coas` and `ACCOUNT_CLASS`).
- At least one `cash_accounts` row, configured with the bank's name and account number.
- A confidence threshold and an approval threshold set in `preferences` for the `skill.bookkeeper` user.
- Optional but strongly recommended: a connector that imports bank transactions into `cfm.cash_transactions`. Without it, reconciliation runs on whatever the user has manually entered.

## Risks and mitigations

The classic bookkeeping risk is the wrong account being debited or credited at scale. The skill mitigates this by always posting drafts first, requiring approval above the threshold, scoping rights to `cfm.*` only, never having `User.*` or `Group.*` privileges, and emitting `log.cashflows` entries on every action so a reversal is straightforward. The skill cannot delete records — only mark them void — so audit trails remain intact even when corrections are made.
<footer class="copyright" />
