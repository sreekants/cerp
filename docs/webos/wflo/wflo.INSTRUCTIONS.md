# `wflo.s3db` — Operating Instructions

Step-by-step procedures for writing to `wflo.s3db`. Written for a Claude agent working over
MCP or the `sqlite3` CLI, and readable by a human doing it by hand.

**Companion document:** [`wflo.md`](wflo.md) is the schema specification — column meanings,
code values, general write rules. This file is the *procedure*. When the two disagree,
`wflo.md` is authoritative on **what the data means**; this file is authoritative on **how to
perform the operation**.

> ### ⚠ Read this before the first insert
>
> **1. This file is live-wired, unlike its neighbours.** It is the datasource `workflow`, and
> the `proc` daemon's workflow service opens it (`wflo.md` banner). A row written here is
> reachable by real code — which makes it the one file in this directory where a careless
> write could matter operationally.
>
> **2. But nothing will run what you write.** The engine's due-work query names two columns
> that do not exist, so no instance is ever selected for execution, and `Create` never sets a
> starting step (`wflo.md` §9.1, both verified). A case can be created and can be moved by an
> explicit API call; it will not advance on its own. Say this plainly to the user.
>
> **3. Two rival status ladders write to one column.** Use **ladder A** (`20000`, `30000`,
> `90000`, …) — the engine's. Never write ladder B (`2018`, `3010`, …); instances carrying it
> are invisible to the engine (§3, `wflo.md` §3.1).
>
> **4. `−1`, not `0`, is the "unset" sentinel** for references inside this file. This is the
> reverse of the family convention and it is authoritative (`wflo.md` §4).
>
> **5. Timestamps are UTC.** `strftime('%Y-%m-%d %H:%M:%S','now')`, never `'localtime'`.
>
> **6. Three columns and seven indexes are missing relative to the reference schema**
> (`wflo.md` §9.2, §9.5). Adding them is a decision, not a fix — §11.
>
> **Every procedure here is unexercised at runtime.** They are verified against a *copy*, and
> the shapes they produce are checked against the engine's own queries and against the
> populated reference fixture — but no procedure here has been observed being executed by the
> engine, because the engine cannot select work.

---

## 1. Environment

`sqlite3` CLI 3.45.1 is on `PATH`. Use it for reads and simple literal writes:

```bash
sqlite3 -readonly wflo.s3db "SELECT id, name, start_step_id FROM workflows ORDER BY id;"
```

For anything inserting **user- or file-supplied text** — a `description`, a `properties`
list, and above all a **`script`** — use Python's bundled driver with **bound parameters**:

```python
sqlite3.connect('file:wflo.s3db?mode=ro', uri=True)   # reads
sqlite3.connect('wflo.s3db')                          # writes only
```

**Never build SQL by string concatenation.** `workflow_actions.script` is unbounded TEXT
holding JScript or VBScript source (`wflo.md` §3.7): quotes, newlines and semicolons are
normal content. The engine itself interpolates (`wfinst.cpp:135`, `wfstep.cpp:196`,
`wftask.cpp:671`) behind a 64-character `check_overflow`; do not imitate that.

**The reference fixture is your test data.** It is the only populated copy of this schema
anywhere, and it is read-only in the sense that it belongs to another repository — copy it,
never edit it in place:

```bash
cp "$EMPACT_DIR/samples/platform/wfl/wfltest/wflo.s3db" /tmp/wflo.ref.s3db
```

Use it to check that a query returns what you expect before you run it against real data.
Note that its schema is the *newer* one (§11), so it has the three columns and seven indexes
this file lacks.

Two conventions that are not optional:

```sql
-- UTC, no 'localtime' (wflo.md section 4) - the engine compares against c_time::GetGMT()
SELECT strftime('%Y-%m-%d %H:%M:%S','now') AS utc_now;

-- -1 is "unset" for references inside this file; 0 is "unset" for references outside it
SELECT COUNT(*) AS cases_with_no_step FROM workflow_instances WHERE workflow_step_id = -1;
```

---

## 2. The id rules

Two behaviours, and the first is unique in this directory:

| Tables | `id` handling | First id | Why |
|---|---|---|---|
| `workflows` | **Omit `id`** | **7** | `sqlite_sequence.seq` = 6 — the file held data that was deleted |
| `workflow_steps` | **Omit `id`** | **21** | `seq` = 20 |
| `workflow_paths` | **Omit `id`** | **8** | `seq` = 7 |
| `workflow_actions` | **Omit `id`** | **4** | `seq` = 3 |
| `workflow_instances` | **Omit `id`** | **4** | `seq` = 3 |
| `workflow_documents` | **Omit `id`** | **1** | `seq` is **NULL** |
| `workflow_settings` | **Omit `id`** | **1** | **no `sqlite_sequence` row** |

*All seven verified by inserting into a copy.* Check before assuming, and check `typeof` too,
because one row is NULL and one is absent:

```sql
SELECT name, typeof(seq), quote(seq) FROM sqlite_sequence ORDER BY name;
```

**Do not try to fill the gap at ids 1–6.** `AUTOINCREMENT` never reissues a deleted id, and
those ids belonged to rows that were removed (`wflo.md` §4). A `workflows` table whose only row
is id 7 is correct.

**Expect the ids you create to collide with the reference fixture's.** Your first process gets
id 7, which is `WorkflowTest`'s id there. That is fine — they are separate files — but it means
you cannot compare ids across the two without saying which file you mean.

Read the id back with `last_insert_rowid()` (Python: `cur.lastrowid`).

The id origin differs in every database in this directory — `im`/`scm` from 1001, `crm` mostly
explicit, `cfm`/`dms` from 1 with resumption, `am` from 10001, `mq`/`proc` from 1
(`../mq/mq.INSTRUCTIONS.md` §2, `../proc/proc.INSTRUCTIONS.md` §2), and `wflo` from a deleted
high-water mark. **Always check `sqlite_sequence` first.**

---

## 3. The status rule — write ladder A, recognise ladder B

`workflow_instances.status` has two authoritative vocabularies and they are incompatible
(`wflo.md` §3.1). This is the single most important rule in this document.

**Write these** — `CWorkflowInstance::STATUS`, `wfinst.h:45`:

| Value | Meaning | Use it when |
|---|---|---|
| `20000` | START | creating a case (§7) |
| `30000` | RUNNING | resuming, or after an explicit move (§8, §9) |
| `31000` | WAITING_FOR_USER | the case reached a `USER` step (`step_type` 3000) |
| `40000` | SUSPENDED | stopping a case deliberately (§9) |
| `40100` | SUSPENDED_ERROR | it failed and you do not know why |
| `40101` | SUSPENDED_ERROR_NO_SCRIPT | the step's action has an empty `script` |
| `90000` | END | the case reached an `END` step. Terminal (§9) |

`10000` UNKNOWN, `30100`/`30200`/`30300` RUNNING_CREATED/MODIFIED/DELETED, `40111`
NO_PROCESS and `40112` NO_STEP also exist; the first is a not-set default and the rest are set
by specific code paths (`wflo.md` §3.1). **Only five values are runnable** —
`20000, 30000, 30100, 30200, 30300` — which is what `IsRunnable()` tests.

**Never write these** — `WorkflowAspect::STATUS`, `WflAspect.h:40`: `1000`, **`2018`**,
`3000`, `3010`, `3020`, `3030`, `4000`, `4010`, `9000`. The Cortex odesk aspect writes them,
and the engine cannot see instances that carry them.

**If you find one, report it — do not silently rewrite it.** A ladder-B value is evidence that
`WorkflowAspect` ran, which means `/sys/config/workflow.xml` exists and an odesk business
object has workflow enabled (`wflo.md` §5). That is information the user needs. Detect them:

```sql
SELECT id, status, workflow_id, clsid, objid FROM workflow_instances
WHERE status IN (1000, 2018, 3000, 3010, 3020, 3030, 4000, 4010, 9000);
```

Note the trap in the overlap: **`3000` is `RUNNING` in ladder B and a valid `step_type` in
ladder A's neighbouring enum** (`USER`). They are different columns; do not carry a value
across.

---

## 4. Collect the inputs

### Required — ask if not supplied

| Procedure | Required inputs |
|---|---|
| Action (§6 step 1) | `name`, `script` (source text, entry point `Main`) |
| Step (§6 step 2) | `name`, `workflow_id`, `step_type`, and `workflow_action_id` unless it is a Start or End step |
| Path (§6 step 3) | `last_step_id`, `next_step_id` — both must already exist |
| Process (§6) | `name` — **the process's real key**, since every lookup is `WHERE name='…'` |
| Instance (§7) | the **process name** (not its id — that is what the engine takes), and a case `name` |

There is **no owner column on any table here.** `workflow_instances.last_user_id`/`last_user`
is the only person reference, and it records who last *acted*, not who owns the case. If the
user expects ownership, tell them the schema has nowhere to put it.

### Optional — with defaults

| Input | Default |
|---|---|
| `workflows.priority` | NULL — domain unknown (`wflo.md` §3.6), and NULL on the reference row |
| `workflows.description`, `workflow_steps.description` | NULL |
| `workflow_steps.x`, `y` | NULL — designer coordinates, read by nothing |
| `workflow_actions.action_type` | NULL — **do not default it to 0**; the domain is unknown (`wflo.md` §3.5) |
| `workflow_actions.settings` | NULL |
| `workflow_instances.properties` | NULL, or `name=value,…` (§5 check 8) |
| `workflow_instances.clsid` / `objid` | **`0`** — these point *outside* the file |
| `workflow_instances.last_snapshot` | NULL — format unrecorded, written by nothing |

### Always fixed at insert — never take these from the user

| Column | Value |
|---|---|
| `id`, on every table | **omitted** (§2) |
| `workflow_instances.creation_time` | now, UTC |
| `workflow_instances.modification_time`, `last_user_modification_time` | = `creation_time` at insert; you maintain them afterwards (§5 check 9) |
| `workflow_instances.instance_type` | **`100000`** — the only value the code produces (`wflo.md` §3.3) |
| `workflow_instances.status` | **`20000`** START at creation (§3) |
| `workflow_instances.workflow_step_id` | the process's `start_step_id`, or **`−1`** if there is none |
| `workflow_steps.enabled`, `workflow_actions.enabled` | `1` (`wflo.md` §3.4) |

**Stop-and-ask rule.** If a value is needed for `workflow_actions.action_type`,
`workflows.priority` or `workflow_documents.document_type`, stop: none has an established
domain (`wflo.md` §3.5–3.6). Ask which integer, record it in `wflo.md` §3 in the same change,
and never invent one. Do **not** guess `action_type` from `SOBJ_SCRIPT_TYPE` — that connection
is an inference about a column nothing reads.

---

## 5. Pre-flight checks

Run all of these before opening the write transaction. **Nothing in the database enforces any
of them** — no foreign keys, no unique constraints, and no indexes to make the checks cheap.

1. **Process name is unique.** Every code path resolves a process by name and takes the first
   match (`wflo.md` §9.5), so a duplicate silently shadows one of them:
   ```sql
   SELECT id, name FROM workflows WHERE name = :process;   -- must return nothing
   ```
2. **Step names are unique within the process, and distinct from every process name.** The
   second half is the non-obvious one: `MoveTo` tries `TransferTo` — a **`workflows`** lookup —
   before matching a step, so a step named like a process transfers the case instead of
   advancing it (`wflo.md` §9.6):
   ```sql
   SELECT id, name FROM workflow_steps WHERE workflow_id = :workflow_id AND name = :step;
   SELECT id, name FROM workflows      WHERE name = :step;   -- both must return nothing
   ```
   Bear in mind the two matchers disagree on case: `MoveTo` is case-**insensitive**, the SQL
   path is case-**sensitive** (`wflo.md` §9.6). Treat names as case-sensitive and never let two
   differ only by case.
3. **Parents exist**, using `−1` as the sentinel, not `0`:
   ```sql
   SELECT 1 FROM workflows        WHERE id = :workflow_id;
   SELECT 1 FROM workflow_actions WHERE id = :workflow_action_id;
   SELECT 1 FROM workflow_steps   WHERE id = :last_step_id;
   SELECT 1 FROM workflow_steps   WHERE id = :next_step_id;
   ```
4. **The step belongs to the process** you think it does — `workflow_steps.workflow_id` is set
   even though the engine ignores it (`wflo.md` §9.6), and your queries depend on it:
   ```sql
   SELECT workflow_id FROM workflow_steps WHERE id = :step_id;
   ```
5. **No self-edge, and no duplicate edge.** Nothing prevents either, and the engine's only
   loop guard is a counter of 16 (`wflo.md` §2.4):
   ```sql
   SELECT :last_step_id = :next_step_id AS is_self_edge;   -- must be 0
   SELECT 1 FROM workflow_paths
    WHERE last_step_id = :last_step_id AND next_step_id = :next_step_id;   -- must be empty
   ```
6. **Every non-terminal step has an action with a non-empty `script`.** An empty `script`
   suspends the case at `40101` rather than skipping the step (`wflo.md` §2.5) — the reference
   fixture gets this wrong on all three of its actions, which is why it cannot run:
   ```sql
   SELECT s.id, s.name FROM workflow_steps s
   LEFT JOIN workflow_actions a ON a.id = s.workflow_action_id
   WHERE s.workflow_id = :workflow_id
     AND s.step_type NOT IN (1000, 9000)
     AND IFNULL(a.script,'') = '';
   ```
7. **The graph is well-formed** before you declare the process ready — exactly one Start, at
   least one End, nothing unreachable, no dead ends. `wflo.md` §7 has the unreachable-step and
   dead-end queries; run both.
   ```sql
   SELECT step_type, COUNT(*) FROM workflow_steps
   WHERE workflow_id = :workflow_id GROUP BY step_type;   -- expect one 1000 and one+ 9000
   ```
8. **`properties` parses as `name=value,…`, and no value contains `,` or `=`.** Nothing
   escapes them and the corruption is silent (`wflo.md` §6). Build the whole string yourself;
   do not use the script-facing `SetProperty`, which discards prior properties
   (`WFL-BUG-008`).
9. **You are the only thing that will touch `modification_time`.** No code path updates it
   after insert (`wflo.md` §9.4), so include it in every `UPDATE` you write, alongside
   `last_user_modification_time`/`last_user_id`/`last_user` when a person is responsible.
10. **STOP if an unknown code value is needed** — §4's stop-and-ask rule.
11. **Length limits.** `VARCHAR(n)` is not enforced by SQLite, so check in code:
    `workflows.name` 128 · `description` 1024 · `workflow_steps.name` **256** ·
    `workflow_instances.properties` **4096** · `last_user` 128 · `last_snapshot` 8192 ·
    `workflow_actions.name` 128 · `settings` 8192 · `workflow_documents.name` 256 ·
    `description`/`properties` 4096 · `file_path` 256 · `workflow_settings.name` 1024 /
    `value` 8192. `workflow_actions.script` is **unbounded**.
    Note `workflow_instances.name` is declared **INTEGER** and holds text
    (`wflo.md` §9.3) — there is no width to check, but do not store anything that looks like a
    number unless you mean it, because INTEGER affinity will convert `'12'` to `12`.
12. **Duplicate scan — warn, do not block.** For **prefix** matching use
    `substr(col,1,n) = :prefix`, **never** `LIKE :prefix || '%'` — in SQLite `LIKE`, `_`
    matches any single character, which has already caused silently skipped records during a
    real import in this repo. Step names here look like `Task.1.1`, and process names carry
    `_` and `.` freely:
    ```sql
    SELECT id, name FROM workflow_steps WHERE substr(name,1,:n) = :prefix;
    ```

---

## 6. Procedure — define a process

**One transaction, in dependency order.** A step whose `workflow_action_id` points at nothing,
or a path referencing a step that does not exist yet, is invisible to every query in
`wflo.md` §7 and nothing will flag it.

The order is **actions → process → steps → paths → `start_step_id`**, because steps reference
actions, paths reference steps, and `start_step_id` references a step.

```sql
BEGIN IMMEDIATE;

-- 1. The actions. script is SOURCE TEXT with an entry point called Main (wflo.md 3.7).
--    action_type stays NULL until its domain is settled (wflo.md 3.5).
INSERT INTO workflow_actions (name, action_type, description, script, enabled, settings)
VALUES (:action_name, NULL, :action_description, :script, 1, :settings);
-- repeat per action; keep each new id

-- 2. The process. Leave start_step_id NULL for now - the step does not exist yet.
INSERT INTO workflows (name, description, creation_time, priority, start_step_id)
VALUES (:process, :description,
        strftime('%Y-%m-%d %H:%M:%S','now'),          -- UTC. NULL on the reference row;
        NULL,                                          -- priority domain unknown (3.6)
        NULL);
-- keep this id as :workflow_id

-- 3. The steps. step_type: 1000 Start, 2000 Automatic, 3000 User, 9000 End (wflo.md 3.2).
--    Start and End steps take workflow_action_id = -1 (they run nothing).
INSERT INTO workflow_steps (workflow_id, name, description, step_type,
                            workflow_action_id, enabled, x, y)
VALUES (:workflow_id, :step_name, :step_description, :step_type,
        :workflow_action_id,                           -- -1 for Start/End (wflo.md 4)
        1, NULL, NULL);
-- repeat per step; keep each new id

-- 4. The edges. No workflow_id column: the edge table is global (wflo.md 2.4).
INSERT INTO workflow_paths (last_step_id, next_step_id)
VALUES (:last_step_id, :next_step_id);
-- repeat per edge

-- 5. Now record the entry point. Nothing reads it today, but it is the only place the
--    entry step can be stored, and WFL-BUG-001 is expected to be fixed by reading it.
UPDATE workflows SET start_step_id = :start_step_id WHERE id = :workflow_id;

COMMIT;
```

Three things worth stating explicitly:

- **`workflow_action_id = −1` on Start and End steps**, not `0` and not NULL. `−1` is this
  file's sentinel for an absent reference inside it (`wflo.md` §4), and `RunInstance` returns
  before touching the action on an `END` step anyway (`wftask.cpp:258`).
- **There is no condition column on `workflow_paths`.** A step with two outgoing edges — like
  the reference's `Start` — offers a choice the data cannot express; the choice is made by the
  script calling `Instance.MoveTo("<step name>")` (`wflo.md` §2.4). So a branch point is
  encoded in the *script*, and the paths merely declare which targets are legal.
- **Run §5 checks 6 and 7 after the transaction commits**, not before — they are properties of
  the finished graph. If either fails, fix it in a second transaction and tell the user the
  process is not yet runnable.

---

## 7. Procedure — create an instance

Mirrors `CWorkflowInstance::Create` (`wfinst.cpp:165`), **plus the one thing it forgets**: the
starting step.

```sql
BEGIN IMMEDIATE;

INSERT INTO workflow_instances (
  workflow_id, workflow_step_id, name, instance_type,
  creation_time, modification_time, last_user_modification_time,
  status, properties, clsid, objid,
  last_user_id, last_user, last_snapshot
)
SELECT
  w.id,
  -- The fix for WFL-BUG-001: start at the declared entry step, or -1 if there is none.
  -- The engine writes -1 unconditionally; we do better and say so (wflo.md 9.1).
  COALESCE(NULLIF(w.start_step_id, 0), -1),
  :case_name,
  100000,                                          -- instance_type (wflo.md 3.3)
  strftime('%Y-%m-%d %H:%M:%S','now'),             -- UTC (wflo.md 4)
  strftime('%Y-%m-%d %H:%M:%S','now'),
  strftime('%Y-%m-%d %H:%M:%S','now'),
  20000,                                           -- STATUS_START, ladder A (section 3)
  :properties,                                     -- name=value,name=value or NULL
  :clsid, :objid,                                  -- 0 when the case is about nothing (4)
  0, '', NULL
FROM workflows w
WHERE w.name = :process;                           -- by NAME, as the engine does

COMMIT;
```

Using `INSERT … SELECT … WHERE w.name = :process` means **a wrong process name inserts nothing
at all** rather than writing a row with `workflow_id = −1`, which is what `Create` does when
`GetWorkflowID` misses (`wfinst.cpp:170`). Check `changes()` — or `cur.rowcount` in Python —
and report "no such process" rather than reporting success.

If the case is *about* a business object, set `clsid` and `objid` together (`wflo.md` §5).
`clsid` must be a real code from `ObjectTypeInfo.h`, and two values will not route:
**`2018`** (`TypeQuote`, which falls through both range tests in
`ObjectTrader::GetDatasource`) and anything in **7000–8999** (no branch exists). Neither can
be validated from inside this file.

---

## 8. Procedure — advance an instance

There are two ways, and they behave differently. Prefer the first.

**By step name, validating the edge** — what a script's `MoveTo` is supposed to do:

```sql
BEGIN IMMEDIATE;

UPDATE workflow_instances
SET workflow_step_id = (
      SELECT s.id FROM workflow_steps s
      WHERE s.name = :next_step_name
        AND s.id IN (SELECT p.next_step_id FROM workflow_paths p
                     WHERE p.last_step_id = workflow_instances.workflow_step_id)
    ),
    status = CASE
      -- End step -> terminal. User step -> park. Otherwise running. (wflo.md 3.2)
      WHEN (SELECT s.step_type FROM workflow_steps s WHERE s.name = :next_step_name
             AND s.id IN (SELECT p.next_step_id FROM workflow_paths p
                          WHERE p.last_step_id = workflow_instances.workflow_step_id))
           = 9000 THEN 90000
      WHEN (SELECT s.step_type FROM workflow_steps s WHERE s.name = :next_step_name
             AND s.id IN (SELECT p.next_step_id FROM workflow_paths p
                          WHERE p.last_step_id = workflow_instances.workflow_step_id))
           = 3000 THEN 31000
      ELSE 30000
    END,
    modification_time = strftime('%Y-%m-%d %H:%M:%S','now'),
    last_user_modification_time = strftime('%Y-%m-%d %H:%M:%S','now'),
    last_user_id = :user_id,
    last_user    = :user_name
WHERE id = :instance_id
  -- refuse the move unless the edge exists: no FK enforces this
  AND EXISTS (SELECT 1 FROM workflow_steps s
              JOIN workflow_paths p ON p.next_step_id = s.id
              WHERE s.name = :next_step_name
                AND p.last_step_id = workflow_instances.workflow_step_id);

COMMIT;
```

The `WHERE … EXISTS` clause is the point: **it refuses a move along an edge that does not
exist**, whereas the engine's `MoveTo` (`wftask.cpp:798`) writes the step id without
re-checking the path, and the odesk `MoveTo` throws only after already mutating status
(`wflo.md` §9.6). Check `changes()`; zero means the move was illegal, not that it was a no-op.

This also fixes three defects in one statement, and it is worth knowing which: it sets
`modification_time` (nothing else does — `wflo.md` §9.4), it evaluates `END` and `USER`
exclusively rather than with the engine's missing `else` (`wflo.md` §9.6), and it sets a status
for an `AUTOMATIC` step, which the odesk path leaves untouched.

**By step id, unvalidated** — only when the user supplies an id deliberately:

```sql
UPDATE workflow_instances
SET workflow_step_id = :step_id, status = 30000,
    modification_time = strftime('%Y-%m-%d %H:%M:%S','now')
WHERE id = :instance_id;
```

Reject `:step_id <= 0` before running it: the engine does the same (`if( iStepID <= 0 )
return;`, `wftask.cpp:795`), which conveniently rejects both sentinels.

---

## 9. Procedure — suspend, resume, end

All three are a status change plus the timestamps nothing else maintains. Use ladder A (§3).

```sql
-- Suspend
UPDATE workflow_instances
SET status = 40000,                                  -- STATUS_SUSPENDED
    modification_time = strftime('%Y-%m-%d %H:%M:%S','now')
WHERE id = :instance_id AND status IN (20000,30000,30100,30200,30300,31000);

-- Resume. Only from a suspended state - do not resurrect an ended or failed case,
-- which is what ResumeAll does (WFL-BUG-012, wflo.md 9.9)
UPDATE workflow_instances
SET status = 30000,                                  -- STATUS_RUNNING
    modification_time = strftime('%Y-%m-%d %H:%M:%S','now')
WHERE id = :instance_id AND status IN (40000, 40100, 40101, 40111, 40112);

-- End. Terminal. Prefer this to a delete (wflo.md 8 rule 15)
UPDATE workflow_instances
SET status = 90000,                                  -- STATUS_END
    modification_time = strftime('%Y-%m-%d %H:%M:%S','now')
WHERE id = :instance_id;
```

Each carries a status guard in the `WHERE`, so `changes() = 0` means "not in a state that
allows this" rather than "no such instance". Distinguish the two before reporting:

```sql
SELECT id, status FROM workflow_instances WHERE id = :instance_id;
```

**Do not use the IDL's `CloseInstance` semantics.** It *deletes* the instance row
(`wflo.md` §9.8), so closing a case destroys its history. `90000` is the right terminal state,
and `WFL-FEAT-007` exists because the distinction matters.

---

## 10. Procedure — purge instances

`CWorkflow::Purge` (`wflow.cpp:147`) deletes **instances only**, scoped to one process by
name, leaving the definition intact. Reproduce that, and dry-run first:

```sql
-- 1. what WOULD go
SELECT i.id, i.name, i.status, i.workflow_step_id, i.creation_time
FROM workflow_instances i JOIN workflows w ON w.id = i.workflow_id
WHERE w.name = :process
ORDER BY i.id;
```

Show that list to the user. Then:

```sql
BEGIN IMMEDIATE;

-- 2. documents first: there are no cascades (wflo.md 4), and Purge itself leaks them
DELETE FROM workflow_documents
WHERE workflow_instance_id IN (
  SELECT i.id FROM workflow_instances i JOIN workflows w ON w.id = i.workflow_id
  WHERE w.name = :process
);

-- 3. then the instances
DELETE FROM workflow_instances
WHERE workflow_id IN (SELECT id FROM workflows WHERE name = :process);

COMMIT;
```

Step 2 is an improvement on the engine, which does not do it — `Purge` deletes instances and
leaves `workflow_documents` rows pointing at ids that no longer exist. Mention that you did it.

To narrow the purge to finished cases only, add `AND i.status = 90000` to the dry run and
`AND status = 90000` to step 3. **Prefer that**: purging runnable cases loses work.

Deleting a **whole process definition** is a separate and more dangerous operation. There are
no cascades, so it is four deletes in dependency order — paths, steps, instances (and their
documents), then the process — and the `workflow_actions` rows are shared by nothing and
nothing else, so they must be found by the steps that referenced them *before* those steps are
deleted. Ask before doing it, and take a backup first.

---

## 11. Procedure — reconcile this file with the reference schema

**This is a decision, not a fix.** Read `wflo.md` §9.2 and §9.5 first, then put the choice to
the user rather than making it.

What is missing here, relative to `$EMPACT_DIR/samples/platform/wfl/wfltest/wflo.s3db`:

| Missing | Cost of leaving it | Cost of adding it |
|---|---|---|
| `workflow_instances.root_id`, `parent_id`, `flag` | sub-process composition cannot work — `GetParent`/`GetRoot` fail on the column (`WFL-BUG-006`, `-009`) | three nullable columns; `ALTER TABLE ADD COLUMN` is safe and reversible only by rebuilding the table |
| seven indexes | every lookup is a full scan, including the two hottest queries in the engine | write amplification, and a schema that no longer matches whatever produced this file |
| `name` declared INTEGER instead of VARCHAR(128) | affinity converts numeric-looking names; `ORDER BY` sorts oddly | SQLite cannot change a column type in place — requires a table rebuild |

The safe, reversible subset — if and only if the user agrees — is the columns and the indexes:

```sql
-- Verified on a copy. Run the whole thing or none of it.
BEGIN IMMEDIATE;

ALTER TABLE workflow_instances ADD COLUMN root_id   INTEGER NULL;
ALTER TABLE workflow_instances ADD COLUMN parent_id INTEGER NULL;
ALTER TABLE workflow_instances ADD COLUMN flag      INTEGER NULL;

CREATE INDEX IDX_WORKFLOWS_NAME                  ON workflows(name ASC);
CREATE INDEX IDX_WORKFLOW_ACTIONS_NAME           ON workflow_actions(name ASC);
CREATE INDEX IDX_WORKFLOW_PATHS_LAST_STEP        ON workflow_paths(last_step_id ASC);
CREATE INDEX IDX_WORKFLOW_SETTINGS_NAME          ON workflow_settings(name ASC);
CREATE INDEX IDX_WORKFLOW_STEPS_NAME_WORKFLOW    ON workflow_steps(workflow_id ASC, name ASC);
CREATE INDEX IDX_WORKFLOW_INSTANCES_NAME_WORKFLOW ON workflow_instances(name ASC, workflow_id ASC);
CREATE INDEX IDX_WORKFLOW_DOCUMENTS_NAME_INSTANCE ON workflow_documents(name ASC, workflow_instance_id ASC);

COMMIT;
```

If it is applied, then **in the same change**: set `root_id` and `parent_id` to `−1` on every
existing row and `flag` to `0` (matching the reference rows and this file's sentinel rule,
`wflo.md` §4); update `wflo.md` §2.1, §9.2 and §9.5; and record it in the change log below.

**Back up first**, and verify afterwards against what the code asks for:

```sql
SELECT parent_id, root_id, flag FROM workflow_instances LIMIT 1;   -- must not error
SELECT COUNT(*) AS indexes FROM sqlite_master WHERE type='index';  -- expect 7
```

What this **does not** fix: the engine still cannot select work, because `resume_at_time` and
`debug` are absent from the reference schema too (`wflo.md` §9.1). Adding *those* would be
inventing schema ahead of the upstream fix (`WFL-FEAT-003`, `WFL-FEAT-013`) — **do not**.

---

## 12. Runnable wrapper

Verified working against a copy of `wflo.s3db`. It enforces the ladder-A status rule, the `−1`
sentinel, the UTC convention, edge validation on a move, and the `modification_time` update
that no engine path performs.

```python
#!/usr/bin/env python3
"""Write helper for wflo.s3db.  No top-level side effects - safe to import."""
import sqlite3

DB = 'wflo.s3db'

NOW = "strftime('%Y-%m-%d %H:%M:%S','now')"     # UTC - never 'localtime' (wflo.md 4)

# CWorkflowInstance::STATUS - wfinst.h:45.  LADDER A ONLY (wflo.md 3.1).
STATUS = {'UNKNOWN': 10000, 'START': 20000, 'RUNNING': 30000,
          'RUNNING_CREATED': 30100, 'RUNNING_MODIFIED': 30200, 'RUNNING_DELETED': 30300,
          'WAITING_FOR_USER': 31000, 'SUSPENDED': 40000, 'SUSPENDED_ERROR': 40100,
          'NO_SCRIPT': 40101, 'NO_PROCESS': 40111, 'NO_STEP': 40112, 'END': 90000}

# IsRunnable() - wfinst.cpp:304
RUNNABLE = {20000, 30000, 30100, 30200, 30300}

# WorkflowAspect::STATUS - WflAspect.h:40.  Never write these; report them if found.
LADDER_B = {1000, 2018, 3000, 3010, 3020, 3030, 4000, 4010, 9000}

# CWorkflowStep::TYPE - wfstep.h:45
STEP = {'START': 1000, 'AUTOMATIC': 2000, 'USER': 3000, 'END': 9000}

INSTANCE_TYPE = 100000                          # the only value the code produces (3.3)
UNSET = -1                                      # inside this file; 0 for outside (4)


def _connect(db, readonly=False):
    db = db or DB               # resolve HERE, not in a default argument - see the note below
    con = sqlite3.connect(f'file:{db}?mode=ro', uri=True) if readonly else sqlite3.connect(db)
    con.isolation_level = None
    return con


def _rollback(con):
    """ROLLBACK only if a transaction is open.

    Pre-flight checks raise BEFORE 'BEGIN IMMEDIATE', so an unconditional ROLLBACK in the
    handler raises OperationalError('cannot rollback - no transaction is active') and
    masks the real error.  Caught while verifying this script.
    """
    if con.in_transaction:
        con.execute('ROLLBACK')


def define_process(name, steps, edges, *, description=None, db=None):
    """Create a process in one transaction.

    steps: list of dicts  {name, step_type, script=None, description=None,
                           action_name=None, action_settings=None}
           A step with step_type START or END must not carry a script.
    edges: list of (from_step_name, to_step_name)
    Returns {'workflow_id':int, 'steps':{name:id}, 'actions':{name:id}}.
    """
    con = _connect(db)
    cur = con.cursor()
    try:
        # --- pre-flight (section 5) --------------------------------------------------
        if cur.execute('SELECT 1 FROM workflows WHERE name = ?', (name,)).fetchone():
            raise ValueError(f'process {name!r} already exists; names must be unique '
                             '(wflo.md 9.5)')
        seen = set()
        for st in steps:
            if st['name'] in seen:
                raise ValueError(f'duplicate step name {st["name"]!r} in one process')
            seen.add(st['name'])
            if cur.execute('SELECT 1 FROM workflows WHERE name = ?', (st['name'],)).fetchone():
                raise ValueError(f'step {st["name"]!r} collides with a process name; MoveTo '
                                 'would transfer the case instead of advancing it '
                                 '(wflo.md 9.6)')
            if st['step_type'] not in STEP.values():
                raise ValueError(f'step_type {st["step_type"]} is not in {sorted(STEP.values())}')
            if st['step_type'] not in (STEP['START'], STEP['END']) and not st.get('script'):
                raise ValueError(f'step {st["name"]!r} has no script; it would suspend the '
                                 'case at 40101 (wflo.md 2.5)')
        if sum(1 for s in steps if s['step_type'] == STEP['START']) != 1:
            raise ValueError('a process needs exactly one Start step')
        if not any(s['step_type'] == STEP['END'] for s in steps):
            raise ValueError('a process needs at least one End step')
        names = {s['name'] for s in steps}
        for a, b in edges:
            if a == b:
                raise ValueError(f'self-edge on {a!r}; nothing prevents it and it loops')
            for n in (a, b):
                if n not in names:
                    raise ValueError(f'edge references unknown step {n!r}')
        if len(set(edges)) != len(edges):
            raise ValueError('duplicate edge')

        # --- write, in dependency order (section 6) ----------------------------------
        cur.execute('BEGIN IMMEDIATE')
        actions = {}
        for st in steps:
            if not st.get('script'):
                continue
            an = st.get('action_name') or f'{st["name"]}.Action'
            cur.execute("""INSERT INTO workflow_actions
                             (name, action_type, description, script, enabled, settings)
                           VALUES (?, NULL, ?, ?, 1, ?)""",
                        (an, st.get('description'), st['script'], st.get('action_settings')))
            actions[st['name']] = cur.lastrowid

        cur.execute(f"""INSERT INTO workflows
                          (name, description, creation_time, priority, start_step_id)
                        VALUES (?, ?, {NOW}, NULL, NULL)""", (name, description))
        wid = cur.lastrowid

        ids = {}
        for st in steps:
            cur.execute("""INSERT INTO workflow_steps
                             (workflow_id, name, description, step_type,
                              workflow_action_id, enabled, x, y)
                           VALUES (?,?,?,?,?,1,NULL,NULL)""",
                        (wid, st['name'], st.get('description'), st['step_type'],
                         actions.get(st['name'], UNSET)))
            ids[st['name']] = cur.lastrowid

        for a, b in edges:
            cur.execute('INSERT INTO workflow_paths (last_step_id, next_step_id) VALUES (?,?)',
                        (ids[a], ids[b]))

        start = next(s['name'] for s in steps if s['step_type'] == STEP['START'])
        cur.execute('UPDATE workflows SET start_step_id = ? WHERE id = ?', (ids[start], wid))
        cur.execute('COMMIT')
        return {'workflow_id': wid, 'steps': ids, 'actions': actions}
    except Exception:
        _rollback(con)
        raise
    finally:
        con.close()


def create_instance(process, case_name, *, properties=None, clsid=0, objid=0, db=None):
    """Create one case, starting at the process's declared entry step (section 7).

    Returns (instance_id, start_step_id).  Raises if the process does not exist.
    """
    if properties:
        # Every comma-separated fragment must be name=value (wflo.md 6).  Check them all -
        # an earlier version only looked when the string already contained ',' or '=', so a
        # bare 'novalue' passed straight through.  Caught while verifying this script.
        for pair in properties.split(','):
            if '=' not in pair:
                raise ValueError(f'properties fragment {pair!r} is not name=value '
                                 '(wflo.md 6)')
    con = _connect(db)
    cur = con.cursor()
    try:
        cur.execute('BEGIN IMMEDIATE')
        cur.execute(f"""
            INSERT INTO workflow_instances (
              workflow_id, workflow_step_id, name, instance_type,
              creation_time, modification_time, last_user_modification_time,
              status, properties, clsid, objid, last_user_id, last_user, last_snapshot)
            SELECT w.id, COALESCE(NULLIF(w.start_step_id,0), {UNSET}), ?, {INSTANCE_TYPE},
                   {NOW}, {NOW}, {NOW}, {STATUS['START']}, ?, ?, ?, 0, '', NULL
            FROM workflows w WHERE w.name = ?""",
            (case_name, properties, clsid, objid, process))
        if cur.rowcount != 1:
            raise ValueError(f'no process named {process!r} - nothing was inserted')
        iid = cur.lastrowid
        step = cur.execute('SELECT workflow_step_id FROM workflow_instances WHERE id = ?',
                           (iid,)).fetchone()[0]
        cur.execute('COMMIT')
        if step == UNSET:
            print(f'WARNING: instance {iid} has no start step - the process has no '
                  'start_step_id (WFL-BUG-001, wflo.md 9.1)')
        return iid, step
    except Exception:
        _rollback(con)
        raise
    finally:
        con.close()


def move_to(instance_id, next_step_name, *, user_id=0, user_name='', db=None):
    """Advance a case along a declared edge.  Returns the new (step_id, status).

    Refuses the move if no workflow_paths edge exists from the current step - which
    neither the engine nor the odesk layer checks (wflo.md 9.6).
    """
    con = _connect(db)
    cur = con.cursor()
    try:
        row = cur.execute('SELECT workflow_step_id, status FROM workflow_instances WHERE id = ?',
                          (instance_id,)).fetchone()
        if row is None:
            raise ValueError(f'no instance {instance_id}')
        cur_step, cur_status = row
        if cur_status in LADDER_B:
            raise ValueError(f'instance {instance_id} carries ladder-B status {cur_status} '
                             '(written by WorkflowAspect, invisible to the engine). Report '
                             'this rather than moving the case (wflo.md 3.1)')
        tgt = cur.execute("""
            SELECT s.id, s.step_type FROM workflow_steps s
            JOIN workflow_paths p ON p.next_step_id = s.id
            WHERE p.last_step_id = ? AND s.name = ?""", (cur_step, next_step_name)).fetchone()
        if tgt is None:
            legal = [r[0] for r in cur.execute("""
                SELECT s.name FROM workflow_steps s
                JOIN workflow_paths p ON p.next_step_id = s.id
                WHERE p.last_step_id = ? ORDER BY s.name""", (cur_step,))]
            raise ValueError(f'no edge from step {cur_step} to {next_step_name!r}. '
                             f'Legal next steps: {legal or "none - this is a dead end"}')
        step_id, step_type = tgt
        status = (STATUS['END'] if step_type == STEP['END'] else
                  STATUS['WAITING_FOR_USER'] if step_type == STEP['USER'] else
                  STATUS['RUNNING'])
        cur.execute('BEGIN IMMEDIATE')
        cur.execute(f"""UPDATE workflow_instances
                        SET workflow_step_id = ?, status = ?,
                            modification_time = {NOW},
                            last_user_modification_time = {NOW},
                            last_user_id = ?, last_user = ?
                        WHERE id = ?""",
                    (step_id, status, user_id, user_name, instance_id))
        cur.execute('COMMIT')
        return step_id, status
    except Exception:
        _rollback(con)
        raise
    finally:
        con.close()


def audit(db=None):
    """Report cases the engine can never run, and any ladder-B statuses present."""
    con = _connect(db, readonly=True)
    try:
        return {
            'ladder_b': con.execute(
                'SELECT id, status FROM workflow_instances WHERE status IN (%s)'
                % ','.join('?' * len(LADDER_B)), tuple(sorted(LADDER_B))).fetchall(),
            'no_step': con.execute(
                f'SELECT id, status FROM workflow_instances WHERE workflow_step_id = {UNSET}'
            ).fetchall(),
            'not_runnable': con.execute(
                'SELECT id, status FROM workflow_instances WHERE status NOT IN (%s)'
                % ','.join('?' * len(RUNNABLE)), tuple(sorted(RUNNABLE))).fetchall(),
            'processes_without_start': con.execute(
                'SELECT id, name FROM workflows WHERE IFNULL(start_step_id,0) <= 0').fetchall(),
        }
    finally:
        con.close()


if __name__ == '__main__':
    import sys
    print('This module is a library. Import it, or edit the calls below.', file=sys.stderr)
```

The `if __name__ == "__main__":` guard is mandatory, not stylistic. An unguarded import script
in this repo was once `import`ed to "dry run" it and re-executed its writes and its backup copy
for real, destroying the only pre-change snapshot.

**And `db=None`, not `db=DB`, is equally deliberate.** A Python default argument is bound
**once, when the function is defined**, so a module-level `DB` reassigned by the caller —

```python
import wflo_helper as h
h.DB = '/tmp/test.s3db'      # has NO effect on a parameter declared db=DB
```

— is silently ignored and every write lands on the **original** path. *This is not
hypothetical: it happened while verifying this document.* Eleven rows were written into the
live `wflo.s3db` before the mistake was caught; the file was restored from its recorded row
counts and `sqlite_sequence` values and `VACUUM`ed back to its original 12,288 bytes, and the
schema was diffed against a pre-test capture to confirm nothing else had changed. Resolve the
path **inside** the function, and when you test, **pass `db=` explicitly** rather than
reassigning the module global.

`move_to` refusing an undeclared edge, and listing the legal alternatives in the error, is the
main reason to use this wrapper rather than raw SQL: neither the engine nor the odesk layer
performs that check (`wflo.md` §9.6).

---

## 13. Verify and report

Read back on a **fresh** connection, with the definition joined:

```sql
SELECT i.id AS instance, w.name AS process, i.name AS case_name,
       i.workflow_step_id AS step_id, s.name AS step, s.step_type,
       i.status,
       CASE WHEN i.status IN (20000,30000,30100,30200,30300)
            THEN 'runnable' ELSE 'not runnable' END AS engine_view,
       i.instance_type, i.properties, i.clsid, i.objid,
       i.creation_time, i.modification_time, i.last_user
FROM workflow_instances i
LEFT JOIN workflows      w ON w.id = i.workflow_id
LEFT JOIN workflow_steps s ON s.id = i.workflow_step_id
WHERE i.id = :new_id;
```

Confirm, every time:

- the id is in the expected range — **≥ 4** for an instance, **≥ 7** for a process
  (§2); a value of 1 means the sequence was not what this document says and §2 needs re-checking;
- `process` is **not NULL** — a NULL means `workflow_id` did not resolve, which is what
  `Create` produces on a bad process name (§7);
- `status` is a **ladder A** value, and `engine_view` says what you expect (§3);
- `step` is **not NULL** unless `step_id` is `−1` on purpose — a NULL name with a non-negative
  id means the step does not exist;
- `instance_type` is `100000`;
- `creation_time` is **UTC** — compare against `strftime('%Y-%m-%d %H:%M:%S','now')` and
  expect a match to the second, not against the wall clock;
- `modification_time` moved if you updated the row — nothing else will move it
  (`wflo.md` §9.4). Note the granularity: timestamps are to the **second**, so a create and a
  move in the same second are indistinguishable. *Observed while verifying §12.* Compare the
  step and status instead when the two happen close together;
- `properties` parses as `name=value,…`;
- the integrity sweep in `wflo.md` §7 returns all zeros **except**
  `workflows.start_step_id_unset`, which should now also be 0 if you followed §6 step 5 — it is
  `1` on the reference fixture, which is `WFL-BUG-001` in data;
- the unreachable-step and dead-end queries in `wflo.md` §7 return nothing.

Then report the **instance id**, the process name, the current step *by name*, the status *with
its ladder A label*, and — plainly — **that nothing will advance this case on its own**
(`wflo.md` §9.1). The last point is not a caveat to bury; it is the operative fact.

---

## 14. Failure handling

| Situation | Action |
|---|---|
| Any pre-flight check fails | `ROLLBACK`, write nothing, tell the user which check failed and what the legal options are. `move_to` already lists the legal next steps. |
| `no such column: resume_at_time` / `debug` | Expected. That is the engine's own due-work query, and the columns exist in no version of this schema (`wflo.md` §9.1). **Do not add them** — §11. |
| `no such column: parent_id` / `root_id` / `flag` | Expected in *this* file; present in the reference (`wflo.md` §9.2). Sub-processes cannot work here. Adding them is §11, and it is a decision. |
| `no such table: documents` / `activities` | Expected — both are wrong table names in the Cortex odesk layer (`wflo.md` §9.7). The real tables are `workflow_instances` and `workflow_steps`. |
| A query on `oid` returns the wrong row | `oid` is a SQLite alias for `rowid`, so it silently matches the instance's own id. The column you want is **`objid`** (`wflo.md` §9.7) — this one fails silently, so check for it explicitly. |
| An instance carries status `3010` (or any ladder-B value) | **Report it, do not rewrite it.** It means `WorkflowAspect` ran, which is information (§3). Ask before normalising. |
| An instance has `workflow_step_id = -1` | It never got a start step (`WFL-BUG-001`). Set it from `workflows.start_step_id` if that is populated; if it is not, the process definition is incomplete (§6 step 5). |
| A case will not advance | Check in this order: is `status` runnable (§3); is `workflow_step_id` ≥ 0; does an edge exist from that step; does the target step's action have a non-empty `script` (§5 check 6). The `audit()` helper in §12 reports the first three. |
| Two processes share a name | Every code path takes the first match (`wflo.md` §9.5). Rename one — and tell the user which lookups may have been resolving to the wrong process. |
| A step name matches a process name | `MoveTo` transfers the case to that process instead of advancing it (`wflo.md` §9.6). Rename the step. |
| A move works from a script but not from the IDL, or vice versa | Case sensitivity: `MoveTo` is case-insensitive, the SQL path is case-sensitive (`wflo.md` §9.6). Make the names match exactly. |
| Timestamps look hours out | You used `'localtime'`. This file is UTC (`wflo.md` §4). Fix the rows, and note that the engine's due-work comparison against `c_time::GetGMT()` was wrong meanwhile. |
| `modification_time` never changes | Expected of the engine; **not** of you (§5 check 9). Include it in every `UPDATE`. |
| Properties keep disappearing | If a script used `Instance.SetProperty`, that is `WFL-BUG-008` — each call discards the previous ones (`wflo.md` §6). Write the whole list in one statement. |
| A query is slow | There are **no indexes** in this file (`wflo.md` §9.5). Not a data fault. §11 adds them, by decision. |
| `database is locked` | Another writer holds it — possibly the `proc` daemon, since this file is live-wired. Wait and retry once; **do not** delete the `-journal` file. |
| Exception mid-transaction | `ROLLBACK`. A gap in autoincrement ids afterwards is normal; so is the pre-existing gap at 1–6 (§2). |
| Inserted the wrong values | **`UPDATE`, never delete-and-reinsert** — the id is referenced by `workflow_documents` and by any `objid` pointing back. Set `modification_time` in the same statement. |
| A case must be cancelled | `40000` SUSPENDED, or `90000` END if it is genuinely finished (§9). **Do not delete**, and do not use the IDL's `CloseInstance`, which deletes the row (`wflo.md` §9.8). |
| A whole process must go | Four deletes in dependency order, one transaction, backup first — §10. Nothing cascades. |

**Back up before any bulk or unusual write:**
`cp wflo.s3db wflo.s3db.$(date +%Y%m%d%H%M%S).bak` — timestamped, so a second run cannot
overwrite the only good snapshot. This matters more here than for the other two files in this
directory, because the `proc` daemon can open this one.

---

## 15. Maintaining this file

- **Three decisions are open** and each needs an answer recorded in `wflo.md` §3:
  `workflow_actions.action_type` (§3.5 there), `workflows.priority` (§3.6) and
  `workflow_documents.document_type` (§3.6). `action_type` is shared with
  `mq.mq_actions` and `proc.scheduled_tasks` — **settle it in all three files at once**
  (`../proc/proc.md` §2.2).
- **The schema reconciliation in §11 is the largest open item.** If it is applied, update
  `wflo.md` §2.1, §9.2 and §9.5, backfill the sentinel values, and log it below.
- **Re-read the engine sources before trusting `wflo.md` §9.** Thirty upstream findings are
  open in `$EMPACT_DIR/bugs/wfl/INDEX.md` and they are being actively worked; §9 cites line
  numbers precisely so they can be re-checked. `DOCGEN.INSTRUCTIONS.md` §5 exists because a
  note in `im.md` about `GetStatusValue` went stale exactly this way.
- **If `WFL-BUG-001` or `WFL-BUG-002` is fixed upstream, this document changes materially.**
  Instances would start acquiring steps and advancing on their own, `start_step_id` would
  become load-bearing rather than advisory (§6 step 5), and `resume_at_time` would need to
  exist. Re-run the `DOCGEN` §2 probe and reconcile every count and claim.
- **If `/sys/config/workflow.xml` ever appears**, `WorkflowAspect` becomes live and ladder-B
  statuses will start being written for real (`wflo.md` §5). That makes §3's detection query a
  routine check rather than a curiosity, and it makes the two-ladder conflict an operational
  problem rather than a documented one. Raise it immediately if you see that file.
- **If a row is ever observed being executed**, say so in both documents — every behavioural
  claim in this pair is currently derived from source and from the reference fixture, never
  from a running engine.
- **Keep the reference fixture in view.** It is the only populated copy of this schema, and its
  three instances are a worked example of `WFL-BUG-001`. If it is ever updated upstream,
  re-diff it against this file (`wflo.md` §9.2, §9.5) — that diff is the second thing in this
  pair most likely to rot, after the counts.
- When a **new procedure** is worked out (sub-process composition once §11 is done, bulk import
  of process definitions, migrating instances between processes), add it as a numbered section
  in the same shape: inputs → pre-flight → transaction → verification.
- When a **step turns out to be wrong**, correct it in place rather than appending a caveat —
  this file is meant to be followed literally.
- **Verify before documenting.** Test on a copy (`cp wflo.s3db /tmp/test.s3db`), and use a copy
  of the reference fixture for anything that needs rows. Never on the live file.
- Note the change in the log below.

### Change log

| Date | Change |
|---|---|
| 2026-08-17 | Created from [`../DOCGEN.INSTRUCTIONS.md`](../DOCGEN.INSTRUCTIONS.md) against an emptied `wflo.s3db` (7 tables, 0 rows, **five non-zero `sqlite_sequence` values**). Established by execution that ids resume at **7 / 21 / 8 / 4 / 4** with two tables at 1 (§2), and that these match the reference fixture's live ids exactly — evidence that this file is an older snapshot of the same database (`wflo.md` §4). Procedures §6–§11 and the §12 wrapper verified on a copy; every read-side query additionally verified against the populated reference fixture, so the outputs quoted in `wflo.md` are real. **Code values here are authoritative**, from `wfinst.h`, `wfstep.h` and `WflAspect.h`, and corroborated by real rows — the first pair in this directory where that is true. Recorded the **two-ladder status conflict** (§3, `wflo.md` §3.1) and the two defects that stop the engine selecting any work (`wflo.md` §9.1), both confirmed by running the failing statements. Three code domains left unknown, and the schema reconciliation in §11 left open as a decision (§15). |
<footer class="copyright" />
