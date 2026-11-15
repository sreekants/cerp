<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Suitability for a 1–10 Person Business

This document assesses whether the platform is a good fit for a small business and where it falls short.

## Why it fits

**The data model already matches how a small business actually works.** The ERP has thirty-plus modules covering everything a small operation touches — customers, vendors, invoices, payments, inventory, purchase orders, projects, employees, assets, support tickets, meeting notes. Crucially, the schema was built for organizations with departments and roles already named — Sales Manager, Distribution Clerk, Finance Director — so when a skill stands in for a missing role, it slots into a structure the rest of the system understands. There is no need to invent a new permission model or shape a new database; the skill simply assumes an existing role.

**Small businesses fail at automation because they cannot afford specialists.** A one-bookkeeper company that loses its bookkeeper has no bookkeeping. A platform that lets the owner activate a Bookkeeper skill — one that can read invoices, post payments, reconcile bank transactions, and ask for approval before anything irreversible — restores a function that was otherwise stalled. The same applies to stock control, customer follow-up, support triage, and HR record-keeping. Each skill is the equivalent of hiring an assistant that knows the system, costs nothing per hour, and never quits.

**Local-first removes most of the install cost.** The entire ERP fits in a folder of SQLite files. The platform is a single binary that opens that folder and exposes MCP. There is no database server, no message broker to install, no Kubernetes, no cloud account. A laptop, a small server, or a Raspberry Pi is enough for a 1–10 person business. Backups are file copies. Multi-machine setups are possible but not required.

**The same platform serves voice, chat, WhatsApp, and code.** A one-person shop is unlikely to build a web UI before customers start calling. With this platform, a Twilio voice number, a WhatsApp Business number, and a chat box on the website can all be wired through the same MCP — answering "where is my order" the same way regardless of channel — long before an internal web app is built.

**The audit trail is built in.** Every tool call is permission-checked and logged. The owner can see exactly which records a skill touched, when, and on whose authority. This is essential for any business that wants to trust a skill with anything stronger than read-only access, and it is enabled by default rather than added later.

## Where it does not fit

**Businesses that need polished end-user UIs today.** This project is the platform; a human web interface is explicitly out of scope and will be built later. A business that wants its receptionist to click through a calendar UI tomorrow needs to wait, build that UI themselves, or use the platform purely behind chat/voice channels.

**Businesses regulated to use specific certified accounting or HR software.** The platform's bookkeeping, payroll, and HR records live in its own SQLite tables, not in QuickBooks or a country-certified payroll system. For businesses where a regulator mandates the upstream system, the platform can supplement (drafting, classifying, summarizing) but cannot be the system of record.

**Highly transactional businesses.** SQLite handles tens of thousands of records per table comfortably and several writers in parallel. A retail operation processing thousands of orders per minute will outgrow this and need PostgreSQL or similar. The schema would port, but v1 ships SQLite-only.

**Businesses without an identifiable back-office gap.** If every role is staffed and every employee is content, the value of skills is diminished. The platform still adds reporting and chat-based access, but the "skill replaces a missing role" framing — its strongest pitch — does not apply.

## What you trade off

The platform is open source and self-hosted, which means: no vendor will pick up the phone when something breaks; the owner is responsible for backups, updates, and disk space; and the LLM provider's API costs (Claude, ChatGPT, Gemini) are the operator's to manage. In return, business data never leaves the operator's machine except through tool calls the operator has permitted, the cost of running it is roughly the cost of LLM tokens, and every skill, schema, and tool can be audited and modified.

## Realistic deployment for a 1–10 person business

A laptop or small NUC running the platform inside the office, a daily backup to a USB drive or a cloud bucket, a Cloudflare Tunnel or Tailscale for remote access, and any one of Claude Desktop, ChatGPT Desktop, or a custom voice/WhatsApp gateway as the human-facing surface. Total moving parts: one machine, one folder of databases, one binary. Total monthly cost: power, plus LLM API tokens for the skills that are active. Total install effort: minutes, not days.

## Verdict

For a 1–10 person business that has at least one back-office role gap, owns its own data, and has someone willing to maintain the machine the platform runs on, this is a reasonable bet. For businesses that need a polished UI on day one, are bound to upstream systems by regulation, or expect retail-scale transaction volume, the platform either needs supplements or is the wrong choice.
<footer class="copyright" />
