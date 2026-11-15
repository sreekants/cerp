# 0004 — First crm write tools: contacts, customers, vendors and their links

| | |
|---|---|
| **Status** | Accepted (owner, 2026-11-09) |
| **Date** | 2026-11-09 |
| **Requirements** | MPC001-249, -250, -254, -255, -256, -259 |

## Context

The owner asked for write tools to add, change and delete contacts, customers (accounts) and vendors, to
link and unlink a contact with a customer, a vendor or a project, and to update a contact's description,
email and phone. The tickets left four questions open; the owner decided them on 2026-11-09.

## Decision

**Delete is `status = -1`** for accounts, contacts and vendors, as for to-do lists (decision 0003). This
replaces "set inactive" in MPC001-250 requirement 2 for the delete operation; Inactive (5000) stays
available as an ordinary status. No `DELETE` is issued on these tables: their ids are plain primary keys
and would be reused (`crm.md` §8 rule 3). Deleting a contact also clears any account's or vendor's
`contact_id` (primary contact) that points at it; deleting an account or vendor leaves its contacts linked.

**Vendor status reuses `OPTIONS.ACTIVE`**: 1000 Active, 5000 Inactive (and -1 deleted). New accounts,
contacts and vendors are written 1000.

**Unlinking a contact from a project deletes the `project_contacts` row.** The table has no status column and
an AUTOINCREMENT id, so a deleted id is never reused. This is the only `DELETE` cerp issues; the guardrail
lint (`tests/test_guardrails.py`) allows exactly that one statement and nothing else. Linking an existing
pair again only changes its role.

**Duplicates refuse creation.** `crm.create_account`, `crm.create_vendor` and `crm.create_contact` first run
the duplicate check of MPC001-256. If a likely duplicate exists (score 0.7 or more), nothing is written and the
candidates are returned; calling again with `confirm = true` creates the record anyway.

**Links.**
- A contact belongs to at most one account or one vendor (`crm.INSTRUCTIONS.md` §6): linking to a vendor while
  linked to an account (or the other way round) is refused; unlink first. `primary = true` also makes the
  contact the account's or vendor's `contact_id`. Unlinking clears both.
- A contact may be linked to any number of projects, each with an optional role (≤ 128 characters).

**Fields.** Contacts: names, title, company, description, email, mobile, business phone, business address,
web page, location, status. Personal fields (home address and phone, birthday, anniversary, spouse,
nickname) are neither written nor returned (MPC001-255 requirement 2, MPC001-249 requirement 5 undecided).
Accounts and vendors: name, description, type (`OPTIONS.BUSINESS.TYPE` for accounts; vendors have no type
list, so their type is not written), website, phone, the three address texts, comments, status.

**Rights** through `cerp.auth.authorize` (MPC001-061): `Account`, `Contact` and `Vendor` `.Add` / `.Edit` /
`.Delete`; linking changes the contact (`Contact.Edit`), and `primary` also the account or vendor (`.Edit`);
project links need `ProjectContact.Add` / `.Delete` (that model has no `AccessPrivilege`, so cerp requires its
own name, stricter than webos, WOS-BUG-033). A deleted record reads as not found.

**Ownership.** `owner_id` / `owner` of new accounts and vendors come from the caller; contacts have no owner.
Updates touch `modification_date` on accounts and vendors; contacts have no modification column.

## Consequences

- The C++ web UI must hide `status = -1` accounts, contacts and vendors; to be confirmed against the live screens.
- `CLAUDE.md` and MPC001-207 / -250 note the one allowed `DELETE`.
- Procedures: `crm.INSTRUCTIONS.md` §6.1–§6.4.
