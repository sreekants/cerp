<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Platform-Tier MCP Capabilities

The platform tier is the thin layer every skill and every business tool runs through. It wraps five databases — `security.s3db`, `mq.s3db`, `proc.s3db`, `personal.s3db`, `log.s3db` — and exposes a small, generic set of MCP tools that handle authentication, authorization, asynchronous work, scheduling, human handoff, audit, and per-user preferences. Skills do not call these databases directly; they call platform tools that do.

## The five services

**Identity and access (`security.s3db`).** Every MCP session authenticates as a `users` row. Skills are users too — each skill ships with a service-account row, a group membership (e.g., `Enterprise.Distribution.Clerk` for the Stock Clerk skill), and a token. Every business tool call resolves a privilege check against the `rights`, `groups`, `memberships`, and `privileges` tables. Per-user `preferences` and global `settings` (locale, currency, SMTP, default themes) are read by skills so behavior matches the business's conventions rather than hard-coded defaults.

**Message queue (`mq.s3db`).** A durable broker built on `mq_queues` and `mq_messages` with subscribers, routing, dead-letter queues, journaling, priorities, time-to-live, response queues, and trace logs. Queues are how skills coordinate without depending on each other. A Procurement skill publishes `purchase_order.received`; a Bookkeeper skill subscribes and books the payable. Voice or WhatsApp gateways publish `customer.message.received`; the Customer Support skill picks it up. The broker is the system's nervous system; keeping skills loosely coupled through it is non-negotiable.

**Long-running tasks (`proc.s3db`).** Anything an LLM tool call cannot wait for — bulk imports, end-of-month reports, large PDF parsing, scheduled exports — gets a `scheduled_tasks` row. The MCP tool returns a task ID immediately. The task runs in the background and posts to `mq` when done.

**Per-user inbox (`personal.s3db`).** When a skill needs human attention, it writes a `personal_waitings` row for the right user. The user sees one ordered list of "things waiting on me" — across every skill and every channel. There is no separate notification system; this is the single canonical handoff. Diary entries (`personal_diary_entries`) capture skill-generated daily summaries; "someday/maybe" items (`personal_maybes`) capture deferred suggestions.

**Audit (`log.s3db`).** Six pre-sharded tables (`sales`, `projects`, `incidents`, `inventories`, `dms`, `cashflows`) record every meaningful platform action with `clsid`/`objid` (the object touched), `root_clsid`/`root_objid` (its parent — usually a project or account), the user, computer, and a description. Read-mostly tools may emit at trace level only; any write goes to the appropriate sharded log.

## The MCP tools the platform tier exposes

The platform tier ships a small, stable set of generic tools that every skill uses.

**Auth.** `auth.whoami` returns the current user, group memberships, and the rights they imply. `auth.can` answers "can I do X" without performing the action. `auth.assume` (admin-only) lets a debug session step into a service-account context.

**Queue.** `mq.publish(queue, body, properties?)` enqueues a message. `mq.subscribe(queue, subscriber)` registers a subscriber. `mq.poll(subscriber, max?)` pulls available messages. `mq.ack(message_id)` acknowledges. `mq.deadletter(message_id, reason)` moves a message to its dead-letter queue. `mq.list_queues` and `mq.queue_status` are diagnostic.

**Task queue.** `proc.schedule(name, script, settings?, ttl?)` queues a long-running task. `proc.status(task_id)` returns status and `trace_log`. `proc.cancel(task_id)` requests cancellation.

**Personal inbox.** `personal.add_waiting(owner_id, title, description, due_date?, next_action?)` is the primary human-handoff tool. `personal.list_waitings(owner_id, status?)` reads the user's open items. `personal.complete_waiting(id)` marks one done. `personal.add_diary(owner_id, title, body, category?)` writes a daily summary entry.

**Audit.** `log.emit(category, description, clsid, objid, root_clsid?, root_objid?)` records a high-level event. Skills use this for material actions; the platform also auto-emits on every privileged tool call.

**Preferences and settings.** `prefs.get(name)` returns the current user's preference. `prefs.set(name, value)` updates it. `settings.get(name)` returns a global setting (e.g., `company.name`, `mail.server`).

## Two foundational patterns the platform makes possible

**Skills are users.** Activating a skill creates a `users` row with `enabled=1`, attaches it to the matching `groups` (Sales Assistant → `Enterprise.Sales.Clerk`; Stock Clerk → `Enterprise.Distribution.Clerk`; etc.), and grants the corresponding `privileges`. The skill's authentication is its API key; its actions show up in `log.s3db` under its name. Deactivating a skill is a single update — `users.enabled = 0` — and the audit trail remains intact. This is uniform with how the system already treats human users, so the existing rights, audit, and preferences machinery applies for free.

**Async by default.** Tool calls that complete in under a second run synchronously. Anything else is enqueued. The pattern: a synchronous call returns either the answer (small read) or a `{task_id, queue}` pair (large or write-heavy work). The caller can either wait on the queue's response, poll `proc.status`, or simply walk away — the result lands in `personal_waitings` for the requester when it's done. Voice and WhatsApp callers especially benefit: the agent gets a quick acknowledgment ("got it, I'll have that in a moment") and a follow-up message when the work completes.

## Permission model

Two layers, applied in order on every business tool call:

1. **Authentication.** The caller presents an API key. The platform resolves it to a `users` row and a session.
2. **Authorization.** The platform looks up the `rights` required for the requested tool (e.g., `Invoice.Add`), walks the user's group memberships and privileges, and admits or rejects the call. AllowAll/DenyAll group rights short-circuit the lookup. Failed checks emit a denied-access entry to `log.incidents`.

Skills must declare the rights they need at install time; activation either grants those rights via group membership or refuses to install if the granted role does not include them. This stops a Stock Clerk skill from being able to issue payments, even if a developer accidentally calls a `cfm.*` tool.

## What the platform tier does not do

It does not transform data, generate text, or call LLMs. It is the substrate. Reasoning lives in the LLM client; business logic lives in the skill prompts and scripts; the platform's job is to make data, queues, tasks, inbox, and audit available cleanly and safely.
<footer class="copyright" />
