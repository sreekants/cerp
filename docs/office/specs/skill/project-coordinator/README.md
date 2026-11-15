<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Project Coordinator Skill

## What this skill does

Stands in for a project coordinator or project administrator. Maintains `projects`, `project_activities`, `todo_lists`, `todo_list_items`, `milestones`, and `time_tracks` in `pm.s3db`, plus `meetings`, `notes`, and `messages` in `dms.s3db`. Parses captured meeting minutes into assigned action items, tracks completion, walks every active project daily for late and at-risk work, and produces a per-project status digest at week's end. Every date change, every scope commitment, and every bulk reassignment goes to a human via the owner's inbox.

See `SKILL.md` for the operating logic, `manifest.json` for the machine-readable installation contract.

## Installation

The platform installer reads `manifest.json` and performs five steps:

1. **Creates the service-account user** `skill.pmo` in `security.users` with `enabled = 1` and a generated API key written to the operator's `.env`.
2. **Attaches the user** to the `Enterprise.Development.Clerk` group via `security.memberships`.
3. **Grants the required rights** via `security.privileges`. Any right named in `denied_rights` is explicitly revoked even if the group implies it — notably `Project.Add`, `Project.Delete`, `Account.*`, and `Payment.*`.
4. **Registers subscriptions** in `mq.mq_subscribers` for `meeting.captured`, `email.task.detected`, and `support.escalation.project_impact`.
5. **Schedules the recurring tasks** in `proc.scheduled_tasks` — `pmo.morning_sweep`, `pmo.weekly_digest`, and `pmo.meeting_followup` — using the cron strings in `manifest.json`.

Activation is a single command:

```
./bin/erp-mcp skill install project-coordinator
```

Deactivation is also one command — it sets `users.enabled = 0` on the service account, unsubscribes from queues, and disables scheduled tasks. The audit trail in `log.projects` and `log.dms` is preserved.

## Data prerequisites

The skill will refuse to start unless these are in place:

- `pm.s3db` contains at least one active `project` with an owner, and the type tables `TYPE_WORKFLOW_STAGES`, `TYPE_PRIORITIES`, and `TYPE_STATUSES` are populated. Without the type tables the skill cannot read or set a status, so status writes fail closed rather than guessing.
- A daily and weekly digest schedule in the project owner's `preferences`, so sweep output lands on the right person at the right hour.
- The six preference rows from the `preferences` block in `manifest.json` are present in `security.preferences` for `user_id = skill.pmo`.
- `dms.s3db` reachable for `meetings`, `notes`, and `messages`. Meeting capture degrades to chat-pasted minutes if it is missing, but action-item extraction will have nowhere to file the source record.

The installer can seed the type tables from `seed/pm.sql` if `--with-seed` is passed.

## Recommended optional connectors

These are not required, but the skill is materially more useful with them:

- **Meeting capture adapter** (Zoom, Teams, or a voice recorder) publishing transcripts or notes blobs to `meeting.captured`. Without it, minutes must be pasted into chat by hand.
- **Office Admin skill** publishing `email.task.detected`, so actionable items buried in email become todos instead of being missed.
- **Customer Support skill** publishing `support.escalation.project_impact`, so a ticket that endangers a delivery date shows up as project risk rather than staying in the support queue.
- **Notifications Triage skill** consuming `project.todo.assigned`, `project.late.items`, and `project.milestone.at_risk` for channel delivery to each assignee.

## Operating notes

The skill is a maintainer, not an author. It can update an existing project's `next_action`, `description`, `expected_end_date`, and `risk`, add subordinate activities, todo lists, items, and milestones, and mark work complete. It cannot create a project and cannot delete any record, so the worst case of a runaway run is bounded to maintenance of records that already exist.

Merging todos is available on request. The owner approves the list first; the skill then creates one item naming the originals and cancels them. Nothing is deleted or marked complete, and a merge stays inside one project.

Date changes are the sharp edge. Both `projects.expected_end_date` and milestone dates require a `personal_waitings` confirmation before the write; a slip larger than `deadline_tolerance_days` is escalated as a scope question for the project manager rather than applied. Adding a milestone is treated the same way, because a new milestone is a commitment.

Reassignment is rate-limited by `reassignments_per_day_cap` so the skill cannot quietly redistribute a team's workload. Each assignment or reassignment publishes `project.todo.assigned`, which surfaces on the assignee's homepage — the assignee always learns about it from the system, not from a surprise at standup.

Tune behaviour in `preferences` rather than in code. `match_confidence_threshold` governs how willing the skill is to match a free-text "done with X" message to a todo item; lower it and the skill guesses more, raise it and it asks more.

## Files in this folder

- `SKILL.md` — the prompt loaded by the LLM when this skill is active.
- `manifest.json` — installation contract: user, group, rights, queues, scheduled tasks, preferences.
- `README.md` — this file.

## Risks the skill is designed to mitigate

A coordinator skill can damage a project quietly — moving a deadline, marking work done that isn't, reassigning silently. Mitigations:

1. Every date change, on a project or a milestone, requires explicit confirmation in `personal_waitings`; nothing slips by default.
2. A slip beyond `deadline_tolerance_days` is reclassified as a scope change and routed to the project owner, not absorbed as maintenance.
3. Completion is recorded only from a named person's report plus a one-line confirmation, never inferred from elapsed time or weightage.
4. Every reassignment publishes `project.todo.assigned` so the assignee sees it, and the daily cap stops the skill from acting as a silent load-balancer.
5. Every status change emits `log.projects` with before-and-after values, so any single change can be identified and reversed.
6. Meeting, note, message, and comment additions emit `log.dms`, keeping the provenance of an action item traceable back to the meeting that produced it.
7. The skill is scoped to `pm.*` and `dms.*` rights only; `Account.*` and `Payment.*` are denied so it can never touch budget or cost.
8. `User.*` and `Group.*` are explicitly denied so privilege escalation is impossible.
9. `Project.Add` and every `.Delete` right are denied, bounding a runaway to maintenance of existing records.
<footer class="copyright" />
