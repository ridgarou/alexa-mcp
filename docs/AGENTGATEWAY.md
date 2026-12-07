# Optional AgentGateway integration (candidate)

The published 1.0.0 image is stdio only. The 1.1.0-rc.1 image passed CI and manual publication; see [GHCR](GHCR.md) for its immutable digest. Host acceptance remains pending. Stop any stdio/auth writer.
Do not use the auth override with HTTP mode.

1. Create a dedicated Docker network: `docker network create --internal mcp_backend`.
2. On the host, create a private directory and generate a backend secret
   without printing it:
   `umask 077; openssl rand -hex 32 | tr -d '\\n' > /private/path/backend-token`.
   Use an actual existing private directory, mode 0700, and a file readable
   by the AlexaMCP UID 1000 and the gateway's configured UID. Prefer both
   services running as the same UID, or separate private copies. File mode
   must be 0600. Do not put this secret in Git, an environment variable or
   the gateway UI. Use a separate client credential.
3. Set ALEXA_MCP_HTTP_TOKEN_FILE to the absolute host file path in .env.
   Keep the existing private Alexa credential mount and regional settings.
   Use `docker compose -f compose.yml -f compose.http.yml config` to validate.
4. Add the same external mcp_backend network to AgentGateway, with no
   other untrusted containers on that network. Mount the backend token
   read-only at /run/alexa-mcp-http-token in AgentGateway as well.
5. The gateway target configuration (verify against the installed gateway
   schema; do not replace unrelated settings):

```yaml
mcp:
  targets:
    - name: alexa
      mcp:
        host: http://alexa-mcp:3001/mcp
      policies:
        backendAuth:
          key:
            value:
              file: /run/alexa-mcp-http-token
```

6. Before starting AlexaMCP, restrict the gateway host publication to
   loopback (for a trusted operator over SSH) or configure and test
   independent client authentication, authorization and HTTPS. A backend
   bearer token is not gateway client authentication. Rotate any previously
   shared gateway session key locally. Do not expose the UI or credentials.
7. Start the candidate using the HTTP override. No ports on AlexaMCP.
   Test initialize, tools/list and unauthorized access; then supervised
   list devices, routines and inspect a routine. Keep writes disabled.
   A source/manufacturer label is not a full Alexa skill inventory.
8. Verify restricted egress and client permissions separately before giving
   an autonomous agent live access. A Docker bridge alone is not an
   outbound allowlist. Do not mount Docker socket or Alexa credentials
   into a client. Keep inventory and activity results private.

The backend implements stateless Streamable HTTP with JSON responses:
POST /mcp, no session ID, GET/DELETE return 405. It uses the SDK's
existing protocol handling. Client sessions at the gateway are separate.
Four concurrent HTTP requests, 64 KiB body limit, bounded connections.
The shared Alexa connection initializes lazily and retains its normal
refresh timer until process shutdown. Interrupted upstream calls cannot
all be cancelled. No claim of live compatibility or egress enforcement
until acceptance checks complete.
