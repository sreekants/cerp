# cerp operator and integration guide (MPC001-141)

This guide takes you from a fresh machine to a running cerp that Claude can use against a copy of a
business's webos databases. Each section links to the requirement that defines the behaviour.

## 1. Install

Requirements: Python 3.13 or later and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/sreekants/cerp && cd cerp
uv sync --locked            # exact, hash-pinned dependencies (MPC001-070)
uv run cerp --version
```

To run as a service (systemd or a Windows service under a low-privilege account) see
[service.md](service.md) (MPC001-120).

## 2. Configure

Start from `config/cerp.example.yaml`; every key is listed in [config-reference.md](config-reference.md).

```bash
cp config/cerp.example.yaml config/cerp.local.yaml
uv run cerp config check --config config/cerp.local.yaml   # lists every error, exits 2 on any (MPC001-115)
```

Secrets never go in the file: the file names environment variables that hold them (static tokens,
introspection credentials; MPC001-056). Any key can be overridden with `CERP__SECTION__KEY`.

### Databases (MPC001-200)

`data.datasources_file` points at the webos `datasources.xml`. Its `<Environment>` defines `DBROOT` and
`TEMPLATE`; each `<DataSource>` gives a `DBQ=` path. At startup cerp resolves every path, and any database
that is missing is created from `$(TEMPLATE)` (logged as a WARNING line per file, then a summary). A
datasource with no file and no template is *unavailable*; startup fails only if an exposed model needs it.
Set `data.bootstrap_from_templates: false` in production so a missing database is an error. cerp never
writes to the template folder and refuses a datasource that points into it.

Point cerp at a **copy** of the business's databases for evaluation. With the web UI running against the
same files, keep them in WAL mode; cerp warns at startup if they are not (MPC001-162).

## 3. Generate the model registry (MPC002-006)

The registry tells cerp which webos models exist, their tables, columns and access rules. Regenerate it
whenever the webos portal's models change:

```bash
uv run cerp registry generate --portal <webos portal folder> \
    --datasources config/datasources.xml --dbroot data/template --out var/registry/webos.yaml
```

Set `registry.path` to the output file. Script models (JScript logic) are listed in
[../webos/script-models.md](../webos/script-models.md); they cannot be exposed until ported (MPC001-164).

## 4. Expose a model (MPC001-080)

Nothing is visible to Claude until it is listed in the exposure file (`exposure.path`):

```yaml
models:
  objects/support/ticket:
    verbs: [describe]
    fields: [id, short_name, status, severity, priority, owner, creation_time]
    sortable: [creation_time]
    description: A customer or internal support ticket.
```

Rules enforced at startup: the model and every field must exist in the registry and in the live table
(drift fails startup naming table and columns); fields that look like secrets (password, hash, token,
key, ...) are refused (MPC001-066). Save the file and the running server picks it up (MPC001-115).

Codes such as status and priority are labelled from `lang.en.s3db`, the authority for enumerations; see
[../webos/lang/lang.md](../webos/lang/lang.md).

## 5. Curated tools

Curated tools (`im.*`, `pm.*`, `dms.*`, `personal.*`) live in `src/cerp/tools/` and are registered with
`cerp.protocol.tooling.register_tool`, which adds the kill switch and the error boundary. Their guardrails
(no deletes, no SQL built from strings, no owner arguments) are checked by `tests/test_guardrails.py`
(MPC001-169, MPC001-207).

### Read-only decision-support packs

Three packs of read-only tools are switched on with `tools.packs`:

| Pack | Tools |
|---|---|
| `pm` | `pm.search_projects`, `pm.get_project`, `pm.my_tasks`, `pm.workload`, `pm.board`, `pm.timeline` |
| `crm` | `crm.search_accounts`, `crm.get_account`, `crm.find_contact`, `crm.find_account`, `crm.search_contacts`, `crm.search_vendors`, `crm.pipeline`, `crm.forecast`, `crm.list_sales_teams`, `crm.timeline` |
| `personal` | `personal.my_day`, `personal.weekly_review` |

They need the model registry and the webos `security.s3db` (datasource `security`); startup stops, listing
every problem, if a table or column they read is missing or a model they guard is not in the registry.
Every call is made as one webos user (MPC001-060): a static token's `user`, an OAuth principal mapped in
`auth.principals`, or, for `cerp stdio` only, `auth.local_user`. Access follows the user's webos rights
(MPC001-061): `<Model>.View`, `<Model>.AllowAll` or membership of Administrators (audited); `DenyAll`
wins; rights are matched exactly. Models without an `AccessPrivilege` require `<Model>.View`, which is
stricter than webos. Personal records are visible only to their owner (MPC001-243). Search results page
with signed cursors that expire after `tools.cursor_ttl_seconds` and do not survive a restart.

## 6. Authentication

| Mode | When | Configuration |
|---|---|---|
| None | local experiments on loopback | default |
| Static tokens | development on loopback only (MPC001-059) | `auth.static_tokens`; values in environment variables |
| OAuth resource server, external IdP (option B, MPC001-076) | production | `auth.oauth`: `issuer`, `audience`, `jwks_url` and/or `introspection` (MPC001-057) |
| Built-in authorization server (option A, MPC001-072) | not yet available | — |

With OAuth, cerp validates JWT access tokens against the issuer's JWKS (RS/PS/ES algorithms only, `aud`
must be this server's resource URI) or introspects opaque tokens, and publishes OAuth protected-resource
metadata so clients can discover the issuer.

### Key rotation

- **OAuth signing keys:** rotate at the issuer. cerp refreshes the JWKS when it sees an unknown `kid`
  (at most once a minute) and keeps the old keys if the issuer is unreachable. Keep the old key published
  until tokens signed with it have expired.
- **Static tokens:** set a new value in the environment variable and restart cerp.
- **Introspection credentials:** change the environment variables and restart.

## 7. Kill switches (MPC001-116)

```yaml
kill_switches:
  writes: true              # every tool that is not read-only
  "module:crm": true        # every crm.* tool
  "tool:im.create_ticket": true
```

Switched-off tools disappear from `tools/list` and calls return `isError` with code `disabled`. The
section is reloadable: save the file (or send SIGHUP) and it applies to the next request.

## 8. Limits (MPC001-035)

Per principal (bearer token): 10 requests/s with bursts of 20, 5 in flight, 30 s per request; headers up
to 16 KB; bodies up to 1 MB. Callers without a token share a stricter per-IP bucket. Refusals return 429
(with `Retry-After`), 431, 413 or 504 with a JSON-RPC error and a correlation id. All values are under
`limits` and reloadable.

## 9. Monitoring

- `GET /healthz` — the process is alive. `GET /readyz` — configuration, registry, every database an
  exposed model uses, and key material are ready; 503 otherwise, details only in the log (MPC001-037).
- Logs: one JSON object per line (`ts`, `level`, `component`, `correlation_id`, `trace_id`, `msg`) on
  stderr and `logging.file`; tokens are redacted (MPC001-111). A client's W3C `traceparent` is carried as
  `trace_id` (MPC001-112).
- Audit: one JSON line per `tools/call` in `logging.audit_file` — principal, client, tool, SHA-256 of the
  arguments, outcome, latency (MPC001-110). Argument values are never recorded.
- Memory: `scripts/soak.py` runs a soak and reports growth (MPC001-132).

## 10. Backups

cerp keeps no business data of its own; the webos databases are the system of record. Back them up as the
web UI deployment does, with SQLite's online backup (`sqlite3 im.s3db ".backup im.bak"`) or a file copy
while both cerp and the web UI are stopped. Also keep the configuration, exposure file, registry and audit
log. Consistent multi-database backups for personas are MPC002-103.

## 11. Troubleshooting

| Symptom | Look at |
|---|---|
| `cerp: ...` and exit status 2 at startup | the listed configuration, registry, exposure or datasource errors |
| `/readyz` returns 503 | the `not ready:` WARNING line in the log names the failing checks |
| A client gets an error | find its `correlation_id` in the log; every error carries one (MPC001-012) |
| 401 with OAuth | `token refused:` INFO lines give the reason (audience, issuer, expiry, algorithm, key) |
| 429 | the principal exceeded its rate or concurrency; `Retry-After` says when to retry |
| A tool is missing | the exposure file, kill switches, or a drift error in the log |
| `database ... is in delete journal mode` | switch the database to WAL while the web UI is stopped |
| A datasource is "unavailable" | it has no file and no template; add one or remove it from exposure |
