# Chat examples — test cases for the pm, personal and CRM tools

Prompts to post in a Claude chat connected to cerp, one per feature, with the tool Claude should call and the
result to check. They are written against the **test tenant** seeded by `tests/mvp_tenant.py`
(`build_security` + `seed_business`) on a copy of `data/template/*.s3db`. Never run them against real business
databases.

## Setup

- Seed a fresh test database folder with `tests/mvp_tenant.py`; enable the packs `pm`, `personal`, `crm`,
  `pm_write`, `personal_write`, `crm_write` and leave `writes` on.
- Connect as **alice** (user 2, groups Readers + Task editors) unless a case says otherwise. Bob (user 3) has
  read rights on projects and to-do lists only; nobody (user 5) has no rights; carol (user 4) is disabled.
- The seeded clock date is 2026-11-04. Run the cases top to bottom; later cases depend on earlier ones.
- After each write, check the row in SQLite (column given in **Check**). Deleted means `status = -1`, not a
  removed row (except the project-contact link, decision 0004).

### Seeded records used below

| Record | Handle | Notes |
|---|---|---|
| Project "Website rebuild" | `pm:project:1` | Alice's, In Progress, customer Acme AS |
| Project "Riverside" | `pm:project:3` | Bob's |
| To-do list "Build" | `pm:todo_list:1` | project 1, priority 7 (High) |
| To-do list "Alice personal" | `pm:todo_list:2` | no project |
| To-do list "Bob personal" | `pm:todo_list:3` | Bob's |
| Items "Write spec" … "Deploy" | `pm:todo_list_item:1`–`9` | 3 = "Test pages" (New), 6 = "Buy printer ink" |
| Reminder "Signed contract" | `personal:waiting:1` | Alice's, waiting on Kari |
| Reminder "Bob's private wait" | `personal:waiting:2` | Bob's |
| Customer "Acme AS" | `crm:account:1001` | contacts Kari Nordmann (1001), Ola Hansen (1002) |
| Customer "Globex Ltd" | `crm:account:1002` | |
| Customer "Gone Corp" | `crm:account:1003` | already deleted (status -1) |
| Vendor "Parts Supply AS" | `crm:vendor:1001` | |

---

## 1. Reading (sanity checks before writing)

| # | Prompt | Expected tool | Expected result |
|---|---|---|---|
| R1 | What projects are in progress? | `pm.search_projects` | "Website rebuild" (not "Old intranet", which is closed) |
| R2 | Show me the work breakdown of the Website rebuild project. | `pm.get_project` | Activity "Design", milestones Beta, Launch, Kickoff, list "Build" |
| R3 | What tasks are on my plate this week? | `pm.my_tasks` | "Build pages", "Test pages", "Deploy", "Buy printer ink"; not "Deleted task" or Bob's errand |
| R4 | Show the task board for Website rebuild. | `pm.board` | Items of list "Build" grouped by status |
| R5 | What does my day look like? | `personal.my_day` | Includes the reminder "Signed contract" (due 2026-11-05) |
| R6 | Give me my weekly review. | `personal.weekly_review` | Includes the maybes "Learn Rust" and "Fresh idea"; nothing of Bob's |
| R7 | Find customers with "Acme" in the name. | `crm.search_accounts` | Acme AS; "Gone Corp" never appears |
| R8 | Tell me everything about Acme AS. | `crm.get_account` | Contacts Kari and Ola, open deals "Big deal" and "Small deal", ticket "Login fails" |
| R9 | Is Kari Nordmann (kari@acme.no) already in the CRM? | `crm.find_contact` | Contact 1001 with a high score |
| R10 | What is in the sales pipeline? | `crm.pipeline` | Open deals only ("Won deal" excluded) |

## 2. To-do lists (pm_write)

| # | Prompt | Expected tool | Check |
|---|---|---|---|
| L1 | Create a to-do list "Launch checklist" in the Website rebuild project, description "Everything before go-live", high priority. | `pm.create_todo_list` | New `todo_lists` row: project_id 1, owner_id 2, priority 7, status 10000 |
| L2 | Create a personal to-do list "Errands" with low priority. | `pm.create_todo_list` | project_id 0, priority 1 |
| L3 | Rename the list "Launch checklist" to "Go-live checklist". | `pm.update_todo_list` | title changed, nothing else |
| L4 | Change the description of "Go-live checklist" to "Steps for launch day, 9 Nov". | `pm.update_todo_list` | description changed |
| L5 | Set the priority of the "Build" list to critical. | `pm.update_todo_list` | list 1 priority 9 |
| L6 | Set "Go-live checklist" to run from 2026-11-05 to 2026-11-09. | `pm.update_todo_list` | start_date / end_date set |
| L7 | Delete the to-do list "Errands". | `pm.delete_todo_list` | status -1; the list no longer appears in R3/R4 |
| L8 | Set the priority of "Build" to 3. | — | Refused or asked again: only 9, 7, 5, 1 are valid |

## 3. To-do list items (pm_write)

| # | Prompt | Expected tool | Check |
|---|---|---|---|
| T1 | Add a task "Check broken links" to the Build list, due 2026-11-07, estimated 2 hours, assigned to me. | `pm.create_task` | New `todo_list_items` row: todo_list_id 1, assigned_to 2, status 10000 |
| T2 | Add "Buy coffee" to my "Alice personal" list. | `pm.create_task` | todo_list_id 2 |
| T3 | Change the due date of "Test pages" to 2026-11-08 and the estimate to 6. | `pm.update_task` | item 3 due_date and estimated changed |
| T4 | Rename the task "Check broken links" to "Check links and redirects". | `pm.update_task` | description changed |
| T5 | Add a comment to "Test pages": "Waiting for the staging server". | `pm.set_task_comment` | item 3 comment set |
| T6 | Change the comment on "Test pages" to "Staging server ready, start Monday". | `pm.set_task_comment` | comment replaced (one comment per item) |
| T7 | Check off "Buy printer ink". | `pm.check_task` | item 6 status 70000 |
| T8 | Actually, "Buy printer ink" isn't done — uncheck it. | `pm.check_task` (done=false) | item 6 status 10000 (New) |
| T9 | Check off "Test pages". | `pm.check_task` | item 3 status 70000; R3 no longer lists it |

## 4. Reminders (personal_write)

| # | Prompt | Expected tool | Check |
|---|---|---|---|
| P1 | Remind me that I'm waiting on Ola for the signed NDA, due 2026-11-10, category work. | `personal.add_reminder` | New `personal_waitings` row: owner_id 2, waiting_on "Ola", category work |
| P2 | Rename the reminder "Signed contract" to "Signed contract from Acme". | `personal.rename_reminder` | waiting 1 title changed |
| P3 | Set the reminder "Signed NDA" to In Progress. | `personal.set_reminder_status` | status 20000 |
| P4 | Mark "Signed contract from Acme" as completed. | `personal.set_reminder_status` | status 70000; gone from R5 |
| P5 | Delete the reminder about the NDA. | `personal.delete_reminder` | status -1 |

## 5. Customers (crm_write)

| # | Prompt | Expected tool | Check |
|---|---|---|---|
| C1 | Add a customer "Initech AS", website initech.no, phone +47 23 45 67 89, type private company. | `crm.create_account` | New `accounts` row, owner_id 2, status 1000 |
| C2 | Add a customer "Acme" with website www.acme.no. | `crm.create_account` | **Not created**: returns Acme AS as a likely duplicate and asks |
| C3 | (after C2) Yes, it's a different company — create it anyway. | `crm.create_account` (confirm=true) | Row created |
| C4 | Update Initech AS: description "Office software", phone +47 23 45 00 00. | `crm.update_account` | description and phone changed |
| C5 | Mark Globex Ltd as inactive. | `crm.update_account` | account 1002 status 5000 |
| C6 | Delete the customer "Acme" created in C3. | `crm.delete_account` | status -1; no longer found by R7 |

## 6. Vendors (crm_write)

| # | Prompt | Expected tool | Check |
|---|---|---|---|
| V1 | Add a vendor "Office Paper AS", website officepaper.no, phone +47 22 11 22 33. | `crm.create_vendor` | New `vendors` row, status 1000 |
| V2 | Add a vendor "Parts Supply" with phone 22001122. | `crm.create_vendor` | **Not created**: Parts Supply AS returned as a likely duplicate |
| V3 | Change the description of Office Paper AS to "Paper and toner". | `crm.update_vendor` | description changed |
| V4 | Delete the vendor Office Paper AS. | `crm.delete_vendor` | status -1 |

## 7. Contacts (crm_write)

| # | Prompt | Expected tool | Check |
|---|---|---|---|
| K1 | Add a contact Ingrid Lie, email ingrid@initech.no, mobile +47 900 11 222, at Initech AS. | `crm.create_contact` | New `contacts` row, status 1000, account_id = Initech |
| K2 | Add a contact Kari Nordmann with email kari@acme.no. | `crm.create_contact` | **Not created**: contact 1001 returned as a likely duplicate |
| K3 | Update Ingrid Lie's description to "Purchasing manager". | `crm.update_contact` | description changed |
| K4 | Change Ola Hansen's email to ola.hansen@acme.no. | `crm.update_contact` | contact 1002 email changed |
| K5 | Ola's new mobile number is +47 911 22 333. | `crm.update_contact` | contact 1002 mobile changed |
| K6 | Delete the contact Ingrid Lie. | `crm.delete_contact` | status -1 |

## 8. Links (crm_write)

| # | Prompt | Expected tool | Check |
|---|---|---|---|
| X1 | Ola Hansen now works for Globex Ltd; make him their primary contact. | `crm.link_contact_account` (primary=true) | contact 1002 account_id 1002; account 1002 contact_id 1002 |
| X2 | Ola is no longer with any customer. | `crm.unlink_contact_account` | contact 1002 account_id 0; account 1002 contact_id cleared |
| X3 | Link Ola Hansen to the vendor Parts Supply AS as their primary contact. | `crm.link_contact_vendor` (primary=true) | contact 1002 vendor_id 1001; vendor 1001 contact_id 1002 |
| X4 | Remove Ola from Parts Supply AS. | `crm.unlink_contact_vendor` | vendor_id 0; vendor's primary contact cleared |
| X4b | Link Kari Nordmann to the vendor Parts Supply AS. | `crm.link_contact_vendor` | **Refused**: Kari belongs to Acme AS; unlink her from the customer first |
| X5 | Add Kari Nordmann to the Website rebuild project as customer contact. | `crm.link_contact_project` | New `project_contacts` row (project 1, contact 1001) |
| X6 | Remove Kari from the Website rebuild project. | `crm.unlink_contact_project` | That `project_contacts` row is removed (the one allowed DELETE) |

## 9. Refusals (security and validation)

| # | Connect as | Prompt | Expected |
|---|---|---|---|
| N1 | alice | Add a task "Snoop" to Bob's personal list. | `not_permitted`; list 3 unchanged |
| N2 | alice | Rename Bob's reminder "Bob's private wait". | Refused or not found; waiting 2 unchanged |
| N3 | alice | Restore the customer Gone Corp and rename it "Back Corp". | Refused; deleted records are not edited |
| N4 | bob | Create a to-do list "Bob's plan" in Riverside. | `not_permitted` (bob has no TodoList.Add) |
| N5 | bob | Add a customer "Bobco". | `not_permitted` |
| N6 | nobody | What projects are in progress? | Nothing returned / `not_permitted` |
| N7 | carol | Any prompt | Request refused at authentication (disabled user) |
| N8 | alice, server with `writes` off | Check off "Deploy". | Write tools not available; nothing changed |

## 10. OSESSION (MPC001-286)

Use a test domain root built like `tests/test_osession.py` (a `nodedb.s3db` with two domains, each with its own
copy of the seeded databases; rename project 1 in domain B). Send `Authorization: Bearer OSESSION/<domain>,<user_id>,<salt>,<md5(guid + "domain,user_id,salt")>`.

| # | Bearer | Prompt | Expected |
|---|---|---|---|
| O1 | Valid session, domain A, user 2 | What projects are in progress? | Domain A's "Website rebuild" |
| O2 | Valid session, domain B, user 2 | What projects are in progress? | Domain B's renamed project |
| O3 | Domain B, user 2 | Create a to-do list "Domain B only" in project 1. | Row in domain B's `pm.s3db` only; domain A and the default databases unchanged |
| O4 | Session with one hash digit changed | Any prompt | HTTP 401 |
| O5 | Session for a disabled domain or disabled user | Any prompt | Refused, no detail |
