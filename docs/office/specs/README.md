<head><link rel="stylesheet" href="https://www.nyun.ca/public/docs/style.css" type="text/css"></head>

# Small-Business ERP MCP Platform

An open-source MCP (Model Context Protocol) server that turns a complete small-business ERP into a programmable platform for AI agents. Voice agents, chat agents, WhatsApp bots, and any LLM that speaks MCP — Claude, ChatGPT, Gemini — can read from and act on the same set of business databases (CRM, accounting, inventory, projects, HR, assets, support, documents) through a single, consistent interface.

## What it is

A thin server that sits on top of an existing ERP made of SQLite databases and exposes its capabilities as MCP tools. Each business module — sales, accounting, inventory, projects, support, assets, HR, documents — is wrapped in a small set of curated tools designed for LLMs to use safely. Underneath, a platform layer handles authentication (against the ERP's own user and rights tables), audit logging, asynchronous work via a built-in message queue, long-running tasks, and per-user inboxes for human handoff.

The platform is not a chatbot, not a UI, and not an LLM. It is the connective tissue between an LLM and a business's records and processes.

## What you use it for

The platform is designed so that an AI **skill** can stand in for a missing back-office role. If your business has no stock clerk, you activate the Stock Clerk skill — it logs in as a service-account user, watches inventory levels, drafts purchase orders, and asks the owner for approval when needed. The same applies to bookkeeping, sales follow-up, customer support triage, project coordination, procurement, HR onboarding, asset scheduling, and routine office admin.

Concrete uses:

- A 1–10 person business runs the platform locally and activates the skills that match its gaps.
- An external voice or WhatsApp agent talks to customers and records the conversation as a CRM activity, ticket, or order through MCP.
- A nightly job summarizes the day's activity and drops the digest into each user's homepage inbox.
- Other developers build derivative MCP services (a tax-filing skill, a regional shipping connector, a payroll integration) on top of the same platform.

## How you interface with it

Three integration paths, all using the same MCP server.

**As a Claude Skill.** Each back-office role ships as a Claude Skill — a markdown definition plus optional scripts — that calls the MCP server's tools. Drop the skill folder into a Claude client and the skill is available.

**As a direct MCP client.** Any client that speaks MCP can connect to the server and call its tools. ChatGPT (via custom GPTs or Apps), Gemini (via Function Calling), and arbitrary code agents all work without modification. Voice agents (e.g., LiveKit, Vapi, Twilio + an LLM) and WhatsApp bots use the same MCP endpoint.

**As a queue subscriber.** For event-driven work, clients can subscribe to message queues exposed via the platform's `mq.*` tools. A skill or external service registers its interest in a queue (e.g., `invoices.received`) and is woken up when a relevant message arrives, performs its work, and replies on the response queue.

## Architecture in one paragraph

A single Python or Node process exposes an MCP server. It owns connection pools to roughly thirty SQLite files in a fixed directory, plus a message broker built on the `mq.s3db` schema. Tier-1 platform tools (auth, queue, schedule, personal inbox, audit, preferences) wrap five platform databases; tier-2 business tools wrap the eight business modules in v1. Every business tool call passes through the platform tier for permission checks and audit logging. Long-running work goes onto the task queue and replies asynchronously. Human handoff is a single mechanism: the skill writes an entry to the right user's `personal_waitings` list.

## Quick start

```
git clone https://github.com/<org>/erp-mcp-platform
cd erp-mcp-platform
./install.sh                        # installs runtime, copies example DBs
./bin/erp-mcp serve --port 7411     # starts the MCP server
./bin/erp-mcp skill install bookkeeper sales-assistant stock-clerk
```

Then point any MCP-capable client at `http://localhost:7411/mcp`. Default credentials and the auth token live in the generated `.env` file.

## Repository layout

```
/server          # MCP server implementation
/skills          # Claude Skills, one folder per role
/specs           # This documentation
  /skills/*.md   # Per-skill specifications
  PLATFORM.md    # Platform-tier MCP capabilities
  SUITABILITY.md # Small-business suitability assessment
/db              # Example SQLite databases (seeded)
/scripts         # Maintenance, backup, migration tools
/examples        # Reference clients (voice, WhatsApp, code agent)
```

## Status

Research preview. APIs may change. The 8 business modules and 10 skills shipped in v1 are stable enough for evaluation; broader coverage of the remaining ERP modules is planned for v2.

## License

Apache 2.0. See `LICENSE`.

## Contributing

Issues, pull requests, and skill submissions welcome. See `CONTRIBUTING.md` for the skill template and the rules for write-tool review. New skills must follow the spec template in `specs/skills/_template.md`.
<footer class="copyright" />
