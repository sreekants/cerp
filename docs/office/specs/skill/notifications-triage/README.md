<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Notifications & Triage Skill

## What this skill does

Stands in for no single role — it is the connective tissue between every other skill and the human. It subscribes to every summary and needs-attention queue the other skills publish, deduplicates events that refer to the same business object, classifies each by topic and urgency, and writes a single curated entry per item to the right user's `personal_waitings`. It assembles one morning digest, one evening preview, and one weekly review per user, and learns from what each user clears, escalates, or ignores — proposing threshold changes rather than applying them.

Without this skill, every other skill writes to the owner's inbox independently, digests overlap, and important items drown in routine ones. With it, the owner has one inbox.

See `SKILL.md` for the operating logic, `manifest.json` for the machine-readable installation contract.

## Installation

The platform installer reads `manifest.json` and performs five steps:

1. **Creates the service-account user** `skill.triage` in `security.users` with `enabled = 1` and a generated API key written to the operator's `.env`.
2. **Attaches the user** to the `Power Users` group via `security.memberships`.
3. **Grants the required rights** via `security.privileges` — `Mq.*` read and acknowledge, `Personal.*` write, `Log.View`, and read on `users`, `preferences` and `settings`. Any right named in `denied_rights` is explicitly revoked even if the group implies it, which is what keeps this broadly-privileged account out of every business module.
4. **Registers subscriptions** in `mq.mq_subscribers` for each queue listed under `queues_subscribe`. This list grows as skills are installed; re-running the install re-syncs it.
5. **Schedules the recurring tasks** in `proc.scheduled_tasks` using the cron strings in `manifest.json` — morning digest, evening preview, weekly review, and the nightly threshold-learning pass.

Activation is a single command:

```
./bin/erp-mcp skill install notifications-triage
```

Deactivation is also one command — it sets `users.enabled = 0` on the service account, unsubscribes from queues, and disables scheduled tasks. Existing `personal_waitings` rows and the audit trail are preserved; the queues simply accumulate until the skill is re-enabled or another consumer drains them.

## Data prerequisites

The skill will refuse to start unless these are in place:

- A populated `users` table, with a `preferences` row per user who should receive digests — at minimum `morning_time`, `evening_time`, `quiet_hours`, and `channels_enabled`.
- The complete list of queues the other installed skills publish to, registered under `queues_subscribe` in `manifest.json`. New skill installations update this manifest; a queue that is not listed is a queue whose events nobody triages.
- The ten preference rows from the `preferences` block in `manifest.json`, present in `security.preferences` for `user_id = skill.triage` as defaults.
- A classification taxonomy. The default is `Money | Customers | Operations | People | Office | Personal` and can be overridden per user.

## Recommended optional connectors

These are not required, but the skill is materially more useful with them:

- **Voice adapter** that consumes `triage.morning_digest` and reads the brief aloud, and calls `personal.complete_waiting` on spoken dismissal. This is the intended primary surface for the morning brief.
- **WhatsApp or SMS adapter** that consumes `triage.urgent` for in-window, above-threshold items, and `triage.evening_preview` for the nightly plate.
- **Calendar connector** so the evening preview can place tomorrow's items against tomorrow's actual meetings rather than listing them flat.

## Operating notes

The skill operates almost entirely at the platform tier — `mq.poll`, `mq.ack`, `personal.*`, `log.emit`, `prefs.get`. It calls essentially no business MCP tools, by design. That is what makes it safe to grant it write access to every user's personal records.

It is the only skill that legitimately writes to other users' `personal.s3db` rows. Every entry carries `created_by = skill.triage`, so "who put this in my inbox" always has an unambiguous answer, and the source event's `clsid`/`objid` is preserved so the chain back to the original business action is intact.

Tune behaviour in `preferences`, not in code. `urgency_threshold` and `quiet_hours` control what interrupts; `dedup_window_minutes` and `max_items_per_digest` control volume; `throughput_limit_per_hour` is the circuit breaker for a misbehaving upstream skill.

## Files in this folder

- `SKILL.md` — the prompt loaded by the LLM when this skill is active.
- `manifest.json` — installation contract: user, group, rights, queues, scheduled tasks, preferences.
- `README.md` — this file.

## Risks the skill is designed to mitigate

The classic triage risk is over-quieting — the skill learns to suppress a class of notification that turns out to matter. Mitigations:

1. The `triage.urgent` channel cannot be silenced by any threshold, quiet-hour window, or learned pattern.
2. A count of items auto-suppressed appears in the morning digest itself, so suppression is always visible to the person it affects.
3. Threshold adjustments are proposed as `personal_maybes` entries and applied only on explicit acceptance — never silently.
4. Below `confidence_threshold`, an item is surfaced as unclassified rather than filed or suppressed. The skill fails toward noise, not silence.

The opposite risk — drowning the owner — is mitigated by aggressive deduplication on `clsid`/`objid` and by the digest being one entry per topic rather than one per event.

The third risk is triage becoming a bottleneck for cross-skill coordination. The platform tier's `mq` is durable and journaled, so a triage backlog is recoverable rather than lost; and if subscription throughput exceeds `throughput_limit_per_hour`, the skill stops and raises a single high-urgency entry naming the suspected upstream skill instead of grinding through a firehose.

Finally, scope: the skill holds no write rights on `crm`, `cfm`, `scm`, `pm`, `im`, `am`, `hrm`, `dms`, or `mail`, and `User.*` and `Group.*` are explicitly denied, so the one account with broad personal-record access cannot touch a business record or escalate its own privileges.
<footer class="copyright" />
