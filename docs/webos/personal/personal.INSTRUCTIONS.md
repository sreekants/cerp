# `personal.s3db` — Operating Instructions

Procedures for writing to `personal.s3db`. [`personal.md`](personal.md) is authoritative on what the data
means; this file on how to write it. Decisions: MPC001-202 and
[decision 0003](../decisions/0003-pm-personal-writes.md).

> **Personal tasks are not here.** They are items of the caller's own task lists in `pm.todo_lists`
> (`project_id = 0`); follow `pm.INSTRUCTIONS.md` §7 for them.

## 1. Rules for every write

1. **Owner only.** Every statement filters on `owner_id` = the calling user. No other user,
   administrator or persona writes another user's rows (MPC001-243). A row owned by someone else is
   reported as not found.
2. `owner_id` and `owner` (display name, ≤ 80) come from the caller, never from the request.
3. Bound parameters only; never build SQL from text.
4. **No `DELETE`.** Deleting is `status = -1` (MPC001-207).
5. Status codes from `pm.md` §3.1 (`OPTIONS.TASK.STATUS`) only: `10000` New … `70000` Completed. `0` and
   NULL in old rows read as open and may be overwritten.
6. Timestamps are text, `YYYY-MM-DD HH:MM:SS`, local time.

## 2. Reminders — `personal_waitings`

A "reminder" is a waiting-for row (decision 0003). `id` is AUTOINCREMENT (the template's sequence is at
398); omit it. `title` is NOT NULL.

| Column | Value |
|---|---|
| `title` | required, ≤ 256 characters (TEXT; the limit is cerp's) |
| `due_date` | optional date |
| `next_action` | optional, ≤ 256 |
| `waiting_on` | optional, ≤ 128 |
| `category` | optional, a key of `OPTIONS.WAITING_LIST` (`personal.md` §3.1): `friends`, `family`, `work`, `life` |
| `description` | optional text |
| `status` | `10000` at insert |
| `creation_time` | now |
| `sort_order` | `MAX(sort_order) + 1` among the caller's rows |
| `guid` | a new random UUID |

```sql
BEGIN IMMEDIATE;
INSERT INTO personal_waitings (owner_id, owner, title, description, creation_time, due_date, sort_order,
  category, next_action, waiting_on, guid, status)
SELECT :owner_id, :owner, :title, :description, :now, :due_date,
  IFNULL((SELECT MAX(sort_order) FROM personal_waitings WHERE owner_id = :owner_id), 0) + 1,
  :category, :next_action, :waiting_on, :guid, 10000;
COMMIT;
```

Rename, set status, delete — the row must exist, belong to the caller and not be `-1`:

```sql
UPDATE personal_waitings SET title = :title  WHERE id = :id AND owner_id = :owner_id AND IFNULL(status, 0) <> -1;
UPDATE personal_waitings SET status = :status WHERE id = :id AND owner_id = :owner_id AND IFNULL(status, 0) <> -1;
UPDATE personal_waitings SET status = -1      WHERE id = :id AND owner_id = :owner_id AND IFNULL(status, 0) <> -1;
```

An update that changes no row means not found (or not the caller's): report not found, write nothing.

## 3. Maybes and the diary

No procedure yet (MPC001-244, MPC001-246). Do not write them.

## Change log

| Date | Change |
|---|---|
| 2026-11-09 | Created (MPC001-202 requirement 3): rules and the reminder (waiting-for) procedure, decision 0003. |
