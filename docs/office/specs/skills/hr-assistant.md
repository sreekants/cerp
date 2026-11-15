<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# HR Assistant

## Role this replaces

A junior HR assistant. The skill keeps employee records up to date, captures payroll inputs (regular hours, overtime, vacation, sick, commissions, deductions), tracks holidays and time-off requests, maintains a basic skills matrix, and generates reminders for birthdays, anniversaries, probation reviews, and document renewals. It does not replace an HR director, a payroll provider, or a labor-law advisor.

## What the skill does, in plain English

It owns maintenance of `hrm.s3db`'s `employees`, `employee_positions`, `payroll_entries`, `holidays`, `holiday_dates`, `skills`, and `skills_matrix`. It captures time-off requests from chat or email, validates against `holidays` and remaining balance, and either records the entry or routes the request to the owner with a recommendation. It computes weekly payroll inputs by summing `payroll_entries` per employee and posts a summary to the owner before each pay period. It surfaces lifecycle events (probation ends in 7 days, work-permit renewal in 30 days, work anniversary today) on the owner's `personal_waitings`.

## User account and group it runs as

A service-account user named `skill.hr` belonging to the `Enterprise.HumanResource.Clerk` group. Required rights: `Employee.View`, `Employee.Edit`, `EmployeePosition.View`, `PayrollEntry.*`, `Holiday.View`, `HolidayDate.View`, `Skill.*`, `SkillsMatrix.*`. Explicitly denied: `Employee.Delete`, `User.*`, `Payment.*`, anything outside `hrm.s3db` and the read-only `org.s3db` it uses for team membership.

## Business MCP tools the skill calls

**Read.** `hrm.list_employees(status?)`, `hrm.get_employee(id)`, `hrm.list_payroll_entries(employee_id?, period?)`, `hrm.list_holidays(year?)`, `hrm.list_skills_matrix(employee_id?)`, `org.list_team_members(team_id)`.

**Write (with confirmation gate where noted).** `hrm.update_employee(id, ...)` — restricted to non-sensitive fields like `description`, `emergency_contact`, `emergency_phone`, `marital_status`, `employee_position_id`. `hrm.create_payroll_entry(employee_id, type, hours/amounts, period)`. `hrm.update_payroll_entry(id, ...)`. `hrm.create_skills_matrix_entry(employee_id, skill_id, comments)`. Sensitive fields (`ssn`, `income_tax_no`, `start_date`, `termination_date`, `gender`, `nationality`, `birthday`) cannot be set or updated by the skill — they require human entry.

## Queues it publishes to

- `hr.timeoff.requested` — a new time-off request awaits approval.
- `hr.payroll.period.ready` — a pay-period payroll summary is ready for review.
- `hr.lifecycle.event` — a birthday, anniversary, probation end, or document renewal is due.
- `hr.skills.gap` — a skills-matrix review identified a gap relative to a project's needs.

## Queues it subscribes to

- `customer.message.received` (filtered) — an employee has sent a time-off request via chat or WhatsApp.
- `project.skill.required` — a project has declared a needed skill; check the matrix.
- `support.ticket.assigned` — used by the lifecycle reminders to nudge new hires past probation.

## Scheduled tasks it owns

- `hr.daily_lifecycle_sweep` — runs daily; checks every active employee for birthdays, work anniversaries, probation completion (90 days from `start_date`), and configurable document expirations.
- `hr.payroll_period_close` — runs on a configurable schedule (e.g., every other Friday); aggregates `payroll_entries` per employee, produces a summary, posts to the owner.
- `hr.weekly_skills_review` — runs Mondays; matches `skills_matrix` against active project requirements and surfaces gaps.

## Audit categories it emits

The platform tier auto-emits to `log` on every `Employee.*` and `PayrollEntry.*` action; the skill does not emit additional categories.

## Example interactions

**Voice.** "How much vacation does Ravi have left?" The skill computes balance from `payroll_entries.vacation_hours` against the configured annual entitlement and reports.

**Chat.** Employee writes "I need next Friday off." The skill confirms the date, checks `holidays` and the employee's balance, and either books a `payroll_entries` row of type "vacation" with status pending or replies that the date overlaps a public holiday and asks whether they meant a different day. The owner gets a `personal_waitings` to approve.

**WhatsApp.** "I'm sick today." The skill matches the sender's number to an `employee`, creates a `payroll_entries` row for sick hours for today, and notifies the team's manager via the queue.

## Limits and human handoff

The skill never modifies sensitive personal data. It does not run payroll — it produces a summary the owner pastes into a payroll provider or the Bookkeeper turns into payments. It does not terminate employees, change positions, or alter compensation. Time-off approvals always require human sign-off. Disciplinary matters and complaints are surfaced as `personal_waitings` and never recorded in the skill's own notes.

## Setup and data prerequisites

- `hrm.s3db` populated with active `employees`, their `employee_position_id`, and `start_date`.
- `holidays` and `holiday_dates` populated for the current and next year.
- `skills` taxonomy populated; `skills_matrix` populated for at least the active employees.
- A payroll-period schedule and entitlement balances per employee in `preferences`.

## Risks and mitigations

HR data is sensitive and the wrong update can cause real harm. The skill mitigates this by being explicitly denied write access to identity fields (`ssn`, `income_tax_no`, `birthday`, `nationality`, `gender`), by requiring human approval for every time-off and payroll period close, and by being scoped to clerical maintenance only. The platform tier's audit log makes every change reversible and traceable. Confidential conversations (complaints, grievances) are recognized through keyword and context cues and routed to `personal_waitings` for the owner without the skill recording the content.
<footer class="copyright" />
