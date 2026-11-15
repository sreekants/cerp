<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# HR Assistant Skill

## What this skill does

Stands in for a junior HR assistant. Keeps `hrm.s3db` employee records current, captures payroll inputs (regular hours, overtime, vacation, sick, commissions, deductions), validates time-off requests against public holidays and remaining balances, maintains the skills matrix, and surfaces lifecycle reminders — birthdays, work anniversaries, probation completion, document and work-permit renewals. It does not run payroll or change compensation: every time-off approval and every pay-period close goes to a human via the owner's inbox.

See `SKILL.md` for the operating logic, `manifest.json` for the machine-readable installation contract.

## Installation

The platform installer reads `manifest.json` and performs five steps:

1. **Creates the service-account user** `skill.hr` in `security.users` with `enabled = 1` and a generated API key written to the operator's `.env`.
2. **Attaches the user** to the `Enterprise.HumanResource.Clerk` group via `security.memberships`.
3. **Grants the required rights** via `security.privileges`. Any right named in `denied_rights` is explicitly revoked even if the group implies it — this is how `Employee.Delete`, `Payment.*`, `User.*`, and `Group.*` stay unreachable.
4. **Registers subscriptions** in `mq.mq_subscribers` for `customer.message.received`, `project.skill.required`, and `support.ticket.assigned`. The `customer.message.received` subscription is registered with a sender filter so only traffic matching an active employee is delivered.
5. **Schedules the recurring tasks** in `proc.scheduled_tasks` using the cron strings in `manifest.json`.

Activation is a single command:

```
./bin/erp-mcp skill install hr-assistant
```

Deactivation is also one command — it sets `users.enabled = 0` on the service account, unsubscribes from queues, and disables scheduled tasks. The platform-tier audit entries for every `Employee.*` and `PayrollEntry.*` action the skill took are preserved.

## Data prerequisites

The skill will refuse to start unless these are in place:

- `hrm.s3db` contains active rows in `employees`, each with an `employee_position_id` and a `start_date`. Probation, anniversary, and entitlement arithmetic all derive from `start_date`; an employee without one is skipped and reported.
- `holidays` and `holiday_dates` are populated for the current and the next calendar year. Without next year's dates, time-off validation silently stops working across the year boundary.
- The `skills` taxonomy is populated, and `skills_matrix` has rows for at least the active employees. An empty matrix makes `hr.weekly_skills_review` report every project requirement as a gap.
- The preference rows from the `preferences` block in `manifest.json` are present in `security.preferences` for `user_id = skill.hr`, including the payroll period length and entitlement balances.
- `org.s3db` is readable and team membership is current — it is the only source the skill uses to decide who may ask about whom.

The installer can seed the holiday calendar and the skills taxonomy from `seed/hrm.sql` if `--with-seed` is passed.

## Recommended optional connectors

These are not required, but the skill is materially more useful with them:

- **Messaging gateway** (WhatsApp, SMS, or voice) publishing to `customer.message.received` with a resolvable sender identity. Without it, time-off and sick-day capture only happens when someone types into the console — most of the skill's day-to-day value.
- **Payroll handoff** (a provider export adapter, or the Bookkeeper skill subscribed to `hr.payroll.period.ready`) so the approved period summary becomes payments without re-keying.
- **Document-expiry source** for work permits, certifications, and licences, so the lifecycle sweep has real dates to count down against.
- **Calendar connector** so approved time off and public holidays land on the team calendar, not only in `payroll_entries`.

## Operating notes

The skill writes time-off and payroll corrections with `status = pending`. Unlike the Bookkeeper skill, nothing auto-posts after a grace period: approvals always wait on a human, and the owner's `personal_waitings` is the only place those decisions are made. Adjust entitlements, period length, and lead times in `preferences` rather than in code.

Identity and compensation fields are outside the write scope entirely. `ssn`, `income_tax_no`, `start_date`, `termination_date`, `gender`, `nationality`, and `birthday` require human entry; no approval path lets the skill set them. The permitted `hrm.update_employee` fields are `description`, `emergency_contact`, `emergency_phone`, `marital_status`, and `employee_position_id` only.

Confidential conversations — complaints, grievances, disciplinary matters, health disclosures — are recognised from keyword and context cues and routed to the owner as a bare `personal_waitings` notice. The content is never written to `hrm.s3db`, a diary entry, or a comment field. Such content found recorded is a defect, not a configuration choice.

The skill never deletes records. Corrections edit or supersede the entry. The platform tier's audit log on `Employee.*` and `PayrollEntry.*` is the source of truth for "what changed when and by whom"; the skill emits no categories of its own.

## Files in this folder

- `SKILL.md` — the prompt loaded by the LLM when this skill is active.
- `manifest.json` — installation contract: user, group, rights, queues, scheduled tasks, preferences.
- `README.md` — this file.

## Risks the skill is designed to mitigate

HR data is sensitive and a wrong write causes real harm: a miscounted balance costs someone a day's pay, a mismatched sender writes one employee's absence into another's record, and a recorded grievance becomes readable by anyone with list rights. Mitigations:

1. Identity fields are unreachable: `ssn`, `income_tax_no`, `birthday`, `nationality`, `gender`, `start_date`, and `termination_date` cannot be written by the skill at all.
2. Every time-off request and every pay-period close requires explicit human approval; there is no self-approval threshold.
3. Disclosure is gated on `auth.whoami` plus `org.list_team_members` — an employee cannot read a colleague's record through the skill.
4. Confidential matters are surfaced as a notice only, with no content recorded anywhere the skill can write.
5. An unresolved sender, name, or date below the 85% confidence threshold is a hard stop, not a best guess.
6. The skill is scoped to `hrm.*` rights with `org.*` read-only; `Payment.*` is denied so it can never move money, and `User.*` and `Group.*` are denied so privilege escalation is impossible.
7. The skill cannot delete records — corrections supersede — so the platform's audit trail on every `Employee.*` and `PayrollEntry.*` action stays complete and every change reversible.
<footer class="copyright" />
