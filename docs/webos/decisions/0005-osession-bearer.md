# 0005 — webos sessions (OSESSION) as bearer tokens, per-domain databases

| | |
|---|---|
| **Status** | Accepted (owner, 2026-11-09) |
| **Date** | 2026-11-09 |
| **Requirements** | MPC001-286 (new); touches MPC001-060, -061, -057, -059 |

## Context

The web server calls cerp through the Claude API's MCP connector on behalf of a signed-in webos user. The connector
can send only `authorization_token`, as `Authorization: Bearer <token>`: no cookies or other headers. The user's
identity is the webos `OSESSION` cookie. Each webos domain (tenant) has its own databases.

## Decision

**Bearer format.** `Authorization: Bearer OSESSION/<OSESSION cookie value>`, URL-encoded or not. Any other bearer
goes to the configured static-token or OAuth verifier as before (`DispatchingVerifier`); both kinds work on one
server. Configuration: `auth.osession` (`enabled`, `domain_root`, `cache_seconds`).

**Verification** ports `Session::FromString` (Cortex `code/webos/src/odesk/portable/Session.cpp`):
- the session is `domain,user_id,salt,hash`;
- the domain's GUID comes from `<domain_root>/nodedb.s3db`, table `domains` (`CDeployment` / `CDomain::Load`), and
  the domain must be enabled. The whole table is held in memory as one name -> GUID map, reloaded every
  `cache_seconds`, or early on a miss if `nodedb.s3db` has changed on disk;
- `hash` must equal MD5 hex of `guid + "domain,user_id,salt"`, compared in constant time, ignoring hex case.

**Identity.** The user is read **by id from the domain's own `security.s3db`** and must exist and be enabled; rights
and administrator membership come from there (MPC001-060/-061 unchanged otherwise).

**Databases.** For an OSESSION caller, every read and write of the request uses
`<domain_root>/<G[0]>/<G[1]>/<GUID upper-case>/db/<datasource>.s3db` (`CDeployment::ResolveDomainDirectory`),
overriding the configured `data` paths. Each domain's set is checked once against the tool packs' tables and
columns, then cached; a domain with missing or mismatched databases is refused (fail closed). Other callers use the
configured default databases.

## Known weaknesses (inherited from webos)

- A session has **no expiry** and **no revocation**: it stays valid until the domain GUID changes. Anyone who
  learns one session value can use it indefinitely.
- The seal is **MD5** over a GUID held in `nodedb.s3db` on the web server, not a secret key.
- The session value passes through Anthropic on every Claude API request (decision context above).

cerp accepts no session webos would refuse and is stricter in two ways (enabled domain, enabled user). Removing the
weaknesses needs a change in Cortex (expiry, a server-side session table or an HMAC key); recorded in MPC001-286.

## Not covered

- The generic exposure tools (describe) still read the default databases; only the curated tool packs are
  domain-aware.
- Hex case of the webos digest is not confirmed from the `CMD5` source; the comparison accepts either.
