# `pm.s3db` — Operating Instructions

Step-by-step procedures for writing to `pm.s3db`. Written for a Claude agent working over
MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`pm.md`](pm.md) is the schema specification — column meanings, code
values, general write rules. This file is the *procedure*. When the two disagree, `pm.md` is
authoritative on **what the data means**; this file is authoritative on **how to perform the
operation**.

> ### ⚠ Four things to know before you write anything
>
> **1. Write status codes from `pm.md` §3.1 only.** `10000` (New) for new rows; the full
> ladder (`10000` New … `70000` Completed, `-1` deleted) comes from `lang.en.s3db` (MPC001-201,
> decision 0003). Never write a code that is not in that table.
>
> **2. `todo_list_items` has four corrupt defaults.** `status`, `budgeted`, `estimated` and
> `billed` all write *text* into numeric columns (`pm.md` §9.1). **Name every column** on
> that table.
>
> **3. `expenses` requires eight columns.** It is the most constrained table in the
> directory (§3).
>
> **4. Ids start in two different places**, and `projects` — the hub — is on the low side
> (§2).
>
> Everything below was verified against a *copy*, never against real use. All 14 tables are
> empty.

---

## 1. Environment

`sqlite3` CLI 3.45.1 is on `PATH`. Use it for reads and simple literal writes:

```bash
sqlite3 -readonly pm.s3db "SELECT id, name, stage FROM projects ORDER BY id;"
```

For anything inserting **user-supplied text** — a project description, a to-do list body, a
template `source` — use Python's bundled driver with **bound parameters**.
`todo_lists.description` is VARCHAR(4096) and `projects.name`/`description` and
`project_templates.source` are unbounded TEXT.

```python
sqlite3.connect('file:pm.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('pm.s3db')                          # writes only
```

**Never build SQL by string concatenation.**

One SQLite-specific trap: **`projects.return` is a reserved word.** Always write it quoted
as `"return"` (`pm.md` §9.5).

---

## 2. The id rules

Three behaviours in one database (`pm.md` §4), all verified:

| Tables | `id` handling | First id |
|---|---|---|
| `expenses`, `milestones`, `project_activities`, `project_configurations`, `time_tracks` | **Omit `id`** — AUTOINCREMENT, sequence seeded at 1000 | **1001** |
| **`projects`**, `todo_lists`, `todo_list_items`, `project_templates` | **Omit `id`** — AUTOINCREMENT, no sequence row | **1** |
| the five `TYPE_*` tables | **Supply `id` explicitly** — not AUTOINCREMENT | chosen deliberately |

Read an AUTOINCREMENT id back with `last_insert_rowid()` (Python: `cur.lastrowid`).

*Verified:* a first `projects` insert gets id `1` while its first milestone gets `1001`. So
**a child row will carry a higher id than its parent project.** Nothing breaks; just never
infer a table or an age from an id's magnitude.

The `TYPE_*` tables are a vocabulary — their ids *are* the codes — so AUTOINCREMENT would be
wrong there. Supply the number the user chooses, and record it in `pm.md` §3 in the same
change.

Every database in this directory differs on this: `im`/`scm` from 1001, `crm` mostly
explicit, `cfm` and `dms` from 1 with resumption, `am` from 10001, `pm` split. **Always
check `sqlite_sequence` first.**

---

## 3. Collect the inputs

### Required — ask if not supplied

| Procedure | Required inputs |
|---|---|
| Project (§5) | `name`, `owner_id` + `owner` |
| Activity (§6) | `project_id`, `description` (there is no title column) |
| Milestone (§6) | `project_id`, `title`, `due_date` |
| To-do list (§7) | `project_id`, `title` |
| To-do item (§7) | `todo_list_id`, `description` |
| Time track (§8) | **`project_id`**, **`hours`** — both NOT NULL |
| Expense (§8) | **all eight**: `project_id`, `owner_id`, `owner`, `amount`, `logged_on`, `business_object_type`, `business_object_id`, `note` |

**`expenses` is the strictest table in the directory** — eight NOT NULL columns with no
defaults (`pm.md` §2.5). In particular `business_object_type` and `business_object_id` are
mandatory, so **every expense must name the odesk object it is charged to**, even though
`project_id` is also required. Ask which object; the type codes are in `pm.md` §3.3.

`owner_id`/`owner` are required in practice everywhere: both, or neither. Take the id **and**
the exact display-name spelling from the user — the user directory is empty everywhere
(`pm.md` §5), so nothing can be looked up.

### Fixed at insert — never take these from the user

| Column | Value |
|---|---|
| `id` | omitted, or supplied for `TYPE_*` (§2) |
| `creation_date` / `creation_time` / `logged_on` | now, via `strftime('%Y-%m-%d %H:%M:%S','now','localtime')` |
| `status` on a **new** activity / milestone / to-do item | **`10000`** (`pm.md` §3.1) |
| unset integer references | `0` (provisional — `pm.md` §4) |

**Check the timestamp column name per table** — this database is inconsistent:

| `creation_date` | `creation_time` | `logged_on` | none |
|---|---|---|---|
| `projects` | `todo_lists`, `todo_list_items` | `time_tracks`, `expenses` | `milestones`, `project_activities`, `project_configurations`, `project_templates` |

---

## 4. Pre-flight checks

Run all of these before opening the write transaction. Nothing in the database enforces most
of them.

1. **NOT NULL columns are supplied.** These reject the insert outright:
   `expenses.{project_id, owner_id, owner, amount, logged_on, business_object_type,
   business_object_id, note}` · `time_tracks.{project_id, hours}` ·
   `project_templates.{title, source_type, source}` ·
   `TYPE_ACTIVITIES.name`, `TYPE_PRIORITIES.name`, `TYPE_STATUSES.name`,
   `TYPE_WORKFLOW_STAGES.name`.
2. **Every column is named on `todo_list_items`** (§7). Its four defaults write text into
   numeric columns — the detection query is in `pm.md` §7 and must return nothing.
3. **Parent exists** — `SELECT 1 FROM projects WHERE id = :project_id`, and likewise
   `project_activities.id` before a to-do list attaches to one, and `todo_lists.id` before
   an item.
4. **No self-parent** on `projects`: `parent_id <> id`. Nothing prevents it and it makes the
   recursive tree query in `pm.md` §7 loop.
5. **Write only listed codes.** Status, stage and priority codes come from `lang.en.s3db`, the
   authority (`pm.md` §3, `docs/webos/lang/lang.md`): statuses `10000` New … `70000` Completed,
   `projects.stage` `100000` New … `900000` Closed, priority `9` Critical … `1` Low. **STOP if a
   code without a list is needed** — `activity_type`, `milestone_type` and the four UI flags have
   none (`pm.md` §3.4, §3.5). Ask; record the answer in `pm.md` §3. Never invent one.
6. **`TYPE_*` name is unique** where declared — `TYPE_ACTIVITIES`, `TYPE_PRIORITIES` and
   `TYPE_WORKFLOW_STAGES` have a `UNIQUE` constraint on `name` and will reject a duplicate.
7. **Length limits.** `VARCHAR(n)` is not enforced by SQLite, so check in code:
   `projects.owner` 80 · `projects.next_action` 128 · `projects.guid` 64 ·
   `milestones.title` **64** · `todo_lists.title` 128 · `todo_lists.description` 4096 ·
   `todo_lists.comments` 128 · **`todo_list_items.description` 128** (the item's only label —
   see §7) · `project_activities.comments` 1024 · `time_tracks.owner` **64** (every other
   `owner` is 80) · `time_tracks`/`expenses.description` and `.note` 128 ·
   `TYPE_*.name` **32** except `TYPE_RESOURCES` at 128.
8. **Duplicate scan — warn, do not block:**
   ```sql
   SELECT id, name, stage FROM projects WHERE lower(name) LIKE '%' || lower(:keyword) || '%';
   ```
   For **prefix** matching use `substr(col,1,n) = :prefix`, never `LIKE :prefix || '%'` — in
   SQLite `LIKE`, `_` matches any single character, which has already caused silently
   skipped records during a real import in this repo.

---

## 5. Procedure — create a project

```sql
BEGIN IMMEDIATE;

INSERT INTO projects (
  name, description, guid, owner_id, owner, team_id, parent_id,
  stage, next_action, probability,
  creation_date, start_date, end_date, expected_end_date,
  budget, available_funds, risk, "return",
  idea_id, account_id, org_unit_id, gl_account_id
) VALUES (
  :name, :description, :guid, :owner_id, :owner, :team_id, :parent_id,
  :stage, :next_action, :probability,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :start_date, :end_date, :expected_end_date,
  :budget, :available_funds, :risk, :return,
  :idea_id, :account_id, :org_unit_id, :gl_account_id
);

COMMIT;
```

Note the quoted **`"return"`** column (§1). `parent_id = 0` for a top-level project.

**`stage` is the project's status** (`pm.md` §3.2) and its values are unavailable — the
labels live in a runtime resource that does not exist in this repository. Leave it `0`
unless the user supplies a number, and record any number they give in `pm.md` §3.2.

`gl_account_id` → `cfm.s3db` `coas`, the one cross-module target with real content (140
rows). It cannot be validated from here.

---

## 6. Procedure — add activities and milestones

Both are direct children of a project, and both take `status = 10000` when new
(`pm.md` §3.1).

```sql
-- activity: note there is no title column, description carries the label
INSERT INTO project_activities (
  project_id, owner_id, owner, description, start_date, end_date,
  status, category, budgeted_hours, activity_type, comments, color
) VALUES (
  :project_id, :owner_id, :owner, :description, :start_date, :end_date,
  10000, :category, :budgeted_hours, :activity_type, :comments, :color
);
```

```sql
-- milestone: has a due_date and no start date
INSERT INTO milestones (
  project_id, owner_id, owner, title, due_date,
  status, category, milestone_type, description
) VALUES (
  :project_id, :owner_id, :owner, :title, :due_date,
  10000, :category, :milestone_type, :description
);
```

`ProjectBuilder.cpp:463` confirms the activity convention by writing the plan object's name
into `description` — there is genuinely nowhere else to put it.

`activity_type` and `milestone_type` have **no known values** — §4 rule 5 applies before you
pass anything but `0`.

---

## 7. Procedure — to-do lists and items

A list attaches to a project, an activity, or **both** — it carries `project_id` and
`project_activity_id`, both indexed.

```sql
BEGIN IMMEDIATE;

INSERT INTO todo_lists (
  project_id, project_activity_id, owner_id, owner, creation_time,
  title, description, category, link, comments, color,
  status, sort_order, priority, start_date, end_date,
  completion, weightage, budgeted, estimated, billed,
  is_new, is_late, is_risk, icon_flags
) VALUES (
  :project_id, :project_activity_id, :owner_id, :owner,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :title, :description, :category, :link, :comments, :color,
  10000, :sort_order, :priority, :start_date, :end_date,
  :completion, :weightage, :budgeted, :estimated, :billed,
  0, 0, 0, 0
);

COMMIT;
```

**The item insert must name every column** — four of them have corrupt defaults
(`pm.md` §9.1):

```sql
INSERT INTO todo_list_items (
  todo_list_id, description, creation_time, status, assigned_to, due_date,
  sort_order, owner_id, owner, category, comments,
  budgeted, estimated, billed
)
SELECT
  :todo_list_id, :description,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  10000, :assigned_to, :due_date,
  IFNULL((SELECT MAX(sort_order) FROM todo_list_items WHERE todo_list_id = :todo_list_id),0)+1,
  :owner_id, :owner, :category, :comments,
  :budgeted, :estimated, :billed;
```

Then confirm the defaults did not bite:

```sql
SELECT id, typeof(status), typeof(budgeted), typeof(estimated), typeof(billed)
FROM todo_list_items WHERE id = :new_id;
```

All four must read `integer` (or `real`). A `text` means a column was omitted.

Three further traps on this pair:

- **`budgeted`, `estimated` and `billed` are REAL on the list but INTEGER on the item**
  (`pm.md` §2.4). Rolling item values up into the list truncates — do the arithmetic in the
  query, not by copying.
- **`todo_list_items.description` is VARCHAR(128)** and is the item's only label. A longer
  task name has nowhere to go; ask for a shorter one.
- **`assigned_to` has no name column beside it**, unlike every other id in the module. If the
  user expects the assignee's name stored, tell them the schema has nowhere to put it.

### 7.1 Change, check off, comment and delete (decision 0003)

Each is one `UPDATE` in a short `BEGIN IMMEDIATE` transaction, after these pre-flight checks:
the row exists and its status is not `-1`; for an item, its list exists and is not `-1`; for a
**personal list** (`project_id = 0`) or an item in one, the list's `owner_id` is the caller.
Never change `owner_id`, `owner`, `creation_time` or `project_id`.

```sql
-- item: description, due date, assignee, estimate, category (name only the columns changed)
UPDATE todo_list_items SET description = :description, due_date = :due_date WHERE id = :id;
-- item comment: one VARCHAR(128) per item, replaced, not appended
UPDATE todo_list_items SET comments = :comments WHERE id = :id;
-- check off / uncheck
UPDATE todo_list_items SET status = 70000 WHERE id = :id;   -- Completed
UPDATE todo_list_items SET status = 10000 WHERE id = :id;   -- New again
-- list: title, description (4096), priority (9, 7, 5, 1 only), dates
UPDATE todo_lists SET title = :title, description = :description, priority = :priority WHERE id = :id;
-- delete a list: soft delete only; its items are left as they are (hidden with the list)
UPDATE todo_lists SET status = -1 WHERE id = :id;
```

**Never `DELETE`** from either table (MPC001-207). Completing the last open item does not change the
list's status (MPC001-212 requirement 4). An item status that reads as the text `'0'` (§9.1 of `pm.md`)
may be overwritten with a listed code.

---

## 8. Procedure — charge time and money

The two charging tables, and the strictest inserts in the directory.

```sql
-- time: project_id and hours are NOT NULL
INSERT INTO time_tracks (
  project_id, owner_id, owner, hours, description, logged_on,
  business_object_type, business_object_id, note
) VALUES (
  :project_id, :owner_id, :owner, :hours, :description,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :business_object_type, :business_object_id, :note
);
```

```sql
-- expense: ALL EIGHT of these are NOT NULL with no default
INSERT INTO expenses (
  project_id, owner_id, owner, amount, description, logged_on,
  business_object_type, business_object_id, note
) VALUES (
  :project_id, :owner_id, :owner, :amount, :description,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :business_object_type, :business_object_id, :note
);
```

`business_object_type` is an odesk object-type code and `business_object_id` the id within
it (`pm.md` §3.3) — e.g. `1009` + an activity id charges the expense to that activity,
`1008` + the project id charges it to the project itself. **Both are mandatory on
`expenses`**, so pick one deliberately rather than passing `0`.

Neither table is indexed, not even on `project_id` (`pm.md` §9.4), so rollups scan. That is
fine at this size and worth revisiting before volume arrives.

**Nothing maintains `projects.budget` or `available_funds` against these tables.** If the
user expects a running balance, compute it — the query is in `pm.md` §7 — and say that the
stored columns are independent.

---

## 9. Procedure — populate a `TYPE_*` vocabulary

All five lookup tables are empty (`pm.md` §2.7), so the mechanism the schema provides for
self-describing codes has never been used. Filling one is a **decision about how the module
is run**, not a routine write — confirm it, then record every row in `pm.md` §3.

```sql
-- ids ARE the codes: supply them explicitly (section 2)
INSERT INTO TYPE_STATUSES (id, name) VALUES (:id, :name);
INSERT INTO TYPE_WORKFLOW_STAGES (id, name) VALUES (:id, :name);
INSERT INTO TYPE_ACTIVITIES (id, name) VALUES (:id, :name);
INSERT INTO TYPE_PRIORITIES (id, name) VALUES (:id, :name);
```

Start with `TYPE_STATUSES` and `TYPE_WORKFLOW_STAGES` — they are the highest-value entries
because `status = 10000` is already a known value (`pm.md` §3.1) and `projects.stage` is
otherwise undocumented (§3.2).

Two notes:

- `TYPE_ACTIVITIES`, `TYPE_PRIORITIES` and `TYPE_WORKFLOW_STAGES` have **`UNIQUE` on
  `name`** and will reject a duplicate; `TYPE_STATUSES` and `TYPE_RESOURCES` will not.
- **`TYPE_RESOURCES` describes nothing in this database** (`pm.md` §9.8) — there is no
  resource column here. `TypeResource` objects live in `dms.s3db` `resources`. Do not
  populate it without deciding which module it serves.

`crm.s3db` declares four of the same five tables, also empty (`crm.md` §3.1). If a shared
vocabulary is intended, decide once and record it in both files.

---

## 10. Runnable wrapper

Verified working against a copy of `pm.s3db`. It enforces the NOT NULL sets, the
name-every-column rule for `todo_list_items`, and the two id branches.

```python
#!/usr/bin/env python3
"""Insert helper for pm.s3db.  No top-level side effects - safe to import."""
import sqlite3, sys

DB = 'pm.s3db'
NEW_STATUS = 10000                  # ProjectBuilder.cpp:469,581,712 - pm.md section 3.1

MANUAL_ID = {'TYPE_ACTIVITIES', 'TYPE_PRIORITIES', 'TYPE_RESOURCES',
             'TYPE_STATUSES', 'TYPE_WORKFLOW_STAGES'}
REQUIRED = {                        # NOT NULL, no default
    'expenses': ['project_id', 'owner_id', 'owner', 'amount', 'logged_on',
                 'business_object_type', 'business_object_id', 'note'],
    'time_tracks': ['project_id', 'hours'],
    'project_templates': ['title', 'source_type', 'source'],
    'TYPE_ACTIVITIES': ['name'], 'TYPE_PRIORITIES': ['name'],
    'TYPE_STATUSES': ['name'], 'TYPE_WORKFLOW_STAGES': ['name'],
}
# Columns whose DEFAULT is corrupt (pm.md section 9.1) - must always be named.
BROKEN_DEFAULTS = {'todo_list_items': {'status', 'budgeted', 'estimated', 'billed'}}
MAXLEN = {('projects','owner'):80, ('projects','next_action'):128, ('projects','guid'):64,
          ('milestones','title'):64, ('todo_lists','title'):128,
          ('todo_lists','description'):4096, ('todo_list_items','description'):128,
          ('time_tracks','owner'):64, ('expenses','owner'):80,
          ('expenses','note'):128, ('time_tracks','note'):128}

def insert(cur, table, row, parents=()):
    for col in REQUIRED.get(table, []):
        if row.get(col) is None:
            raise ValueError("%s.%s is NOT NULL with no default" % (table, col))
    missing = BROKEN_DEFAULTS.get(table, set()) - set(row)
    if missing:
        raise ValueError("%s: these columns have corrupt DEFAULTs and must be named "
                         "explicitly: %s" % (table, ', '.join(sorted(missing))))
    for (t, c), n in MAXLEN.items():
        if t == table and row.get(c) and len(str(row[c])) > n:
            raise ValueError("%s.%s is %d chars, max %d" % (t, c, len(str(row[c])), n))
    for ptable, pid in parents:
        if pid and not cur.execute("SELECT 1 FROM %s WHERE id=?" % ptable, (pid,)).fetchone():
            raise ValueError("no such %s: %s" % (ptable, pid))
    if table in MANUAL_ID and 'id' not in row:
        raise ValueError("%s ids are the code values - supply id explicitly "
                         "(pm.INSTRUCTIONS.md section 2)" % table)
    if table == 'projects' and row.get('parent_id') and row['parent_id'] == row.get('id'):
        raise ValueError("a project cannot be its own parent")

    cols = list(row)
    quoted = ','.join('"%s"' % c for c in cols)        # projects."return" is reserved
    cur.execute("INSERT INTO %s (%s) VALUES (%s)" % (
        table, quoted, ','.join(':' + c for c in cols)), row)
    return cur.lastrowid

def main():
    now = "strftime('%Y-%m-%d %H:%M:%S','now','localtime')"
    c = sqlite3.connect(DB); c.isolation_level = None
    cur = c.cursor(); cur.execute("BEGIN IMMEDIATE")
    try:
        proj = insert(cur, 'projects', dict(
            name='Rio Demo Release', description='', guid='', owner_id=112,
            owner='Sreekant Sreedharan', team_id=6, parent_id=0,
            stage=0, budget=100000.0, available_funds=100000.0,
            risk=0.0, probability=0.0,
            account_id=0, org_unit_id=0, gl_account_id=0, idea_id=0))
        cur.execute("UPDATE projects SET creation_date=%s WHERE id=?" % now, (proj,))
        act = insert(cur, 'project_activities', dict(
            project_id=proj, owner_id=112, owner='Sreekant Sreedharan',
            description='Design phase', status=NEW_STATUS,
            category='design', budgeted_hours=120.0, activity_type=0),
            parents=[('projects', proj)])
        ms = insert(cur, 'milestones', dict(
            project_id=proj, owner_id=112, owner='Sreekant Sreedharan',
            title='Design freeze', due_date='2026-10-01 00:00:00',
            status=NEW_STATUS, category='design', milestone_type=0),
            parents=[('projects', proj)])
        lst = insert(cur, 'todo_lists', dict(
            project_id=proj, project_activity_id=act, owner_id=112,
            owner='Sreekant Sreedharan', title='Design tasks',
            status=NEW_STATUS, sort_order=1, priority=0,
            completion=0.0, weightage=1.0,
            budgeted=0.0, estimated=0.0, billed=0.0,
            is_new=1, is_late=0, is_risk=0, icon_flags=0),
            parents=[('projects', proj), ('project_activities', act)])
        cur.execute("UPDATE todo_lists SET creation_time=%s WHERE id=?" % now, (lst,))
        item = insert(cur, 'todo_list_items', dict(   # every column named - section 7
            todo_list_id=lst, description='Draft schematic', status=NEW_STATUS,
            assigned_to=192, sort_order=1, owner_id=112,
            owner='Sreekant Sreedharan', category='design', comments='',
            budgeted=0, estimated=0, billed=0),
            parents=[('todo_lists', lst)])
        cur.execute("UPDATE todo_list_items SET creation_time=%s WHERE id=?" % now, (item,))
        exp = insert(cur, 'expenses', dict(           # all eight NOT NULL columns
            project_id=proj, owner_id=112, owner='Sreekant Sreedharan',
            amount=2500.0, description='CAD licence',
            logged_on='2026-08-17 12:00:00',
            business_object_type=1008, business_object_id=proj, note='annual'),
            parents=[('projects', proj)])
        cur.execute("COMMIT")
    except Exception as e:
        cur.execute("ROLLBACK")
        print("ROLLBACK - nothing written: %s" % e, file=sys.stderr)
        raise
    print("project %d, activity %d, milestone %d, list %d, item %d, expense %d"
          % (proj, act, ms, lst, item, exp))

if __name__ == "__main__":      # never give this file top-level side effects
    main()
```

The `stage=0`, `activity_type=0` and `priority=0` values are **placeholders for the example
only** — not established codes (`pm.md` §3). `status=10000` **is** established. Ask before
using the others for real.

The `if __name__ == "__main__":` guard is mandatory, not stylistic. An unguarded import
script in this repo was once `import`ed to "dry run" it and re-executed its writes and its
backup copy for real, destroying the only pre-change snapshot.

---

## 11. Verify and report

Read back on a **fresh** connection:

```sql
SELECT p.id AS project_id, p.name, p.stage, p.budget, p.owner,
       a.id AS activity_id, a.description AS activity, a.status,
       l.id AS list_id, l.title AS list, l.status AS list_status,
       COUNT(i.id) AS items
FROM projects p
LEFT JOIN project_activities a ON a.project_id = p.id
LEFT JOIN todo_lists         l ON l.project_id = p.id
LEFT JOIN todo_list_items    i ON i.todo_list_id = l.id
WHERE p.id = :new_id
GROUP BY p.id, a.id, l.id;
```

Confirm, every time:

- ids match §2 — a `projects` id of 1 and a `milestones` id of 1001 are both correct;
- `typeof()` is `integer`/`real` on all four `todo_list_items` columns — the detection query
  in `pm.md` §7 must return **no rows**;
- new activities, milestones and items carry `status = 10000`;
- timestamps are in `YYYY-MM-DD HH:MM:SS` form, in the **correct column for that table**
  (§3);
- every NOT NULL column on `expenses` and `time_tracks` is populated;
- no project is its own parent;
- the integrity sweep in `pm.md` §7 still returns all zeros.

Then report the **new id**, the name, the parent, and the owner.

---

## 12. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the valid options are. |
| `NOT NULL constraint failed: expenses.*` | One of the eight mandatory columns was omitted (§3). Fix the input; do not substitute a guessed code value. |
| A `todo_list_items` column was omitted | The row is already damaged. `ROLLBACK` if still in the transaction; otherwise `UPDATE` it to the correct typed value and re-run the detection query in `pm.md` §7. |
| An unknown code value is needed | Stop. Ask which integer. Record it in `pm.md` §3 in the same change — and consider populating the matching `TYPE_*` table (§9) so it is recorded in the database too. |
| `near "return": syntax error` | Quote the column as `"return"` (§1). |
| `UNIQUE constraint failed: TYPE_*.name` | That vocabulary name already exists. Reuse the existing id rather than adding a synonym. |
| `database is locked` | Another writer holds it. Wait and retry once; do not delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. A gap in the autoincrement sequence is normal and harmless. |
| Inserted the wrong values | **`UPDATE`, never delete-and-reinsert.** Note that **no table records a modification time** (`pm.md` §4), so the edit leaves no trace — tell the user. |
| A project must be retired | Only `status = 10000` is known, and `projects` has no `status` column at all — `stage` plays that role and its values are unavailable (`pm.md` §3.2). Ask. Deleting a project **orphans its activities, milestones, lists, items, time and expenses** — delete them all in the same transaction, or leave the row and say so. |
| Budget looks wrong | `projects.budget` and `available_funds` are independent of `time_tracks` and `expenses`; nothing reconciles them (§8). Recompute with the query in `pm.md` §7. |

**Back up before any bulk or unusual write:**
`cp pm.s3db pm.s3db.$(date +%Y%m%d%H%M%S).bak` — timestamped, so a second run cannot
overwrite the only good snapshot.

---

## 13. Maintaining this file

- **The highest-value change is populating `TYPE_STATUSES` and `TYPE_WORKFLOW_STAGES`**
  (§9). `status = 10000` is already known; recording it in the database, and discovering the
  rest of the ladder, would settle the largest open question in the module.
- **If `OPTIONS.PROJECT.STATUS` is ever found**, it holds the `projects.stage` labels
  (`pm.md` §3.2). Look for `OPTION.OPPORTUNITY.TYPE` at the same time — the two resources are
  the same mechanism under inconsistent names, and the second holds
  `crm.opportunities.sales_stage`.
- **Whatever ladder is established beyond 10000, apply it consistently** — `ProjectBuilder`
  writes the same value into `crm.s3db` `activities` and `opportunity_reminders`
  (`pm.md` §3.1), so a decision here settles those too. Record it in both files.
- **Settle which `project_templates` is canonical**, this one or `dms.s3db`'s
  (`pm.md` §9.3), before writing a template row. Record the answer in both documents.
- When any other **code value's meaning is learned** — `activity_type`, `milestone_type`,
  `priority`, the UI flags — record it in `pm.md` §3.
- When a **new procedure** is worked out (closing a project, cloning from a template, a plan
  import via `ProjectBuilder`'s XML format), add it as a numbered section in the same shape:
  inputs → pre-flight → transaction → verification.
- When a **step turns out to be wrong**, correct it in place rather than appending a caveat —
  this file is meant to be followed literally.
- **Verify before documenting.** Test on a copy (`cp pm.s3db /tmp/test.s3db`), never on the
  live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-08-17 | Created from [`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against a schema-only `pm.s3db` (14 tables, 0 rows). Procedures §5–§9 and the §10 wrapper verified on a copy. **Established `status = 10000`** from `ProjectBuilder.cpp:469,581,712` — the first status code confirmed from source in this directory — and `projects.stage` as the project status from `LogBuilder.cpp:1748`. Documented the four corrupt `todo_list_items` defaults (§7, `pm.md` §9.1) and confirmed `time_tracks.hours DEFAULT '0.0'` is **sound**, both by execution. Recorded the split id origins (§2) and the eight NOT NULL columns on `expenses` (§3). All five `TYPE_*` vocabularies remain empty. |
| 2026-11-09 | Status warning replaced by the `lang.en.s3db` ladder (MPC001-201). Added §7.1: update, comment, check off and soft-delete for lists and items (decision 0003). |
<footer class="copyright" />
