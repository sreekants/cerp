# 0002 — Read-only decision-support MVP

| | |
|---|---|
| **Status** | Accepted (owner delegated the decisions, 2026-11-07) |
| **Date** | 2026-11-07 |
| **Requirements** | MPC001-023, -060, -061, -088, -165, -201, -202, -208, -213, -217, -219, -240, -245, -249, -252, -253, -256, -268, -269, -272, -276 |

## Context

The owner set the read-only tickets for teams, projects, contacts, task lists, tickets, milestones,
opportunities and the timeline to Critical, and asked for the minimum viable read-only server for
decision support, deciding what was needed on the way. Several tickets depended on write tickets or on
owner decisions that were still open.

## Decision

**Scope.** Three tool packs, all `readOnlyHint: true`, enabled by `tools.packs`: `pm` (search projects,
project overview, my tasks, workload, board, timeline), `crm` (search accounts, customer 360, find
contact, find account, pipeline, forecast, sales teams, timeline) and `personal` (my day, weekly review).
The read tools read data the webos web UI already writes; the dependencies of MPC001-213, -217, -219,
-240 and -245 on write tickets are not needed for reading and were not built.

**Identity (MPC001-060).** A call is made as exactly one enabled webos user from `security.users`: the
static token's user, an OAuth principal mapped by issuer and subject in `auth.principals`, or, for
`cerp stdio` only, `auth.local_user` (refused alongside HTTP auth; the HTTP app refuses to start with it).
`users.enabled` is read fail-closed: only `1`, `Y`, `yes`, `true` count as enabled. Results are cached for
at most 60 s.

**Authorization (MPC001-061).** One function, `cerp.auth.authorize`, ports `AuthenticationAspect`:
`<P>.DenyAll` denies, `<P>.AllowAll` or `<P>.View` allows, otherwise only administrators (group 1) pass,
and every bypass is audited. It is stricter than webos: rights are matched exactly (WOS-BUG-035);
unknown verbs are denied (WOS-BUG-034); a model without `AccessPrivilege` requires its own
`<Model>.View` instead of being open (WOS-BUG-033); the "no security.xml" mode is never honoured; an
unreadable security database denies. Quotes and sales teams have no rights in webos and are guarded by
`Opportunity` rights. Each section of an overview is guarded by its own model; sections the caller
cannot read are null. The parity test against webos (MPC002-007) is still to be written.

**Ownership (MPC001-165).** webos applies owner checks only to users, groups, memberships, settings and
the server (`HandleAdminMethods`); no pm or crm model has one, so the read tools apply none. Personal
records (waiting-fors, maybes) are visible only to their owner, administrators included (MPC001-243).

**Vocabulary (MPC001-201, -249).** Labels come from `lang.en.s3db` as recorded in `pm.md` §3, `crm.md` §3
and `im.md` §3. Codes without a label are reported as `unknown`. A task is open unless Completed (70000)
or Cancelled (61000); status `-1` is deleted and hidden. Probabilities above 1 are read as percentages.

**Personal tasks (MPC001-202).** Option (a): a task list with no project (`project_id = 0`) in
`pm.todo_lists` is its owner's personal list. No schema change. Waiting-for and maybe status: open unless
70000, 61000 or -1 (live data holds 0, NULL or 10000).

**Paging (MPC001-023).** Signed cursors (HMAC-SHA256, 15 min) bound to the principal and the query
(page size excluded). Until MPC001-056 supplies a key, each process uses a random in-memory key, so
cursors do not survive a restart.

**SQL.** Tool SQL is constant text with bound values (optional filters as `(:x IS NULL OR col = :x)`),
on read-only connections. Each pack declares the tables and columns it reads; startup stops if any is
missing.

**Left out, and why.**
- Customer 360 does not show money owed (cfm receivables) or orders (scm): their status codes have no
  decided meaning, so "owed" and "open" cannot be computed truthfully.
- The crm timeline cannot show stage changes: webos keeps no stage history. It shows each deal's
  creation, expected close and current stage.
- Account search cannot filter by region or industry: only opportunities carry those columns.
- `pm.my_tasks` serves the caller only; querying another user (MPC001-213 requirement 2) is not built.
- Workload shows load only; there is no capacity data.

## Consequences

The read-only tools can be used from Claude Code (static tokens), Claude Desktop (stdio with
`auth.local_user`) or any OAuth client whose principals are mapped. Write tools, the authorization parity
test and the open owner decisions remain.
