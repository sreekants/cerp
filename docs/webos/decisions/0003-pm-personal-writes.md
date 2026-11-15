# 0003 — First pm and personal write tools

| | |
|---|---|
| **Status** | Accepted (owner, 2026-11-09) |
| **Date** | 2026-11-09 |
| **Requirements** | MPC001-202, -207, -212, -241, -242, -247 |

## Context

The owner asked for the first write tools: to-do list items (add, modify, comment, check off), to-do lists
(add, modify, delete, description, priority) and reminders (add, rename, set status, delete). The tickets
left four questions open; the owner decided them on 2026-11-09.

## Decision

**Delete is a soft delete.** "Delete" sets `status = -1` (deleted, hidden: MPC001-163, decision 0002). No
tool issues `DELETE` (MPC001-207 requirement 2, MPC002-044). Deleting a to-do list marks the list only;
its items are left as they are and disappear from every view because their list is hidden.

**A reminder is a `personal_waitings` row.** There is no reminder table in any webos database. The reminder
tools manage the caller's waiting-fors (MPC001-242): title, `due_date`, `next_action`, `waiting_on`,
`category`, `status`. MPC001-247 (the scheduler that *produces* reminders from due items) is unchanged and
still not built; cerp sends nothing.

**A task comment is the item's own `comments` column** (VARCHAR(128)): one comment per item, set or
replaced by the tool. Threaded comments in `dms.comments` (MPC001-225) are not used for tasks yet.

**Statuses.** Items, lists and reminders all use `OPTIONS.TASK.STATUS` (`pm.md` §3.1). New rows are written
`10000` (New); "check off" writes `70000` (Completed), "uncheck" writes `10000`. A reminder status may be
any listed code. This settles the write codes for waiting-fors left open in MPC001-202 requirement 2.
To-do list priority is `OPTIONS.PRIORITY`: 9, 7, 5, 1 (`8` is never written).

**Scope.** The pm tools act on project lists and on personal lists (`project_id = 0`, MPC001-202 option a).

**Rights.**
- Project lists and their items: `TodoList.Add` / `.Edit` / `.Delete` and `TodoListItem.Add` / `.Edit`
  through `cerp.auth.authorize` (MPC001-061). Soft-deleting a list needs `TodoList.Delete`.
- Personal lists and their items: owner only, no administrator override (MPC001-243), and the caller must
  also hold the `TodoList` / `TodoListItem` right above, as for reading (`pm.my_tasks` needs `TodoListItem.View`).
- Reminders (waiting-fors): owner only, administrators included; no webos right, as for reading
  (decision 0002: webos defines none that is enforced for them).
- A soft-deleted list or reminder, or an item of one, cannot be changed: it reads as not found.

**Ownership.** `owner_id` and `owner` always come from the mapped caller (MPC001-207 requirement 3).

**Confirmation.** None of these tools is a bulk change, so none needs MPC001-064. Every call is audited by
the existing audit record (MPC001-110). The `writes` kill switch turns them all off.

## Consequences

- The C++ web UI must also hide `status = -1` lists and waiting-fors; the owner is to confirm this against
  the live screens. Until then a "deleted" list may still show in the web UI.
- `todo_list_items` inserts name `status`, `budgeted`, `estimated` and `billed` (`pm.md` §9.1).
- Procedures: `pm.INSTRUCTIONS.md` §7, `personal.INSTRUCTIONS.md`.
