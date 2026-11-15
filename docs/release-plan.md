# Release plan for the Python implementation (draft)

**Requirement:** MPC001-167 · **Status:** draft, 2026-10-22 · **Owner:** to be assigned

This replaces the archived C++ plan. It is generated from the requirement set: the MVP is every requirement whose Release is MVP, and the waves are the dependency levels inside that set (a requirement can start when everything it depends on in an earlier wave is done). Effort estimates are left for the team.

## MVP scope (104 requirements)

The MVP is a working MCP server that Claude can use against a copy of a business's webos databases: configuration, logging, the error model, Streamable HTTP and stdio, development authentication, the model registry, exposure, generic read/write tools with authorization, the incident (im) service, the project, document and personal services (pm, dms, personal), and the test harness.

**Left out of the MVP:** the option-A authorization server and external OAuth providers, TLS and non-loopback binds, resources, prompts, long-running tasks, rate limiting, metrics, and the whole persona layer (MPC002, R2).

## Waves

| Wave | Requirement | Title | Status | Effort |
|---|---|---|---|---|
| 0 | MPC001-023 | Pagination cursors | Draft | — |
| 0 | MPC001-150 | Seeded webos test tenant | Draft | — |
| 0 | MPC001-160 | Python implementation baseline | In progress | — |
| 0 | MPC001-163 | webos record conventions | In progress | — |
| 0 | MPC001-169 | Guardrails for the incident service | In progress | — |
| 0 | MPC001-170 | Decide the priority scale | In progress | — |
| 0 | MPC001-171 | Decide ticket types and state model | Draft | — |
| 0 | MPC001-180 | Reference data, code meanings and statistics | Draft | — |
| 0 | MPC001-202 | Decide where personal tasks live and personal status codes | Draft | — |
| 0 | MPC001-203 | Decide the meaning of private and of categories in dms | Draft | — |
| 0 | MPC001-204 | Decide the canonical project template store | Draft | — |
| 1 | MPC001-005 | Package layout and layering | Closed | — |
| 1 | MPC001-161 | MCP Python SDK baseline and coverage map | In progress | — |
| 1 | MPC001-164 | Script-model side effects | In progress | — |
| 1 | MPC001-172 | Schema extensions for the incident service | Draft | — |
| 1 | MPC001-174 | Get, search and find similar tickets | Draft | — |
| 1 | MPC001-201 | Decide pm statuses, project stages and types | Draft | — |
| 1 | MPC001-207 | Guardrails for the pm, dms and personal services | In progress | — |
| 1 | MPC001-250 | Guardrails for the crm service | Draft | — |
| 2 | MPC001-006 | Exception boundary and error model | Closed | — |
| 2 | MPC001-013 | Supported protocol revisions | In progress | — |
| 2 | MPC001-017 | Capability declaration | In progress | — |
| 2 | MPC001-020 | JSON Schema validation | Closed | — |
| 2 | MPC001-111 | Structured logging | Closed | — |
| 2 | MPC001-115 | Configuration | In progress | — |
| 2 | MPC001-118 | Build, toolchain and CI | In progress | — |
| 2 | MPC001-119 | Versioning | Closed | — |
| 2 | MPC001-167 | Release plan for the Python implementation | In progress | — |
| 2 | MPC001-173 | Create a ticket | Draft | — |
| 2 | MPC001-175 | Workflow transitions | Draft | — |
| 2 | MPC001-176 | Priority from impact and urgency | Draft | — |
| 2 | MPC001-177 | Assignment groups and queues | Draft | — |
| 2 | MPC001-178 | Comments, visibility and watchers | Draft | — |
| 2 | MPC001-179 | Ticket history | Draft | — |
| 2 | MPC001-208 | Search projects and project overview | Draft | — |
| 2 | MPC001-209 | Create, update and close projects | Draft | — |
| 2 | MPC001-225 | Comments on any record and threaded replies | Draft | — |
| 2 | MPC001-227 | Meetings and minutes | Draft | — |
| 2 | MPC001-230 | Search project discussion and documents | Draft | — |
| 2 | MPC001-252 | Search accounts (C1) | Draft | — |
| 2 | MPC001-256 | Duplicate detection for contacts and accounts (C6) | Draft | — |
| 2 | MPC001-268 | Pipeline view (C18) | Draft | — |
| 3 | MPC001-012 | Error code mapping | Closed | — |
| 3 | MPC001-014 | Stateless request handling | Closed | — |
| 3 | MPC001-015 | Server discovery and instructions | In progress | — |
| 3 | MPC001-016 | Legacy session clients | Draft | — |
| 3 | MPC001-030 | MCP endpoint and ASGI app | Closed | — |
| 3 | MPC001-080 | Model exposure from the registry | In progress | — |
| 3 | MPC001-200 | Datasource locator and template bootstrap | Implemented | — |
| 3 | MPC001-210 | Create a project from a template | Draft | — |
| 3 | MPC001-211 | Phases and milestones | Draft | — |
| 3 | MPC001-226 | Project message board | Draft | — |
| 3 | MPC001-253 | Customer 360 (C2) | Draft | — |
| 3 | MPC001-254 | Create and update accounts (C3) | Draft | — |
| 4 | MPC001-018 | Per-principal tool listing | Draft | — |
| 4 | MPC001-032 | Routing header check | Closed | — |
| 4 | MPC001-059 | Development static token | Closed | — |
| 4 | MPC001-082 | Tool naming | Closed | — |
| 4 | MPC001-086 | Business error mapping | In progress | — |
| 4 | MPC001-087 | Record handles | In progress | — |
| 4 | MPC001-162 | SQLite access and coexistence with webos | In progress | — |
| 4 | MPC001-205 | Decide the document file store rules | Draft | — |
| 4 | MPC001-212 | Task lists and tasks | Draft | — |
| 4 | MPC001-276 | Account and contact timeline (C26) | Draft | — |
| 5 | MPC001-019 | Tool call validation | Draft | — |
| 5 | MPC001-060 | Principal to webos user mapping | Draft | — |
| 5 | MPC001-142 | Claude connection guide | Implemented | — |
| 5 | MPC001-213 | My work across projects | Draft | — |
| 5 | MPC001-214 | Log time and track budget against actuals | Draft | — |
| 5 | MPC001-228 | Turn meeting action items into tasks | Draft | — |
| 5 | MPC001-229 | Browse and read project files | Draft | — |
| 5 | MPC001-248 | Resolve live data that conflicts with the lang.en.s3db enumerations | Draft | — |
| 5 | MPC001-277 | Meeting prep brief (C27) | Draft | — |
| 6 | MPC001-061 | Authorization through the registry-driven port | Draft | — |
| 6 | MPC001-151 | Protocol conformance harness | Draft | — |
| 6 | MPC001-168 | Local stdio mode | Draft | — |
| 6 | MPC001-249 | Decide the remaining crm codes and policies | Draft | — |
| 7 | MPC001-083 | Generic query tool | Draft | — |
| 7 | MPC001-084 | Generic get and describe tools | Draft | — |
| 7 | MPC001-085 | Create, update and transition with concurrency control | Draft | — |
| 7 | MPC001-243 | Personal data stays with its owner | Draft | — |
| 7 | MPC001-255 | Contacts and personal fields (C4, C5) | Draft | — |
| 7 | MPC001-264 | Leads: capture, search, assign, qualify (C14) | Draft | — |
| 7 | MPC001-266 | Create and update opportunities (C16) | Draft | — |
| 7 | MPC001-269 | Forecast (C19) | Draft | — |
| 7 | MPC001-274 | Log an activity (C24) | Draft | — |
| 8 | MPC001-088 | Curated tools in Python | Draft | — |
| 8 | MPC001-089 | Atomic multi-record writes | Draft | — |
| 8 | MPC001-241 | Personal tasks and quick capture | Draft | — |
| 8 | MPC001-242 | Waiting-for list | Draft | — |
| 8 | MPC001-265 | Convert a lead (C15) | Draft | — |
| 8 | MPC001-267 | Move opportunities through stages (C17) | Draft | — |
| 8 | MPC001-270 | Opportunity follow-up tasks (C20) | Draft | — |
| 8 | MPC001-275 | Follow-ups and my activities (C25) | Draft | — |
| 8 | MPC001-279 | Draft a quote from an opportunity (C29) | Draft | — |
| 9 | MPC001-063 | Truthful tool annotations | Draft | — |
| 9 | MPC001-240 | My day | Draft | — |
| 10 | MPC001-095 | CRM pack for direct use | Draft | — |
| 10 | MPC001-096 | Service pack for direct use | Draft | — |
| 10 | MPC001-097 | Project pack for direct use | Draft | — |
| 10 | MPC001-098 | Inventory pack for direct use | Draft | — |
| 11 | MPC001-099 | Cross-domain links | Draft | — |
| 11 | MPC001-100 | Model-facing descriptions and tool budget | Draft | — |
| 12 | MPC001-152 | Claude scenario harness | Draft | — |

## Blocked roots

These have no unfinished dependencies but cannot start until something outside the code is settled:

| Requirement | Blocked by |
|---|---|
| MPC001-248 Resolve live data that conflicts with the lang.en.s3db enumerations | owner decision: map, add or leave each live-data enumeration conflict (C1–C8) |
| MPC001-171 Decide ticket types and state model | owner decision: ticket types and states beyond the five codes in im.md |
| MPC001-150 Seeded webos test tenant | templates missing from data/template (security, log, mail, ...) for the tenant seed script |
| MPC001-060 Principal to webos user mapping | no security.s3db template to build principal mapping and authorization against |
| MPC001-152 Claude scenario harness | needs an Anthropic API key in CI for the model-in-the-loop evaluation |
| MPC001-201 Decide pm statuses, project stages and types | owner decision: pm status ladder, project stage labels, types |
| MPC001-202 Decide where personal tasks live and personal status codes | owner decision: where personal tasks live; personal status codes |
| MPC001-203 Decide the meaning of private and of categories in dms | owner decision: meaning of `private` and the category mechanism in dms |
| MPC001-204 Decide the canonical project template store | owner decision: canonical project template table and format |
| MPC001-205 Decide the document file store rules | owner decision: file storage root, allowed types and sizes, write permission |

## Release fields to fix

These MVP requirements depend on requirements scheduled later. Either the dependency moves into the MVP or the dependent moves out:

| MVP requirement | Depends on | Its release |
|---|---|---|
| MPC001-016 Legacy session clients | MPC001-050 Authentication choke point | R1 |
| MPC001-023 Pagination cursors | MPC001-056 Key and secret management | R1 |
| MPC001-061 Authorization through the registry-driven port | MPC002-006 webos model registry generator | R2 |
| MPC001-080 Model exposure from the registry | MPC002-006 webos model registry generator | R2 |
| MPC001-163 webos record conventions | MPC002-006 webos model registry generator | R2 |
| MPC001-164 Script-model side effects | MPC002-006 webos model registry generator | R2 |
| MPC001-172 Schema extensions for the incident service | MPC001-166 Server-owned stores and schema migrations | R1 |

Recommendation: move MPC002-006 (the registry generator, already implemented) into the MVP.

## SDK gaps that affect releases

From `docs/coverage-map.md`:

- MPC001-017: the SDK declares resources and prompts capabilities that cerp does not implement. Does not block the MVP for Claude clients, which ignore empty lists; fix before R1.
- MPC001-015: discovery cannot be unauthenticated while auth is on. Not needed for the MVP.
- MPC001-012: transport-level errors carry no correlation id. Acceptable for the MVP; fix in R1 with the conformance harness.

## Critical path

MPC001-160 → 005 → 115 → 030 → 059 → 060 → 061 → 083/084/085 → 088/089 → 063 → 095..098 (domain packs) → 099/100 → 152 (Claude scenario harness). The longest chain runs through authorization (060/061), which is blocked by the missing security template; resolving that is the first priority.
