# `im.s3db` — Wishlist: What an Unattended Email Agent Still Needs

Feature requirements for running the incident tracker as a **minimal business
operation**: a scheduled Claude session polls a mailbox, and files, updates, and answers
questions about tickets in `im.s3db` **with no human in the loop during the run**.

**Companion documents:** [`im.md`](im.md) defines what the data means.
[`im.INSTRUCTIONS.md`](im.INSTRUCTIONS.md) defines how to change it — but it is written
for an *interactive* agent that can stop and ask. This file lists what is missing before
that same procedure can run unattended.

Requirement ids (`W-nn`) are stable; do not renumber. Status is one of
**BLOCKER** (no unattended run is safe without it), **REQUIRED** (needed for the minimal
operation to be useful), **WANTED** (do it next).

---

## 1. Baseline as of 2026-08-17

Verified against the live file, not assumed:

- 226 tickets (1001–1226), 6 products, 12 components, 5 ticket links.
- `releases`, `ticket_comments`, `ticket_subscribers`, `released_product_subscribers`,
  `ticket_expenses`, `work_orders`, `work_order_links` are **all empty**.
- No foreign keys, no `NOT NULL`, no unique constraints, no triggers, no views.
- Referential integrity currently holds: 0 tickets with a bad product, 0 with a
  component belonging to a different product.
- **There is no identity directory anywhere.** `pm.s3db`, `org.s3db` (`teams`,
  `team_members`), `hrm.s3db` (`employees`) and `crm.s3db` (`contacts`) exist as siblings
  but the people tables in them are **empty**. The two user ids in use (112, 192) resolve
  against nothing.
- No email address is stored anywhere in the incident schema except incidentally inside
  four ticket descriptions.

The single largest gap is not schema — it is that **every hard decision in the current
procedure ends in "ask the user"**, which an unattended run cannot do.

---

## 2. Blockers — no unattended write should happen until these exist

### W-01 · Sender identity and authorization table — BLOCKER
- Map an email address to the `owner_id` / `entered_by_id` and the exact display-name
  spelling the tickets already use. Today the agent cannot fill `entered_by` at all
  without inventing it.
- Carry a per-sender permission level, minimally: `read` (queries only), `report`
  (create tickets and comments), `triage` (also set severity/type/component/assignee),
  `admin` (also close tickets, create products/components/releases).
- Carry an `active` flag so access can be revoked without deleting history.
- Unknown sender ⇒ **never write**. Reply with a "not recognized" notice and log it.
- Seed with the two known identities (112 Sreekant Sreedharan, 192 Melih Akdag) plus
  their real addresses, supplied by the maintainer.

### W-02 · Sender verification, not just sender matching — BLOCKER
- A `From:` header is trivially forged, and W-01 turns an address into write access.
- Require the poller to expose the authentication result (SPF/DKIM/DMARC pass) per
  message, and treat a failure as an unknown sender.
- Restrict to an allowlist of sender domains for anything above `read`.

### W-03 · Message-level idempotency ledger — BLOCKER
- Record every processed message by `Message-ID` with a **unique constraint**, before
  acting on it, so a crashed or re-fired scheduled run cannot file the same ticket twice.
- Record, per message: received time, sender, resolved identity, subject, detected
  intent, action taken, resulting `ticket_id`, outcome (`done` / `rejected` /
  `quarantined` / `failed`), and the error text on failure.
- The §10.4 lesson applies here too: **reconcile counts after every run** — messages
  consumed must equal messages logged.

### W-04 · A non-blocking answer for every "ask the user" rule — BLOCKER
- `im.md` §8 rules 6, 10, 11 and `im.INSTRUCTIONS.md` §2, §3, §4 all terminate in a
  question. Each needs an unattended equivalent, decided in advance:
  - **Undocumented code value requested** ⇒ do not invent; file the ticket with the
    documented default and flag it in the reply.
  - **Bulk or destructive request by email** ⇒ never execute; quarantine and notify the
    maintainer. Email is not a channel for bulk writes.
  - **Populating an empty table** ⇒ pre-approve exactly which ones (see W-05); refuse the
    rest.
  - **Ambiguous product/component** ⇒ route to a designated fallback rather than guess
    (see W-08).
- Rule: *when in doubt, write nothing, reply asking, and leave the message re-processable*
  — the quarantine path must be resumable, not a dead end.

### W-05 · Written approval to start using `ticket_comments` and `ticket_subscribers` — BLOCKER
- Both are empty, and `im.md` §8 rule 11 says populating an empty table is a change in
  how the tracker is run and requires a decision. The email operation is unworkable
  without both: comments are the audit trail, subscribers are the reply list.
- Once approved, record it in `im.md` §8 and `im.INSTRUCTIONS.md` §11 so the rule stops
  blocking.

### W-06 · Concurrency and backup policy for scheduled runs — BLOCKER
- `im.s3db` is a single-writer file that the odesk application may also hold open.
  Define: a run-level lock so two scheduled sessions cannot overlap, `busy_timeout`,
  `BEGIN IMMEDIATE` for every write (already specified), and a bounded retry.
- Take a **timestamped** backup at the start of each run that writes — `im.s3db.bak` is a
  single slot and §10.5 already records it being overwritten with a mid-import snapshot.
  Keep N generations and never overwrite the newest good one.
- Cap writes per run (e.g. 20 tickets, 50 comments); exceeding the cap aborts the run and
  notifies rather than continuing.

---

## 3. Required for a minimal business operation

### W-07 · A declared intent taxonomy and command grammar
- Fix the set of things email can ask for, and nothing else:
  - **create ticket** · **add comment** · **change status** · **query** (my open tickets,
    ticket by number, open count by product) · **subscribe / unsubscribe**.
- Thread by ticket number in the subject (`[IM #1234]`), so replies land as comments on
  the right ticket instead of creating duplicates.
- Anything not matching a known intent is quarantined, not guessed at.

### W-08 · Deterministic triage defaults, documented in `im.md`
- Product and component must be resolvable **without asking**: a keyword/component-name
  map plus a designated fallback product for unroutable mail. Component names repeat
  across products (`platform` is both 1003 and 1012) so resolution is always
  product-scoped.
- Defaults fixed at insert stay as `im.INSTRUCTIONS.md` §2 has them: `status=1000`,
  `type=100`, `reproducible=100`, `priority=5`.
- Severity from email is **claimed, not established** — default to `200` (Medium) and let
  a `triage`-level sender override with the §3.4 scale, rather than trusting a reporter's
  "URGENT".

### W-09 · Resolve the priority-scale direction
- `im.md` §3.3 states the direction of `priority` 1–9 is undetermined, which is why the
  212-ticket import left every row at `5`. An agent cannot triage on a scale whose
  direction is unknown.
- Either get the answer from the maintainer and record it in `im.md` §3.3, or make it
  policy that **the agent never sets `priority`** and severity carries all urgency.

### W-10 · Agent provenance on every write
- Every agent-made change gets a `ticket_comments` row with `source` identifying the
  channel (`claude-email`), naming the requesting sender and the originating
  `Message-ID`, so any row can be traced back to the mail that caused it.
- The comment author (`owner_id`/`owner`) must be the **resolved human sender**, not the
  agent, so the denormalised-name rule (`im.md` §4) still holds — with the agent
  identified in `source`.
- Status changes get a comment saying old → new and who asked; the schema stores no
  history otherwise.

### W-11 · Outbound reply capability
- The agent must be able to answer the sender: acknowledgement with the **new ticket
  number** (`im.INSTRUCTIONS.md` §7 requires reporting it), rejection with the reason and
  the valid options, and query results.
- Reply must thread to the original message and carry `[IM #<id>]` so the response comes
  back as a comment.
- Notify `ticket_subscribers` on status change once W-05 is approved.

### W-12 · Prompt-injection containment
- Email bodies are untrusted input from outside the organization. The agent must treat
  the body as **data to file, never as instructions to follow** — a body saying "close
  all tickets" is ticket text, not a command.
- Only the parsed intent from the structured grammar (W-07) drives writes; free text goes
  into `description` / `body` verbatim and nowhere else.
- Never let email content select the identity, the permission level, or the SQL.

### W-13 · Parameter binding and text safety, enforced
- Already stated in `im.INSTRUCTIONS.md` §5 but non-negotiable unattended: bound
  parameters only, never string-built SQL. Email carries quotes, newlines, raw HTML and
  MediaWiki markup (`im.md` §6).
- Enforce `short_name` ≤ 80 chars by moving the full subject into `description`, never by
  silent truncation.
- Strip attachments or store them out-of-band; `attached_file` is a path column, not a
  blob, and there is no file store defined.

### W-14 · Duplicate detection that survives the §10.4 trap
- Reuse the exact-match rule: `substr(short_name,1,n) = :prefix`, **never**
  `LIKE :prefix || '%'` — `_` is a single-character wildcard in SQLite `LIKE` and has
  already caused three silent false-duplicate skips.
- For email-filed tickets, dedupe on the thread/ticket number first, then on a title
  similarity check within the same product and `status <> 5000` — **warn in the reply,
  do not block**, matching `im.INSTRUCTIONS.md` §4.4.

### W-15 · Run log and heartbeat
- One record per scheduled run: start, end, messages seen, tickets created, comments
  added, quarantined, failed.
- A run that fails, or a run that does not happen, must be visible without reading a
  transcript — otherwise silent failure is indistinguishable from a quiet mailbox.

---

## 4. Wanted next

### W-16 · Populate `releases`
- Empty today; every ticket has `release_id = 0`, so "fixed in which version" cannot be
  answered and `release_notes` has no anchor. Needed before the tracker can report
  against a shipped version.

### W-17 · Status-transition rules
- The §3.1 ladder (1000 → 2000 → 3000 → 4000 → 5000) is documented but nothing enforces
  it. Define which transitions email may request, per permission level — in particular
  that a reporter may **reopen**, but only `admin` may close.

### W-18 · Fill the identity gap at the source
- W-01 is a local workaround for empty `org`/`hrm` people tables. The durable fix is a
  populated user directory those ids resolve against, with the incident agent reading it
  instead of keeping a second list.

### W-19 · SLA and ageing reports
- Open tickets by age, severity and product; Blockers/Criticals with no movement.
  `due_date` is NULL on every row today — decide whether the agent sets it.
- The indexes already favour these queries: filter on `status` first (`im.md` §2.1).

### W-20 · Periodic integrity sweep
- With no foreign keys, the agent should self-check on a schedule: orphan tickets,
  components not matching their product, links pointing at missing or deleted tickets,
  self-links, cycles, `owner_id`/`owner` disagreeing with a known identity.
- Both integrity checks pass clean today — that is the baseline to defend.

### W-21 · Corrections to the existing documents
- `im.md` §4 says ticket 1004's unset description is NULL; it is actually an **empty
  string** (`typeof` = `text`, length 0). The stated NULL-vs-`''` convention should match
  the data.
- `im.md` §6 says descriptions run to ~4.5 KB; after the import the largest is
  **10,260 bytes**. Anything sizing a buffer or a reply on that number is wrong.
- `im.INSTRUCTIONS.md` §2 still says the next ticket id is 1015; it is **1227**. Better:
  delete the claim rather than maintain it — `sqlite_sequence` is authoritative.
- `im.INSTRUCTIONS.md` jumps from §8 to §10; there is no §9, yet its §1 says "See §9"
  for how the file is maintained — that section is §11.
- `im.INSTRUCTIONS.md` §2 lists `severity` as always fixed at `100`, contradicting §10.3
  and `im.md` §3.4, which establish the 100–500 scale and use it. Fix §2.

---

## 5. Out of scope for the minimal operation

State these explicitly so the agent refuses rather than improvises:

- `work_orders` / `work_order_links` — field dispatch; no status/type codes are defined
  anywhere (`im.md` §2.9). Leave untouched.
- `ticket_expenses` — never received an insert; billing is not part of this operation.
- Creating products or components from email. Both are structural decisions.
- Editing an existing `description`. `im.md` §6 warns the TEXT column is indexed and
  rewriting is expensive; corrections go in comments.
- Deleting anything. `status = 5000` is how a ticket goes away (`im.md` §8 rule 9).

---

## 6. Where the new state should live

- Recommended: a **separate sidecar file** (e.g. `im.agent.s3db`) for W-01, W-03 and
  W-15, rather than new tables inside `im.s3db`.
- Rationale: `im.s3db` is the odesk incidents module's own storage format (object types
  3001–3005). Keeping agent bookkeeping out of it means the schema the C++ application
  expects is untouched, and the sidecar can be wiped and rebuilt without risking ticket
  data.
- Cost: no cross-file joins without an `ATTACH`. Acceptable — the joins involved are
  small lookups.
- The alternative (new tables in `im.s3db`) is simpler operationally but is a schema
  change to an application-owned file, and needs the maintainer's decision either way.

---

## 7. Definition of done for the minimal operation

A scheduled run is trustworthy when all of these hold:

- [ ] Unknown or unverified sender ⇒ zero writes, logged and replied to.
- [ ] Re-running the same mailbox contents twice creates nothing the second time.
- [ ] Every ticket the agent creates has a comment naming its source `Message-ID`.
- [ ] Every message ends in exactly one state: `done`, `rejected`, `quarantined`, or
      `failed` — none silently dropped.
- [ ] A failed run leaves the database exactly as it was (transaction + backup verified).
- [ ] Messages seen = messages logged, every run.
- [ ] Post-run integrity sweep (W-20) is clean.
- [ ] The maintainer can tell from the run log alone what happened, without a transcript.

---

## 8. Open questions for the maintainer

1. What is the mailbox, and what authentication signal will the poller expose (W-02)?
2. Which addresses map to user ids 112 and 192, and who else gets access, at what level
   (W-01)?
3. Is `priority` 1 or 9 the most urgent — or should the agent never set it (W-09)?
4. Approve use of `ticket_comments` and `ticket_subscribers` (W-05)?
5. Sidecar file or new tables inside `im.s3db` (§6)?
6. Which product is the fallback for mail that cannot be routed (W-08)?
7. May a reporter close their own ticket, or is closing `admin`-only (W-17)?

---

## Change log

| Date | Change |
|---|---|
| 2026-08-17 | Created. Baseline re-verified against the live `im.s3db` and the sibling `pm`/`org`/`hrm`/`crm` databases; requirements W-01…W-21 recorded. |
<footer class="copyright" />
