<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Small-Business ERP MCP Platform — Table of Contents

*Every document in `specs/`, in suggested reading order: what the platform is, what the
platform tier provides, whether it suits a small business, then the per-role skill
specifications and the three packaged skills built from them.*

---

## 1. Overview

| Document | What it covers |
|---|---|
| [README](README.md) | What the platform is, what you use it for, the three integration paths (Claude Skill, direct MCP client, queue subscriber), the architecture in one paragraph, quick start and repository layout. |
| [Platform-Tier MCP Capabilities](PLATFORM.md) | The five platform databases and services, the generic MCP tools they expose, the two foundational patterns, the permission model, and what the platform tier deliberately does not do. |
| [Suitability for a 1–10 Person Business](SUITABILITY.md) | Why the platform fits a small business, where it does not, what you trade off, a realistic deployment, and the verdict. |

### Platform-Tier MCP Capabilities

1. [The five services](PLATFORM.md#the-five-services)
2. [The MCP tools the platform tier exposes](PLATFORM.md#the-mcp-tools-the-platform-tier-exposes)
3. [Two foundational patterns the platform makes possible](PLATFORM.md#two-foundational-patterns-the-platform-makes-possible)
4. [Permission model](PLATFORM.md#permission-model)
5. [What the platform tier does not do](PLATFORM.md#what-the-platform-tier-does-not-do)

### Suitability for a 1–10 Person Business

1. [Why it fits](SUITABILITY.md#why-it-fits)
2. [Where it does not fit](SUITABILITY.md#where-it-does-not-fit)
3. [What you trade off](SUITABILITY.md#what-you-trade-off)
4. [Realistic deployment for a 1–10 person business](SUITABILITY.md#realistic-deployment-for-a-110-person-business)
5. [Verdict](SUITABILITY.md#verdict)

---

## 2. Skill Specifications

One specification per back-office role. Each follows the same outline: role this replaces ·
what the skill does · user account and group · business MCP tools · queues published and
subscribed · scheduled tasks · audit categories · example interactions · limits and human
handoff · setup and data prerequisites · risks and mitigations.

| Skill | Role it stands in for |
|---|---|
| [Notifications & Triage](skills/notifications-triage.md) | No single role — the connective tissue that prioritises, deduplicates and batches everything other skills want a human to see. Read this one first. |
| [Bookkeeper](skills/bookkeeper.md) | Junior bookkeeper or accounting clerk — transactions, invoices and bills, payments, reconciliation, month-end summaries. |
| [Sales Assistant](skills/sales-assistant.md) | Sales coordinator or inside-sales junior — leads, qualification, pipeline, quotes, follow-ups. |
| [Stock Clerk](skills/stock-clerk.md) | Warehouse stock clerk — inventory levels, reorder points, goods in and out, stock-take variances. |
| [Procurement Officer](skills/procurement-officer.md) | Junior purchasing assistant — draft purchase orders from demand signals, delivery tracking, receipt reconciliation. |
| [Customer Support Rep](skills/customer-support.md) | First-line support agent — tickets across voice, chat, WhatsApp and email; answers, escalation, customer updates. |
| [Project Coordinator](skills/project-coordinator.md) | Project administrator — schedules, todo completion, milestones, meeting outcomes, early risk flags. |
| [HR Assistant](skills/hr-assistant.md) | Junior HR assistant — employee records, payroll inputs, time off, skills matrix, reminders. |
| [Asset & Facilities Coordinator](skills/asset-facilities.md) | Facilities coordinator — asset register, preventive maintenance, reservations, repair work orders. |
| [Office Admin](skills/office-admin.md) | Office administrator — email triage, filing, meeting scheduling and minutes, correspondence drafts, knowledge base. |

---

## 3. Packaged Skills

Installable skill folders built from the specifications above — all ten roles are packaged. Each contains a `README.md`
(installation, data prerequisites, operating notes, risks), a `SKILL.md` (the instructions
the LLM follows) and a `manifest.json` (service account, groups and rights).

| Skill | README | SKILL | Manifest |
|---|---|---|---|
| Notifications & Triage | [README](skill/notifications-triage/README.md) | [SKILL](skill/notifications-triage/SKILL.md) | [manifest.json](skill/notifications-triage/manifest.json) |
| Bookkeeper | [README](skill/bookkeeper/README.md) | [SKILL](skill/bookkeeper/SKILL.md) | [manifest.json](skill/bookkeeper/manifest.json) |
| Sales Assistant | [README](skill/sales-assistant/README.md) | [SKILL](skill/sales-assistant/SKILL.md) | [manifest.json](skill/sales-assistant/manifest.json) |
| Stock Clerk | [README](skill/stock-clerk/README.md) | [SKILL](skill/stock-clerk/SKILL.md) | [manifest.json](skill/stock-clerk/manifest.json) |
| Procurement Officer | [README](skill/procurement-officer/README.md) | [SKILL](skill/procurement-officer/SKILL.md) | [manifest.json](skill/procurement-officer/manifest.json) |
| Customer Support Rep | [README](skill/customer-support/README.md) | [SKILL](skill/customer-support/SKILL.md) | [manifest.json](skill/customer-support/manifest.json) |
| Project Coordinator | [README](skill/project-coordinator/README.md) | [SKILL](skill/project-coordinator/SKILL.md) | [manifest.json](skill/project-coordinator/manifest.json) |
| HR Assistant | [README](skill/hr-assistant/README.md) | [SKILL](skill/hr-assistant/SKILL.md) | [manifest.json](skill/hr-assistant/manifest.json) |
| Asset & Facilities Coordinator | [README](skill/asset-facilities/README.md) | [SKILL](skill/asset-facilities/SKILL.md) | [manifest.json](skill/asset-facilities/manifest.json) |
| Office Admin | [README](skill/office-admin/README.md) | [SKILL](skill/office-admin/SKILL.md) | [manifest.json](skill/office-admin/manifest.json) |

---

## 4. Maintenance Scripts

| Script | Purpose |
|---|---|
| [vacuum_all.py](vacuum_all.py) | Runs `VACUUM` on every `.s3db` file in `root/db`, skipping locked files and reporting before/after sizes. Standard library only. |
<footer class="copyright" />
