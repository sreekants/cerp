# Connecting Claude to cerp (MPC001-142)

Start with cerp on your own machine and a static development token, check that Claude sees the tools,
then move to a public HTTPS endpoint with OAuth for the hosted Claude surfaces.

Smoke scenario for every surface: ask Claude *"Which cerp tools do you have? Describe the ticket model."*
It should list `im.describe_ticket` (or whatever you exposed) and call it.

## 0. Prepare cerp

```bash
export CERP_DEV_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
```

In `cerp.local.yaml`:

```yaml
auth:
  static_tokens:
    enabled: true
    tokens:
      - token_env: CERP_DEV_TOKEN
        user: admin
```

Run `uv run cerp serve --config config/cerp.local.yaml`. It listens on `http://127.0.0.1:7411/mcp`
(loopback only while static tokens are on). Check `curl http://127.0.0.1:7411/readyz`.

## 1. Claude Code (local, Streamable HTTP)

```bash
claude mcp add --transport http cerp http://127.0.0.1:7411/mcp \
  --header "Authorization: Bearer $CERP_DEV_TOKEN"
```

Add `--scope project` to share the entry through `.mcp.json` (do not commit the token; use an
environment variable in the file instead). Then run `claude` and try the smoke scenario; `/mcp` shows
the connection status.

Claude Code can also start cerp itself over stdio, with no network port:

```bash
claude mcp add --transport stdio cerp -- uv --directory /path/to/cerp run cerp stdio --config config/cerp.local.yaml
```

Reference: <https://code.claude.com/docs/en/mcp>

## 2. Claude Desktop (local, stdio)

Add cerp to Claude Desktop's MCP configuration file (`claude_desktop_config.json`, opened from the app's
developer settings):

```json
{
  "mcpServers": {
    "cerp": {
      "command": "uv",
      "args": ["--directory", "/path/to/cerp", "run", "cerp", "stdio", "--config", "config/cerp.local.yaml"]
    }
  }
}
```

Restart Claude Desktop and try the smoke scenario. Over stdio there is no token: the process runs as you.
To use the read-only `pm`, `crm` and `personal` tools over stdio, name the webos user they act as with
`auth.local_user` (it is refused for HTTP) and list the packs in `tools.packs`.

## 3. claude.ai or Claude Desktop custom connector (remote)

Custom connectors are reached from Anthropic's cloud, so cerp must be on a **public HTTPS** URL, and you
should use **OAuth**, not static tokens.

1. Put cerp behind HTTPS. For a trial, a tunnel (for example Cloudflare Tunnel or ngrok) in front of
   `127.0.0.1:7411` works. For production, use a reverse proxy with a real certificate (MPC001-034).
2. Configure OAuth (`auth.oauth`, see [integration-guide.md](integration-guide.md) §6) with `audience`
   set to the public URL, e.g. `https://cerp.example.com/mcp`. Turn static tokens off.
3. In Claude, add a custom connector with that URL. Claude discovers the issuer from cerp's OAuth
   protected-resource metadata and walks you through sign-in at your identity provider.
4. Try the smoke scenario.

## 4. Claude API (MCP connector)

The Messages API can call cerp directly when cerp is on a public HTTPS URL. You obtain the OAuth access
token yourself and pass it as `authorization_token`:

```python
import anthropic

client = anthropic.Anthropic()
response = client.beta.messages.create(
    model="claude-opus-5-5",
    max_tokens=1000,
    messages=[{"role": "user", "content": "Which cerp tools do you have? Describe the ticket model."}],
    mcp_servers=[
        {
            "type": "url",
            "url": "https://cerp.example.com/mcp",
            "name": "cerp",
            "authorization_token": ACCESS_TOKEN,  # from your identity provider
        }
    ],
    tools=[{"type": "mcp_toolset", "mcp_server_name": "cerp"}],
    betas=["mcp-client-2025-11-20"],
)
print(response.content)
```

Only tool calls are used through the connector, which matches what cerp offers. Reference:
<https://platform.claude.com/docs/en/agents-and-tools/mcp-connector>

## Troubleshooting

| Problem | Fix |
|---|---|
| 401 Unauthorized | wrong or missing token; with OAuth, check `audience` equals the URL Claude uses |
| 400 with `-32020` | the client sent mismatched `Mcp-Method`/`Mcp-Name` headers; update the client |
| Connection refused from a hosted surface | cerp is on loopback; it must be on a public HTTPS URL |
| No tools listed | nothing exposed, or a kill switch is on; check the startup log line `cerp ... ready: ... N tools` |
| 429 | rate limit per token (`limits` in the configuration) |
