# MCP SDK coverage map (MPC001-161)

**SDK:** `mcp` 2.3.0 (pinned in `uv.lock`), protocol revisions it supports: 2024-11-05, 2025-03-26,
2025-06-18, 2025-11-25 (initialize handshake) and 2026-07-28 (stateless per-request envelope).
**cerp enables by default:** 2025-06-18, 2025-11-25, 2026-07-28 (`server.protocol_versions`, MPC001-013).
**Last checked:** 2026-10-22, cerp 0.1.0.dev0.

Every protocol (PRO) and transport (TRN) requirement in MPC001 has one row. **Who** is one of:

- **SDK**: the pinned SDK does it; cerp configures it and has a test that proves it.
- **cerp**: cerp adds it outside the SDK, in the module named (ASGI middleware, SDK middleware or handler code).
- **Gap**: not met yet. The reason and the plan are in the row.

cerp never patches or monkey-patches SDK internals. An SDK upgrade must re-run the conformance harness
(MPC001-151, not built yet) and update this table in the same change.

| Req | Title | Who | Where / notes | Test |
|---|---|---|---|---|
| MPC001-010 | JSON input limits and strictness | SDK (partly) | Body size limit: `http.max_request_body_bytes` passed to `streamable_http_app`. Depth and string-length limits: gap. | — |
| MPC001-012 | Error code mapping | cerp | `cerp.protocol.errors` (table), `cerp.protocol.boundary` (adds `correlation_id` to every JSON-RPC error raised after dispatch and to tool errors the SDK makes itself, e.g. unknown tool); `cerp.app.errorbody.CorrelateErrors` adds one to errors the transport returns before dispatch (e.g. routing-header mismatch, -32020) and logs it. | `tests/test_errors.py`, `tests/test_limits.py` |
| MPC001-013 | Supported protocol revisions | SDK + cerp | SDK negotiates; `RequestMiddleware` refuses revisions not in configuration with `UNSUPPORTED_PROTOCOL_VERSION` and the supported list; startup refuses revisions the SDK does not know. | `tests/test_protocol.py` |
| MPC001-014 | Stateless request handling | SDK | `stateless_http=True` (`http.stateless`). No cerp state is keyed by connection. | `test_restart_between_calls_does_not_change_outcome` |
| MPC001-015 | Server discovery and instructions | SDK + cerp | SDK serves `initialize` and `server/discover`; instructions and version come from configuration and package metadata. **Gap:** unauthenticated discovery while auth is on is not possible without splitting the endpoint; startup refuses `discovery_requires_auth: false` with auth enabled. | `test_discovery_*` |
| MPC001-016 | Legacy session clients | SDK | Handshake revisions are served by the same endpoint; stateful sessions are not enabled. Not yet tested against a legacy client. | — |
| MPC001-017 | Capability declaration | **Gap** | `MCPServer` registers resources and prompts handlers, so both are declared even though cerp has none; there is no public API to remove them. Startup refuses enabling `features.resources`/`prompts`. Plan: raise upstream, or move to the low-level `Server`. | `test_unimplemented_capabilities_not_declared` (xfail, strict) |
| MPC001-018 | Per-principal tool listing | Gap | Needs principal mapping (MPC001-168) and authorization (MPC001-061). | — |
| MPC001-019 | Tool call validation | SDK | Arguments are validated against the tool's pydantic model before the handler runs. | via `tests/test_errors.py` |
| MPC001-020 | JSON Schema validation | cerp | `cerp.protocol.schema.BoundedValidator`: Draft 2020-12, formats, no remote `$ref`, `regex` with timeout, 50 ms budget. Used by generic tools when they land. | `tests/test_schema.py` |
| MPC001-021 | Resources | Gap | R1. | — |
| MPC001-022 | Prompts | Gap | R1. | — |
| MPC001-023 | Pagination cursors | SDK | List cursors are handled by the SDK; cerp's tool list is small. Tool-level paging comes with query tools. | — |
| MPC001-024 | Cancellation and progress | SDK | Not yet exercised by any cerp tool. | — |
| MPC001-025 | Confirmation round trip | Gap | R1 (elicitation / `InputRequiredResult`). | — |
| MPC001-026 | Long-running tasks | Gap | R1. SDK 2.3.0 ships the task types (`mcp_types`, 2025-11-25 `tasks` capabilities) and a server extension hook (`mcp.server.extension`) but no task store or `tasks/*` handlers. cerp will serve `tasks/get`, `tasks/list` and `tasks/cancel` as an extension over the server-owned store (MPC001-166, MPC002-026), scoped to the creating principal. Until then `features.tasks: true` fails startup. | `tests/test_protocol.py` |
| MPC001-030 | MCP endpoint and ASGI app | SDK + cerp | `cerp.app.asgi.build_app`: SDK app at `http.path`, `/healthz`, OAuth metadata when auth is on; `AllowOn405` adds the `Allow` header the SDK omits on some 405s; route list logged at startup. | `test_health_route`, `test_unhandled_methods_get_405_with_allow` |
| MPC001-032 | Routing header check | SDK | The SDK rejects a missing or mismatched `Mcp-Method`/`Mcp-Name` with HTTP 400 before dispatch (2026-07-28). | `test_routing_header_*`, `test_missing_mcp_name_*` |
| MPC001-033 | Origin and Host validation | SDK | `TransportSecuritySettings` (DNS-rebinding protection) is available; cerp passes the bind host. Allow-lists from configuration: gap. | — |
| MPC001-034 | TLS | Gap | R1. `cerp serve` refuses non-loopback binds until then. | `tests/test_cli.py` |
| MPC001-035 | Request limits and rate limiting | cerp | `cerp.app.limits.RequestLimits`: headers 16 KB → 431, token bucket per principal (10/s, burst 20) and 5 in flight → 429 + `Retry-After`, 30 s → 504; stricter shared bucket per IP for unauthenticated calls; body size in `cerp.app.jsonlimits` (413). | `tests/test_limits.py` |
| MPC001-036 | OAuth protected-resource metadata | SDK | Served when `auth` is configured; only static development tokens exist today (MPC001-059). | — |
| MPC001-037 | Health endpoints | cerp (partly) | `/healthz` liveness only; readiness checks are R1. | `test_health_route` |
| MPC001-168 | Local stdio mode | SDK | `cerp stdio`; OS-user principal mapping is a gap. | — |
