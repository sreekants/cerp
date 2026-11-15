# `dms.s3db` — Operating Instructions

Step-by-step procedures for writing to `dms.s3db`. Written for a Claude agent working over
MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`dms.md`](dms.md) is the schema specification — column meanings,
code values, general write rules. This file is the *procedure*. When the two disagree,
`dms.md` is authoritative on **what the data means**; this file is authoritative on **how
to perform the operation**.

> ### ⚠ Four things to know before you write anything
>
> **1. Every procedure here is unexercised.** All 8 tables have 0 rows. Everything below
> was verified against a *copy*, never against real use.
>
> **2. Three tables were used and wiped.** `project_categories` reached id 105, `meetings`
> 65, `feeds` 40 (`dms.md` §4). New rows resume *above* those numbers — *verified:*
> `project_categories` next id is **106**, `feeds` **41**. That is correct; do not "fix" it.
>
> **3. This database is not reachable through `ObjectTrader`** (`dms.md` §9.1). Every
> access must name the datasource `dms` literally, as `LogBuilder.cpp:1236` does.
>
> **4. Nothing here records that a row changed.** No table has a modification timestamp
> (`dms.md` §9.5). An update is untraceable — say so before making one on the user's behalf.

---

## 1. Environment

`sqlite3` CLI 3.45.1 is on `PATH`. Use it for reads and simple literal writes:

```bash
sqlite3 -readonly dms.s3db "SELECT id, title, owner FROM messages ORDER BY id;"
```

For anything inserting **user-supplied text** — a message body, meeting minutes, a note —
use Python's bundled driver with **bound parameters**. This is the most text-heavy database
in the directory: `messages.body` and `comments.body` are VARCHAR(4096), and `meetings` has
five unbounded TEXT columns full of newlines, quotes and pasted markup.

```python
sqlite3.connect('file:dms.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('dms.s3db')                          # writes only
```

**Never build SQL by string concatenation.**

---

## 2. The two id rules

### 2.1 Omit `id` on seven tables — assign it on `resources`

| Table | `id` handling |
|---|---|
| `comments`, `feeds`, `meetings`, `messages`, `notes`, `project_categories`, `project_templates` | **Omit `id`.** AUTOINCREMENT assigns it; read back with `last_insert_rowid()`. |
| **`resources`** | **Assign explicitly:** `ifnull((SELECT MAX(id) FROM resources),0)+1` |

`resources` is the one table without `AUTOINCREMENT`, so its id is a rowid alias: it starts
at 1 and is **reused after a delete**. *Verified on a copy* — deleting id `2` and inserting
again produced id `2` a second time, so a reference to the deleted resource silently
re-points. Compute the id inside the INSERT so a concurrent writer cannot slot in between:

```sql
INSERT INTO resources (id, project_id, title, ...)
SELECT ifnull((SELECT MAX(id) FROM resources),0)+1, :project_id, :title, ... ;
```

Note the `+1` base is **0**, not the 1000 used in `crm.s3db` — nothing in this database
starts at 1001, and `resources` has no history to preserve.

### 2.2 Ids do not start at 1001

Unlike `im.s3db` and `scm.s3db`, no sequence here was seeded. *Verified:* a first insert
into `comments` (NULL `seq`) gets id **1**; `feeds` resumes at **41** and
`project_categories` at **106** because those tables were used before being emptied.

Every database in this directory differs on this point — `im`/`scm` from 1001, `crm` mostly
explicit, `cfm` from 1 with resumption, `dms` from 1 with resumption plus one manual table.
**Check, do not assume.**

---

## 3. Collect the inputs

### Required — ask if not supplied

| Procedure | Required inputs |
|---|---|
| Message (§5) | `project_id`, `title`, `body`, `owner_id` + `owner` |
| Comment (§6) | `message_id`, `body`, `owner_id` + `owner` |
| Meeting (§7) | `project_id`, `title`, `start_date` |
| Note (§8) | **`project_id`** and **`title`** — both NOT NULL |
| Resource (§8) | `project_id`, `title`, `url` |
| Feed (§9) | `title`, `url`, **`category_id`** — NOT NULL, and what it points at is unresolved (`dms.md` §9.3) |
| Template (§9) | **`title`**, **`source_type`**, **`source`** — all three NOT NULL |

Owner (`owner_id` + `owner`) is required in practice on every table: both, or neither. Take
the id **and** the exact display-name spelling from the user — the user directory is empty
everywhere (`dms.md` §5), so nothing can be looked up.

`project_id` cannot be validated either: `pm.s3db` `projects` is also empty.

### Fixed at insert — never take these from the user

| Column | Value |
|---|---|
| `id` | omitted, or computed (§2.1) |
| `creation_time` / `creation_date` | now, via `strftime('%Y-%m-%d %H:%M:%S','now','localtime')` |
| unset integer references | `0` (provisional — `dms.md` §4) |
| `comments.indent`, `comments.thread_pos` | **computed, never supplied** (§6) |

**Check the timestamp column name per table** — this database is inconsistent:

| `creation_time` | `creation_date` | no timestamp at all |
|---|---|---|
| `messages`, `notes` | `comments`, `resources` | `feeds`, `project_categories`, `project_templates` (`meetings` has only `start_date`) |

---

## 4. Pre-flight checks

Run all of these before opening the write transaction. Nothing in the database enforces any
of them.

1. **NOT NULL columns with no default are supplied.** These reject the insert outright:
   `feeds.category_id` · `notes.project_id` · `notes.title` · `project_templates.title` ·
   `project_templates.source_type` · `project_templates.source`.
2. **Parent exists** — `SELECT 1 FROM messages WHERE id = :message_id` before a comment;
   a non-zero `comments.parent_id` must exist **and share the same `message_id`** (§6).
3. **No self-parent.** `parent_id <> id`. Nothing prevents it and it makes the recursive
   thread query in `dms.md` §7 loop.
4. **Write only listed codes.** `resources.type` (`OPTIONS.REFERENCE.TYPE`), `feeds.type`
   (`OPTIONS.FEED.TYPE`) and `notes.status` / `resources.status` (`OPTIONS.PROJECT.STATUS`) come
   from `lang.en.s3db`, the authority (`dms.md` §3, `docs/webos/lang/lang.md`). **STOP if a code
   without a list is needed** — the two `rating` columns and both `private` columns have none.
   Ask; record the answer in `dms.md` §3. Never invent one.
   **The one exception:** `meetings.type` defaults to `2` and that default is sound
   (*verified:* it stores integer `2`, not text). Leave it alone unless the user asks.
5. **Length limits.** `VARCHAR(n)` is not enforced by SQLite, so check in code:
   `messages.title` 128 · `messages.body` **4096** · `messages.owner` **64** (every other
   `owner` is 80) · `comments.title` 128 · `comments.body` 4096 · `meetings.title` **64** ·
   `feeds.title` **48** · `feeds.category` 32 · `notes`/`resources` `category` 48,
   `color` 16, `comments` 128 · `resources.url` 256.
   Too long ⇒ ask for a shorter value and put the full text in the body or description.
6. **Duplicate scan — warn, do not block:**
   ```sql
   SELECT id, title, owner FROM messages
   WHERE project_id = :project_id AND lower(title) LIKE '%' || lower(:keyword) || '%';
   ```
   For **prefix** matching use `substr(col,1,n) = :prefix`, never `LIKE :prefix || '%'` —
   in SQLite `LIKE`, `_` matches any single character, which has already caused silently
   skipped records during a real import in this repo.
7. **`category` is free text.** Do not resolve it against `project_categories` — nothing
   links them (`dms.md` §9.3), and deciding they should be linked is a modelling change.

---

## 5. Procedure — post a message

```sql
BEGIN IMMEDIATE;

INSERT INTO messages (
  project_id, owner_id, owner, title, body, creation_time,
  category, private, ref_clsid, ref_objid
) VALUES (
  :project_id, :owner_id, :owner, :title, :body,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :category, :private, :ref_clsid, :ref_objid
);

COMMIT;
```

`ref_clsid` / `ref_objid` attach the post to any odesk object — e.g. `3003` plus an
`im.s3db` ticket id makes it a discussion *about that ticket* (`dms.md` §3.5). Set both or
neither, both `0` if unused. **Neither is indexed**, so searching by them is a full scan.

---

## 6. Procedure — reply to a message (add a comment)

The only procedure here with real bookkeeping. `indent` and `thread_pos` are **stored
display state that nothing else maintains** (`dms.md` §9.6) — compute both from the data,
never from the caller.

```sql
BEGIN IMMEDIATE;

-- 1. the reply. indent = parent's indent + 1, thread_pos = next free slot in the thread
INSERT INTO comments (
  message_id, owner_id, owner, title, body, creation_date,
  thread_id, parent_id, indent, thread_pos, ref_clsid, ref_objid
)
SELECT
  :message_id, :owner_id, :owner, :title, :body,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :message_id,                                   -- thread_id: keep equal to message_id
  :parent_id,
  CASE WHEN IFNULL(:parent_id,0) = 0 THEN 0
       ELSE IFNULL((SELECT indent FROM comments WHERE id = :parent_id), 0) + 1 END,
  IFNULL((SELECT MAX(thread_pos) FROM comments WHERE message_id = :message_id), 0) + 1,
  :ref_clsid, :ref_objid;

COMMIT;
```

**`thread_id` has no established meaning** (`dms.md` §2.2) — it may duplicate `message_id`
or group differently. Setting it equal to `message_id` is the safe choice **until the user
says otherwise**; flag the assumption when you first use it and record the answer in
`dms.md` §2.2.

The `MAX(thread_pos)+1` form appends to the end of the thread. **Inserting mid-thread
requires renumbering** every later sibling, which is a bulk write — confirm it first:

```sql
UPDATE comments SET thread_pos = thread_pos + 1
WHERE message_id = :message_id AND thread_pos >= :insert_at;
```

After any insert, verify the tree with the drift query in `dms.md` §7 — it compares stored
`indent` against the depth implied by `parent_id` and must return no rows.

---

## 7. Procedure — record a meeting

```sql
BEGIN IMMEDIATE;

INSERT INTO meetings (
  project_id, owner_id, owner, type, title, start_date, category,
  agenda, minutes, action_items, questions, ideas
) VALUES (
  :project_id, :owner_id, :owner, 2, :title, :start_date, :category,
  :agenda, :minutes, :action_items, :questions, :ideas
);

COMMIT;
```

`type = 2` is the DDL default and the only value this database establishes (`dms.md` §3.1).
Passing it explicitly is clearer than relying on the default and behaves identically.

`meetings` has **no creation timestamp** — `start_date` is the only time column, so there
is no record of when the minutes were written (`dms.md` §9.8). If that matters, note it in
`agenda` or raise a schema change with the user.

The five TEXT columns are the meeting record; leave unused ones `NULL` rather than `''` so
the "unfinished business" query in `dms.md` §7 (which tests `IFNULL(x,'') <> ''`) stays
meaningful.

---

## 8. Procedure — add a note or a resource

Near-identical tables (`dms.md` §2.4), with three traps between them: the timestamp column
name differs, `notes` has two NOT NULL columns, and `resources` needs an explicit id.

```sql
-- note: project_id and title are NOT NULL
INSERT INTO notes (
  project_id, owner_id, owner, title, description, creation_time,
  category, private, page_num, color, rating, status, comments
) VALUES (
  :project_id, :owner_id, :owner, :title, :description,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :category, :private, :page_num, :color, :rating, :status, :comments
);
```

```sql
-- resource: explicit id (section 2.1), and creation_DATE not creation_TIME
INSERT INTO resources (
  id, project_id, owner_id, owner, creation_date, url, title, description,
  type, category, color, rating, status, comments
)
SELECT
  ifnull((SELECT MAX(id) FROM resources),0)+1,
  :project_id, :owner_id, :owner,
  strftime('%Y-%m-%d %H:%M:%S','now','localtime'),
  :url, :title, :description,
  :type, :category, :color, :rating, :status, :comments;
```

`status` takes `OPTIONS.PROJECT.STATUS` codes (new rows `100000`, as the web UI writes) and
`resources.type` takes `OPTIONS.REFERENCE.TYPE` codes (default `1000`, Web Page); both lists are in
`docs/webos/lang`. `rating` has **no known values** — §4 rule 4 applies; leave it `NULL`.
`color` takes the web UI's six codes (`js/app.js` `getColor`): `#EEE` (the default), `#F66`,
`#2D8`, `#F97`, `#FF9`, `#7DF`. The `Note` model defaults are `private=1`, `page_num=0`,
`status=100000`.

Note `notes.comments` and `resources.comments` are VARCHAR(128) free-text columns and have
**nothing to do with the `comments` table** (`dms.md` §9.8).

### 8.1 Change or delete a note or a resource (MPC001-287)

These are the procedures behind `dms.update_reference` / `dms.update_note` and
`dms.delete_reference` / `dms.delete_note`. Before any of them:

1. **The record is live**: it exists and `IFNULL(status, 0) <> -1`.
2. **Private notes**: a note whose `private` is set may be changed or deleted by its owner
   only (MPC001-203 interim rule).
3. **Membership**: the caller is a member of the record's project — its owner
   (`pm.projects.owner_id`), or the owner or a member of its team (`pm.projects.team_id` →
   `org.teams.owner_id`, `org.team_members.user_id`). The project's stage does not matter.
4. **Unchanged since read**: compare the record's current values with those the change was
   based on (cerp: the `version` token); if they differ, read again — never overwrite.

**Change.** Update only the columns given. Never change `owner_id` / `owner` (the web UI's own
`Update` overwrites them with the editor; cerp keeps the original owner).

**Delete.** Mark the row deleted and erase its content in one statement; never `DELETE` the row
(a `resources` id would be handed out again, §2.1):

```sql
UPDATE resources SET
  status = -1, title = '', description = NULL, url = NULL, category = NULL, comments = NULL,
  color = NULL, rating = NULL
WHERE id = :id AND IFNULL(status, 0) <> -1;

UPDATE notes SET
  status = -1, title = '', description = NULL, category = NULL, comments = NULL, color = NULL,
  rating = NULL
WHERE id = :id AND IFNULL(status, 0) <> -1;
```

`title` becomes `''` because `notes.title` is NOT NULL. Kept: `id`, `project_id`, `owner_id`,
`owner`, the creation time, `type`, `private`, `page_num`. The content cannot be recovered and no
copy is kept; ask the user to confirm first. Files uploaded to a resource
(`dms.GetDirectory("resources", id)`) are left alone.

**Reclaim the space.** Erased content leaves free pages in the file. `cerp maintenance vacuum`
runs `VACUUM` on `dms.s3db` (and every domain's) from a weekly timer; it skips a database the
web UI holds locked and needs free disk space at least the file's size. Run it by hand only
on a quiet system.

---

## 9. Procedure — feeds and templates

Both are the tables most likely to need a decision before use.

```sql
-- feeds: category_id is NOT NULL and its target is unresolved (dms.md section 9.3)
INSERT INTO feeds (type, owner_id, owner, category_id, category, title, url, source)
VALUES (:type, :owner_id, :owner, :category_id, :category, :title, :url, :source);
```

`feeds` is the only table with no `project_id`, so a feed is global, and the only one whose
`category_id` is mandatory while pointing at nothing established. **Ask what `category_id`
should reference before the first insert** and record the answer in `dms.md` §9.3.

```sql
-- project_templates: all three of title, source_type, source are NOT NULL
INSERT INTO project_templates (owner_id, owner, title, source_type, source, category)
VALUES (:owner_id, :owner, :title, :source_type, :source, :category);
```

**`project_templates` exists identically in `pm.s3db`** (`dms.md` §9.2) — same seven
columns, same NOT NULL flags, both empty, and no source names the table at all. **Ask which
file is canonical before writing a template row**, and record the answer in both documents.

---

## 10. Runnable wrapper

Verified working against a copy of `dms.s3db`. It handles both id branches, the NOT NULL
set, and the `comments` tree bookkeeping.

```python
#!/usr/bin/env python3
"""Insert helper for dms.s3db.  No top-level side effects - safe to import."""
import sqlite3, sys

DB = 'dms.s3db'

MANUAL_ID = {'resources'}          # the one table without AUTOINCREMENT (dms.md section 4)
REQUIRED = {                       # NOT NULL, no default
    'feeds':             ['category_id'],
    'notes':             ['project_id', 'title'],
    'project_templates': ['title', 'source_type', 'source'],
}
MAXLEN = {('messages','title'):128, ('messages','body'):4096, ('messages','owner'):64,
          ('comments','title'):128, ('comments','body'):4096, ('meetings','title'):64,
          ('feeds','title'):48, ('feeds','category'):32, ('resources','url'):256,
          ('notes','comments'):128, ('resources','comments'):128}
TS_COL = {'messages':'creation_time', 'notes':'creation_time',
          'comments':'creation_date', 'resources':'creation_date'}

def insert(cur, table, row, parents=()):
    for col in REQUIRED.get(table, []):
        if row.get(col) is None:
            raise ValueError("%s.%s is NOT NULL with no default" % (table, col))
    for (t, c), n in MAXLEN.items():
        if t == table and row.get(c) and len(str(row[c])) > n:
            raise ValueError("%s.%s is %d chars, max %d" % (t, c, len(str(row[c])), n))
    for ptable, pid in parents:
        if pid and not cur.execute("SELECT 1 FROM %s WHERE id=?" % ptable, (pid,)).fetchone():
            raise ValueError("no such %s: %s" % (ptable, pid))

    cols = list(row)
    if table in MANUAL_ID:
        sql = "INSERT INTO %s (id,%s) SELECT ifnull((SELECT MAX(id) FROM %s),0)+1,%s" % (
            table, ','.join(cols), table, ','.join(':' + c for c in cols))
        cur.execute(sql, row)
        return cur.execute("SELECT MAX(id) FROM %s" % table).fetchone()[0]
    cur.execute("INSERT INTO %s (%s) VALUES (%s)" % (
        table, ','.join(cols), ','.join(':' + c for c in cols)), row)
    return cur.lastrowid

def add_comment(cur, message_id, owner_id, owner, title, body, parent_id=0):
    """indent and thread_pos are stored display state - compute, never accept (section 6)."""
    if not cur.execute("SELECT 1 FROM messages WHERE id=?", (message_id,)).fetchone():
        raise ValueError("no such message: %s" % message_id)
    indent = 0
    if parent_id:
        p = cur.execute("SELECT indent, message_id FROM comments WHERE id=?",
                        (parent_id,)).fetchone()
        if not p:
            raise ValueError("no such parent comment: %s" % parent_id)
        if p[1] != message_id:
            raise ValueError("parent comment %s belongs to message %s, not %s"
                             % (parent_id, p[1], message_id))
        indent = p[0] + 1
    pos = cur.execute("SELECT IFNULL(MAX(thread_pos),0)+1 FROM comments WHERE message_id=?",
                      (message_id,)).fetchone()[0]
    return insert(cur, 'comments', dict(
        message_id=message_id, owner_id=owner_id, owner=owner, title=title, body=body,
        thread_id=message_id,         # ASK - dms.md section 2.2, meaning unestablished
        parent_id=parent_id, indent=indent, thread_pos=pos, ref_clsid=0, ref_objid=0))

def stamp(cur, table, row_id):
    col = TS_COL.get(table)
    if col:
        cur.execute("UPDATE %s SET %s = strftime('%%Y-%%m-%%d %%H:%%M:%%S','now','localtime') "
                    "WHERE id=?" % (table, col), (row_id,))

def main():
    c = sqlite3.connect(DB); c.isolation_level = None
    cur = c.cursor(); cur.execute("BEGIN IMMEDIATE")
    try:
        msg = insert(cur, 'messages', dict(
            project_id=1, owner_id=112, owner='Sreekant Sreedharan',
            title='Kickoff', body='Opening post.', category='general',
            private=0, ref_clsid=0, ref_objid=0))
        stamp(cur, 'messages', msg)
        c1 = add_comment(cur, msg, 112, 'Sreekant Sreedharan', 'Re: Kickoff', 'First reply.')
        c2 = add_comment(cur, msg, 192, 'Melih Akdag', 'Re: Re', 'Nested reply.', parent_id=c1)
        for cid in (c1, c2):
            stamp(cur, 'comments', cid)
        res = insert(cur, 'resources', dict(
            project_id=1, owner_id=112, owner='Sreekant Sreedharan',
            url='https://example.invalid/spec', title='Spec', description='',
            type=0, category='general', color='', rating=0, status=0, comments=''))
        stamp(cur, 'resources', res)
        cur.execute("COMMIT")
    except Exception as e:
        cur.execute("ROLLBACK")
        print("ROLLBACK - nothing written: %s" % e, file=sys.stderr)
        raise
    print("message %d, comments %d/%d, resource %d" % (msg, c1, c2, res))

if __name__ == "__main__":      # never give this file top-level side effects
    main()
```

The `if __name__ == "__main__":` guard is mandatory, not stylistic. An unguarded import
script in this repo was once `import`ed to "dry run" it and re-executed its writes and its
backup copy for real, destroying the only pre-change snapshot.

---

## 11. Verify and report

Read back on a **fresh** connection:

```sql
SELECT m.id AS message_id, m.title, m.owner, m.creation_time,
       c.id AS comment_id, c.parent_id, c.indent, c.thread_pos, c.owner AS comment_owner
FROM messages m LEFT JOIN comments c ON c.message_id = m.id
WHERE m.id = :new_id ORDER BY c.thread_pos, c.id;
```

Confirm, every time:

- ids look right — a `project_categories` id below 106 or a `feeds` id below 41 means §2.2
  was not followed;
- timestamps are in `YYYY-MM-DD HH:MM:SS` form, in the **correct column for that table**
  (§3);
- `comments.indent` matches the depth implied by `parent_id` — the drift query in
  `dms.md` §7 must return **no rows**;
- `thread_pos` is unique within the thread;
- no comment's `parent_id` belongs to a different `message_id`, and none is its own parent;
- the integrity sweep in `dms.md` §7 still returns all zeros.

Then report the **new id**, the title, the project, and the owner.

---

## 12. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the valid options are. |
| A NOT NULL column was omitted | SQLite raises `NOT NULL constraint failed`. Fix the input; do not substitute a guessed code value (§4 rule 4). |
| An unknown code value is needed | Stop. Ask which integer. Record it in `dms.md` §3 in the same change. |
| `no such column: creation_time` | You used the wrong timestamp name for that table (§3). |
| `database is locked` | Another writer holds it. Wait and retry once; do not delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. On the seven AUTOINCREMENT tables a gap in ids is normal; on `resources` `MAX(id)+1` simply retries the same number. |
| Inserted the wrong values | **`UPDATE`, never delete-and-reinsert.** Note that **no table records a modification time** (`dms.md` §9.5), so the edit leaves no trace — tell the user. |
| A message must be retired | There is no `status` column on `messages` or `comments`. Deleting the message **orphans its comments** — delete them explicitly in the same transaction, or leave the row and say so. |
| A resource must be deleted | Its id is reused by the next insert (§2.1). Prefer leaving the row; if you must delete, re-check every reference first. |
| Thread numbering looks wrong | Re-run the drift query in `dms.md` §7 and renumber with the `UPDATE` in §6. |

**Back up before any bulk or unusual write:**
`cp dms.s3db dms.s3db.$(date +%Y%m%d%H%M%S).bak` — timestamped, so a second run cannot
overwrite the only good snapshot. This database already shows one undocumented mass
deletion (`dms.md` §4); do not add a second.

---

## 13. Maintaining this file

- **Three questions block normal use.** Record the answers in `dms.md` as they are settled:
  1. what `comments.thread_id` means, and whether it may equal `message_id` (§6);
  2. what `feeds.category_id` references (§9, `dms.md` §9.3);
  3. which `project_templates` is canonical, this one or `pm.s3db`'s (§9, `dms.md` §9.2).
- **The category model needs a decision** — free-text `category`, the unreferenced
  `project_categories` table, and `feeds.category_id` are three incompatible mechanisms
  (`dms.md` §9.3). Adopting one is a modelling change, not an edit.
- When a **code value's meaning is learned** — `feeds.type`, `resources.type`, the `status`
  and `rating` columns, either `private` — record it in `dms.md` §3 and update §4 here.
- When the **markup dialect** of the body/TEXT columns is settled, record it in
  `dms.md` §6. This is the database where that answer matters most.
- When a **new procedure** is worked out (moving a thread, importing a feed, publishing a
  template), add it as a numbered section in the same shape: inputs → pre-flight →
  transaction → verification.
- When a **step turns out to be wrong**, correct it in place rather than appending a
  caveat — this file is meant to be followed literally.
- **Verify before documenting.** Test on a copy (`cp dms.s3db /tmp/test.s3db`), never on
  the live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-11-14 | §8: status, type and colour codes and the `Note` defaults. §8.1 added: change and delete of notes and resources (MPC001-287), delete as mark-deleted-and-erase, and the vacuum job. |
| 2026-08-17 | Created from [`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against a schema-only `dms.s3db` (8 tables, 0 rows, 3 previously used and wiped). Procedures §5–§9 and the §10 wrapper verified on a copy. Established the explicit-id rule for `resources` (§2.1) after confirming it is the only non-AUTOINCREMENT table and recycles ids, and the computed `indent`/`thread_pos` rule for `comments` (§6). Confirmed `meetings.type` DEFAULT `2` is **sound**, unlike the corrupt defaults in `crm.s3db` and `scm.s3db`. Three modelling questions left open (§13); no other code value established. |
<footer class="copyright" />
