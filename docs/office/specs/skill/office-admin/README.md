<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Office Admin Skill

## What this skill does

Stands in for a general office administrator. Triages every inbound email and bulk-mail reply into action, informational, or spam; threads each onto the right `account` or `contact` in CRM; files attachments as `inodes` in `fs.s3db`; schedules meetings and drafts agendas; captures minutes and action items into `notes`; drafts outbound correspondence for approval; and maintains a knowledge graph in `km.s3db` linking documents, contacts, projects, and decisions so "what did we agree with Acme last quarter" returns a usable answer.

It is not an executive assistant. It does not negotiate high-judgment scheduling, does not handle sensitive correspondence, and never sends a message — it drafts, the human approves, the mail adapter sends.

See `SKILL.md` for the operating logic, `manifest.json` for the machine-readable installation contract.

## Installation

The platform installer reads `manifest.json` and performs five steps:

1. **Creates the service-account user** `skill.office` in `security.users` with `enabled = 1` and a generated API key written to the operator's `.env`.
2. **Attaches the user** to the `Enterprise.IT.Clerk` group via `security.memberships`.
3. **Grants the required rights** via `security.privileges`. Any right named in `denied_rights` is explicitly revoked even if the group implies it — notably `Inode.Delete` and `Email.Delete`.
4. **Registers subscriptions** in `mq.mq_subscribers` for `mail.inbound`, `meeting.scheduled`, and the six per-skill digests the Office Admin folds into `office.daily.digest`.
5. **Schedules the recurring tasks** in `proc.scheduled_tasks` using the cron strings in `manifest.json`: `office.morning_inbox`, `office.weekly_filing_sweep`, and `office.knowledge_graph_refresh`.

Activation is a single command:

```
./bin/erp-mcp skill install office-admin
```

Deactivation is also one command — it sets `users.enabled = 0` on the service account, unsubscribes from queues, and disables scheduled tasks. The audit trail in `log.dms` is preserved.

## Data prerequisites

The skill will refuse to start unless these are in place:

- `mail.s3db` populated by an inbound mail adapter — a POP or IMAP poller. The platform ships an example adapter. Without it the skill has no inbox to triage.
- `fs.s3db` initialized with a top-level folder structure: Vendors, Customers, Projects, Personal, Internal. The `inode_acls` must restrict `skill.office` from `Personal`.
- `km.s3db` initialized with one default graph for "office".
- A signature, default reply tone, and language preference set on the `skill.office` user's `preferences` — the `preferences` block in `manifest.json` lists all seven rows expected in `security.preferences` for `user_id = skill.office`. `signature` has no default and must be set at install.

## Recommended optional connectors

These are not required, but the skill is materially more useful with them:

- **Bulk-mail adapter** that writes campaign replies into `mail.s3db` so `bmail.list_recent_campaigns` has something to reconcile inbound replies against.
- **OCR adapter** that turns scans and photographed documents arriving over WhatsApp or email into text, so filing and vendor identification work on images as well as PDFs.
- **Meeting transcription connector** that lands recordings or transcripts against a `meetings` row, which is what the minute-taking procedure parses.
- **Calendar bridge** (CalDAV, Google, Microsoft 365) so conflict detection sees the owner's real calendar, not just `dms.meetings`.

## Operating notes

The skill is never the sender. `mail.draft_email` is the only outbound tool it holds, and every draft lands on the owner's `personal_waitings` with the recipient list and the attachment list written out explicitly. If an operator wants automatic sending, that belongs in the mail adapter under its own human-configured rules, not here.

The skill moves, tags, and archives, but never deletes. A misfile is corrected by another move. Filings inside an existing counterparty folder happen immediately; anything uncertain, and every move between top-level folders, is written to `personal_waitings` as a proposal instead.

Thresholds live in `preferences`, not in code: `confidence_threshold` governs classification, filing, and file-location answers, and `calendar_conflict_severity` decides which calendar clashes the skill refuses to resolve.

Anything recognized as personal, legal, or HR is routed to `personal_waitings` untouched — no classification, no summary, no filing, no graph arc, and nothing recorded about its content.

## Files in this folder

- `SKILL.md` — the prompt loaded by the LLM when this skill is active.
- `manifest.json` — installation contract: user, group, rights, queues, scheduled tasks, preferences.
- `README.md` — this file.

## Risks the skill is designed to mitigate

The most damaging mistake an office administrator can make is leaking confidential information through an outbound message — the wrong forward, the wrong attachment, the wrong recipient. The second is silently mis-filing an important document. The third is burying a real email in the spam folder. Mitigations:

1. The skill is never the sender. It holds no send tool, only `mail.draft_email`.
2. Every draft passes through `personal_waitings`, where the human sees the recipient list and the attachment list explicitly before approving; the skill attaches only what it was asked to attach and never forwards a thread to a recipient who was not already on it.
3. Proposed filings with an uncertain destination are written to `personal_waitings` rather than performed silently; moves between top-level folders always require confirmation.
4. Every message moved to spam is listed in `office.daily.digest`, so a false positive is visible within a day and trivially reversed — the message was moved, not deleted.
5. `Inode.Delete` and `Email.Delete` are explicitly denied, so no document or message can be destroyed by the skill.
6. `cfm.s3db` and `hrm.s3db` rights are explicitly denied, so a stray call cannot touch money or employee records; vendor invoices go to the Bookkeeper skill over `vendor.invoice.received` instead.
7. `User.*` and `Group.*` are explicitly denied, so privilege escalation is impossible.
8. Personal, legal, and HR material is routed to a human without the skill recording its content, and `inode_acls` keep the skill out of the `Personal` folder entirely.
9. Every note, meeting, message, and resource creation emits `log.dms`, so "what changed when and by whom" is answerable after the fact.
<footer class="copyright" />
