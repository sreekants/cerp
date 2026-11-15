<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Notifications & Triage

## Role this replaces

This skill does not replace a single role — it is the connective tissue between every other skill and the human. Without it, each skill independently writes to the owner's `personal_waitings`, the inbox grows unbounded, important items drown in routine ones, and digests overlap or contradict. The Notifications & Triage skill consumes everything that other skills want a human to see, prioritizes it, deduplicates it, batches it, and presents it as a single ordered stream.

## What the skill does, in plain English

It subscribes to every "summary" and "needs attention" queue published by other skills. It deduplicates events that refer to the same business object (e.g., the same `opportunity_id` raised by both Sales and Project Coordinator), classifies each by urgency and topic, and writes a single curated entry per item to the right user's `personal_waitings`. Every morning it produces a single `personal_diary_entries` row per user that aggregates yesterday's activity into a readable narrative. Every evening it writes a "what's on your plate tomorrow" preview. When a user clears items from their inbox, the skill learns from the patterns (auto-cleared, escalated, ignored) and adjusts thresholds for that user.

## User account and group it runs as

A service-account user named `skill.triage` belonging to the `Power Users` group with broad read across `mq.s3db`, `personal.s3db`, and `log.s3db` and write access to `personal.s3db`. Required rights: `Mq.View`, `Mq.Subscribe`, `Mq.Acknowledge`, `Personal.*` (for any user — this is the one skill that legitimately writes to other users' personal records), `Log.View`. Explicitly denied: writes to any business module (`crm`, `cfm`, `scm`, `pm`, `im`, `am`, `hrm`, `dms`, `mail`).

This skill is the only one that needs to act on behalf of multiple users; it does so under its own service-account, and every entry it writes carries `created_by = skill.triage` so the audit trail is unambiguous.

## Business MCP tools the skill calls

Almost none. It deliberately operates at the platform tier — `mq.poll`, `mq.ack`, `personal.add_waiting`, `personal.list_waitings`, `personal.add_diary`, `personal.complete_waiting`, `log.emit`. Read access to `users` (for owner resolution) and `preferences` (for per-user thresholds and digest schedules) is sufficient.

## Queues it publishes to

- `triage.morning_digest` — a per-user morning digest is ready (consumed by channel adapters that want to deliver it as a voice briefing or WhatsApp message).
- `triage.evening_preview` — a per-user evening preview.
- `triage.urgent` — an item flagged as immediately actionable by a human.

## Queues it subscribes to

The complete list of skill output queues, including but not limited to: `bookkeeping.*`, `sales.*`, `inventory.*`, `support.*`, `procurement.*`, `pmo.*`, `hr.*`, `asset.*`, `office.*`. As new skills are added, their queues are listed in the skill's manifest and the Notifications & Triage skill subscribes to them automatically.

## Scheduled tasks it owns

- `triage.morning_digest` — runs at each user's configured morning time (default 7:00 local); aggregates the prior day's events relevant to that user and writes a single `personal_diary_entries` summary plus a single `personal_waitings` titled "Today's brief".
- `triage.evening_preview` — runs at each user's configured evening time (default 18:00 local); summarizes what is queued for tomorrow.
- `triage.weekly_review` — runs Sunday evening; produces a week-in-review, suggests "someday/maybe" items to revisit (`personal_maybes`), and surfaces patterns (e.g., "you cleared 8 of 9 vendor-late notifications without acting — should I quiet them?").
- `triage.thresholds_learn` — runs nightly; reviews each user's clear/escalate/ignore patterns and proposes threshold adjustments via a `personal_maybes` entry.

## Audit categories it emits

The skill emits to whichever sharded log corresponds to the source event. A triage entry generated from a `log.cashflows` event preserves the `clsid`/`objid` so the audit chain is traceable.

## Example interactions

**Morning brief, voice.** Owner says "good morning" to a voice agent. The agent calls `personal.list_waitings(owner_id=current_user, status='open')` and reads the curated brief — three items, in priority order, with one-line context each. Items are dismissed by spoken confirmation; the dismissal calls `personal.complete_waiting(id)`.

**Inbox view, chat.** Owner opens the chat and says "what needs me today?" The skill returns the list, grouped by topic (Money, Customers, Operations, People, Office). Selecting a group expands to detail.

**Real-time alert, WhatsApp.** Stock Clerk publishes `inventory.low_stock` for a critical SKU. The skill checks the owner's `preferences` (urgency threshold, quiet hours), and if it is in-window and the item meets the threshold, it sends an immediate `triage.urgent` event that the WhatsApp adapter delivers as a message.

## Limits and human handoff

The skill never makes a business decision; it routes attention. It cannot complete or act on items — that is the human's role and the originating skill's role. It will never silently suppress an item flagged `urgent` by another skill. If subscription throughput exceeds a configurable rate (a sign that an upstream skill is misbehaving), the skill stops processing and writes a single high-urgency entry asking the owner to investigate.

## Setup and data prerequisites

- A populated `users` table with `preferences` for each user that should receive digests (morning time, evening time, quiet hours, channels enabled).
- The complete list of queues other skills publish to, registered in the skill's `manifest.json`. New skill installations update this manifest.
- A default classification taxonomy: `Money | Customers | Operations | People | Office | Personal`. This can be customized per user.

## Risks and mitigations

The biggest failure mode is over-quieting — the skill learns to suppress notifications that turn out to be important. Mitigations: (a) the `triage.urgent` channel cannot be silenced; (b) a daily metric of "items auto-suppressed" appears in the morning digest itself, so suppression is visible; (c) threshold adjustments are proposed as `personal_maybes`, never applied silently. The opposite failure — drowning the user in noise — is mitigated by aggressive deduplication and by the digest format being one entry per topic, not per event. The third risk is the skill becoming a bottleneck for cross-skill coordination; the platform tier's `mq` is durable and journaled, so triage backlog is recoverable.

## Why this skill is foundational

Without Notifications & Triage, the rest of the skill ecosystem produces an unbounded firehose. With it, the user has one inbox, one morning brief, one evening preview, and one weekly review. The platform's promise — that activating a skill replaces a missing role — depends on the human owner being able to supervise five or six active skills without being overwhelmed. This skill is what makes that supervision tractable.
<footer class="copyright" />
