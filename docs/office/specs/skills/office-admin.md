<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Office Admin

## Role this replaces

A general office administrator or executive assistant. The skill handles the routine paper-and-email workflow that holds a small business together: incoming email triage, document filing, meeting scheduling and minute-taking, file management, basic correspondence drafting, and keeping a usable knowledge base of "where we put that thing." It does not replace an executive assistant for high-judgment scheduling negotiations or sensitive correspondence.

## What the skill does, in plain English

It triages every inbound email and bulk-mail reply: classifies into action / informational / spam, threads it onto the right `account` or `contact` in CRM, attaches relevant attachments to `inodes` in `fs.s3db`, and either responds with a stock reply (after approval) or routes the message to the right human via `personal_waitings`. It schedules meetings — finds slots, drafts an agenda from the conversation thread, and writes the resulting `meetings` row in `dms.s3db` — and after the meeting, captures minutes and action items into `notes` and feeds them to the Project Coordinator skill. It maintains a small knowledge graph in `km.s3db` linking documents, contacts, projects, and decisions so questions like "what did we agree with Acme last quarter" return a usable answer.

## User account and group it runs as

A service-account user named `skill.office` belonging to the `Enterprise.IT.Clerk` group with broad read and limited write across DMS and the file system. Required rights: `Email.View`, `Email.Edit`, `EmailFolder.View`, `Note.*`, `Meeting.*`, `Message.*`, `Comment.*`, `Resource.*`, `Inode.View`, `Inode.Add`, `Inode.Edit`, `Graph.*`, `Vertex.*`, `Arc.*`. Explicitly denied: `Inode.Delete` (file removal is a human decision), `Email.Delete`, anything in `cfm.s3db` or `hrm.s3db`.

## Business MCP tools the skill calls

**Read.** `mail.list_emails(folder?, unread?)`, `mail.get_email(id)`, `mail.list_attachments(email_id)`, `bmail.list_recent_campaigns`, `dms.list_meetings(filters)`, `dms.list_resources(query)`, `fs.find_inode(query)`, `fs.list_inodes(parent_id)`, `km.search_graph(query)`, `crm.find_contact(...)`, `crm.find_account(...)`.

**Write (with confirmation gate where noted).** `mail.move_email(id, folder_id)`, `mail.mark_read(id)`. `dms.create_meeting(...)`, `dms.update_meeting(id, agenda?, minutes?, action_items?)`, `dms.create_note(...)`, `dms.create_resource(url, title, ...)`. `fs.create_inode(parent_id, name, type, ...)` for filing attachments, `fs.update_inode(id, ...)` for renaming and reorganizing — with a confirmation gate for moves between top-level folders. `km.add_vertex(...)`, `km.add_arc(start, end, type)` for knowledge-graph maintenance. Drafting outbound email is allowed via `mail.draft_email(...)` but sending is always a human action through `personal_waitings`.

## Queues it publishes to

- `email.classified` — an inbound email has been triaged.
- `email.task.detected` — an email contains an action item; the Project Coordinator subscribes.
- `meeting.captured` — a meeting recording or transcript has been captured and is ready to be parsed.
- `office.daily.digest` — a digest of inbox state, calendar, and pending drafts.

## Queues it subscribes to

- `mail.inbound` — a new email has arrived (from the mail adapter that polls POP/IMAP and writes to `mail.s3db`).
- `meeting.scheduled` — a meeting has been booked; prepare an agenda.
- `bookkeeping.month_close.summary`, `sales.daily.summary`, `support.daily.summary`, `inventory.daily.summary`, `procurement.daily.summary`, `pmo.weekly_digest` — all the per-skill digests, which the Office Admin folds into a single `office.daily.digest`.

## Scheduled tasks it owns

- `office.morning_inbox` — runs every morning; triages the overnight inbox, drafts replies for routine items, posts the result to the owner's `personal_waitings`.
- `office.weekly_filing_sweep` — runs weekly; identifies attachments and notes that have not been filed in the right `inodes` location and proposes filings for confirmation.
- `office.knowledge_graph_refresh` — runs nightly; updates `km.s3db` arcs between recent documents, contacts, and decisions so search remains useful.

## Audit categories it emits

`log.dms` for note, meeting, message, and resource creations. The skill does not emit `log.cashflows` or `log.sales`.

## Example interactions

**Voice.** "Read me my new emails." The skill pulls `mail.list_emails(unread=true)`, summarizes the top ten by sender and subject, classifies each, and offers to draft replies for the routine ones.

**Chat.** "Where did we put the Acme master agreement?" The skill queries `km.search_graph(query="Acme master agreement")` and `fs.find_inode(query)`, returning the file path with a confidence score and a link.

**WhatsApp.** A scanned invoice arrives as an image. The skill files it under the right vendor folder in `fs.s3db`, creates a `note` linking the image to the vendor, and publishes `vendor.invoice.received` so the Bookkeeper picks it up.

## Limits and human handoff

The skill never sends an email. It drafts; the human approves; the mail adapter sends. The skill never deletes a file or an email. It moves, archives, and tags, but deletion is reserved. Calendar conflicts above a configurable severity (e.g., conflicting with a customer-meeting calendar entry) require human resolution. Anything tagged personal, legal, or HR routes straight to `personal_waitings` without further processing.

## Setup and data prerequisites

- `mail.s3db` populated by an inbound mail adapter (POP or IMAP poller). The platform ships an example adapter.
- `fs.s3db` initialized with a top-level folder structure (Vendors, Customers, Projects, Personal, Internal). The `inode_acls` should restrict the skill from `Personal`.
- `km.s3db` initialized with one default graph for "office".
- A signature, default reply tone, and language preference set on the `skill.office` user's `preferences`.

## Risks and mitigations

The most damaging mistake is leaking confidential information through an outbound message — the wrong forward, the wrong attachment, the wrong recipient. The skill mitigates this by never being the sender; every draft passes through `personal_waitings` where the human sees the recipient list and the attachment list explicitly. A second risk is silently mis-filing important documents; the skill writes proposed moves to `personal_waitings` rather than performing them silently when the destination is uncertain. A third risk is over-classifying emails as spam and burying real ones; a daily digest of "moved to spam" entries makes false positives easy to spot and reverse.
<footer class="copyright" />
