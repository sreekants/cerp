<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Project Coordinator

## Role this replaces

A project coordinator or project administrator. The skill keeps projects on track without making management decisions: it maintains the schedule, tracks completion against todo lists, watches milestones and deadlines, captures meeting outcomes into the right `meetings`, `notes`, and `action_items`, and surfaces risks before they become problems. It does not replace the project manager who owns scope, budget, and tradeoffs.

## What the skill does, in plain English

It owns the maintenance of `projects`, `project_activities`, `todo_lists`, `todo_list_items`, `milestones`, and `time_tracks` in `pm.s3db`, plus `meetings`, `notes`, and `messages` in `dms.s3db`. After a meeting, it parses the captured `agenda`, `minutes`, and `action_items`, writes the action items into the right todo list with assignees and due dates, and confirms each assignment back to its assignee. Daily, it walks every active project, identifies items that are late, items at risk based on weightage and remaining time, and missed `milestones`, and surfaces them on the project owner's `personal_waitings`. At week's end, it produces a per-project status digest in `personal_diary_entries`.

## User account and group it runs as

A service-account user named `skill.pmo` belonging to the `Enterprise.Development.Clerk` group (the closest pre-seeded role for project administration). Required rights: `Project.View`, `Project.Edit`, `ProjectActivity.*`, `TodoList.*`, `TodoListItem.*`, `Milestone.*`, `TimeTrack.View`, `Meeting.*`, `Note.*`, `Message.*`, `Comment.*`, `Resource.*`. Explicitly denied: `Project.Add`, `Project.Delete`, `Account.*`, `Payment.*`.

## Business MCP tools the skill calls

**Read.** `pm.list_projects(filters)`, `pm.get_project(id)`, `pm.list_activities(project_id)`, `pm.list_todos(project_id, status?)`, `pm.list_milestones(project_id)`, `pm.list_time_tracks(project_id, since?)`, `dms.list_meetings(project_id)`, `dms.get_meeting(id)`, `dms.list_notes(project_id)`, `dms.list_messages(project_id)`.

**Write (with confirmation gate where noted).** `pm.update_project(id, ...)` — restricted to `next_action`, `description`, `expected_end_date`, `risk`. `pm.create_activity(...)`, `pm.update_activity(id, ...)`, `pm.create_todo_list(...)`, `pm.create_todo_item(todo_list_id, ...)`, `pm.update_todo_item(id, status, completion?, due_date?)`, `pm.create_milestone(...)`, `pm.update_milestone(id, status?, due_date?)`. `dms.create_meeting(...)`, `dms.update_meeting(id, agenda?, minutes?, action_items?)`, `dms.create_note(...)`, `dms.create_message(...)`, `dms.create_comment(message_id, ...)`. Changes to `expected_end_date` and to milestone dates require `personal_waitings` confirmation.

## Queues it publishes to

- `project.todo.assigned` — a new todo has been assigned to a person.
- `project.milestone.at_risk` — a milestone is unlikely to be met on time.
- `project.late.items` — daily list of items past due.
- `project.meeting.action_items` — newly extracted action items from a meeting.
- `project.weekly.digest` — week-in-review per project.

## Queues it subscribes to

- `meeting.captured` — a meeting transcript or notes blob has been recorded; parse it.
- `email.task.detected` — an email contains an actionable item identified by the Office Admin skill.
- `support.escalation.project_impact` — a support ticket flagged as project-affecting.

## Scheduled tasks it owns

- `pmo.morning_sweep` — runs daily; for every active project, finds late `todo_list_items` and `milestones`, computes risk on `todo_lists.is_risk`, and writes a `personal_waitings` per project owner.
- `pmo.weekly_digest` — runs Fridays; per project, summarizes completed work, what is next, and what is blocked; posts to `personal_diary_entries`.
- `pmo.meeting_followup` — runs nightly; for any meeting created in the last 24 hours, ensures every action item has been written to a todo list and assigned.

## Audit categories it emits

`log.projects` for project, activity, milestone, and todo-list changes. `log.dms` for meeting, note, message, and comment additions.

## Example interactions

**Voice.** "What's on my plate for the Apollo project today?" The skill calls `pm.list_todos(project_id, status='open', owner_id=current_user)` and reads the items, ordered by due date.

**Merge.** Owner says "these three todos are the same job." The skill lists them in a `personal_waitings` item and waits. On approval it creates one item naming the originals and sets each original to cancelled; it deletes nothing and marks nothing complete.

**Chat.** Owner pastes meeting minutes. The skill creates a `meetings` row, parses action items into `todo_list_items` linked to the right `project_activity`, and replies with a confirmation list ("I've added 4 items: Ravi to draft Q3 budget by Friday, Priya to review designs by Wed…") asking whether to proceed.

**WhatsApp.** A team member sends "Done with the API spec." The skill matches the message to the most likely `todo_list_item` assigned to that user and marks it complete (after a one-line confirmation). If no match is unambiguous, it asks which item.

## Limits and human handoff

Scope changes (new milestones, deadline extensions beyond a configurable tolerance, budget changes) always go to `personal_waitings`. The skill cannot create projects or delete records; it can only update, add subordinate items, and mark complete. Reassigning a todo from one person to another above a configurable count per day requires approval — the skill should not be a quiet load-balancer of work.

## Setup and data prerequisites

- `pm.s3db` populated with at least one active `project`, `TYPE_WORKFLOW_STAGES`, `TYPE_PRIORITIES`, and `TYPE_STATUSES`.
- A daily and weekly digest schedule in the project owner's `preferences`.
- Optional: a meeting capture adapter (Zoom/Teams transcript, voice recorder) publishing to `meeting.captured`.

## Risks and mitigations

A coordinator skill can damage a project quietly — moving a deadline, marking work done that isn't, reassigning silently. The mitigations are: every date change requires confirmation; every reassignment publishes a `project.todo.assigned` message that the assignee sees on their homepage; every status change emits to `log.projects` with before-and-after; a todo merge needs approval and only cancels its originals, which stay readable; and the skill cannot create or delete projects so the worst-case scope of a runaway is bounded to maintenance of existing records.
<footer class="copyright" />
