# Optional AgentGateway integration (candidate)

The published 1.0.0 image is stdio only. The 1.1.0-rc.1 image passed CI and manual publication; see [GHCR](GHCR.md) for its immutable digest. Initial supervised host integration passed on 2026-12-07; full acceptance remains pending (see below). Stop any stdio/auth writer.
Do not use the auth override with HTTP mode.

1. Create a dedicated Docker network: `docker network create --internal mcp_backend`.
2. On the host, create a private directory and generate a backend secret
   without printing it:
   `umask 077; printf %s "$(openssl rand -hex 32)" > /private/path/backend-token`.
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
5. AgentGateway 1.7.0 uses a backend authority rewrite that may omit
   the port from the Host header. With this version, explicitly include
   both `alexa-mcp` and `alexa-mcp:3001` in
   `ALEXA_MCP_HTTP_ALLOWED_HOSTS` (keep the existing loopback entries).
   Do not use wildcard hosts or disable Origin validation. A backend
   header modifier alone did not resolve the observed 403. The following
   MCP route configuration was used on the supervised host; replace the
   placeholder with a SHA-256 hash of a separate random client token
   (no trailing newline). Preserve unrelated configuration:

```yaml
mcp:
  policies:
    apiKey:
      mode: strict
      keys:
        - keyHash: "sha256:<client-token-sha256>"
    mcpAuthorization:
      rules:
        - 'mcp.tool.name == "alexa_list_devices"'
        - 'mcp.tool.name == "alexa_list_smarthome_devices"'
        - 'mcp.tool.name == "alexa_list_routines"'
        - 'mcp.tool.name == "alexa_get_routine"'
  targets:
    - name: alexa
      mcp:
        host: http://alexa-mcp:3001/mcp
      policies:
        requestHeaderModifier:
          set:
            host: "alexa-mcp:3001"
        backendAuth:
          key:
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
all be cancelled. Supervised gateway compatibility has been demonstrated for the four listed
read tools only. Full security acceptance remains pending; initial guarded HTTP host acceptance has since passed.

## Initial supervised host evidence (2026-12-07)

Published 1.1.0-rc.1 with AgentGateway 1.7.0:

- Both containers running; gateway host port bound to loopback, no
  published AlexaMCP port, dedicated internal backend network with two
  attached containers.
- Missing client token rejected with HTTP 401.
- Authenticated initialize and tools/list succeeded; initialized
  notification returned HTTP 202. Exactly four approved tools listed.
- All four approved live read operations succeeded with stored credentials,
  including retrieval of one existing routine and matching its ID.
- Repeat negative authorization test: direct invocation of an existing
  tool outside the allowlist and of a nonexistent tool both returned
  HTTP 400 with `unknown resource`. Both checks passed. AgentGateway
  v1.7.0 intentionally masks authorization denials with this message.
- Credential file retained mode 0600 and UID/GID 1000:1000 after tests.
  File metadata changed; this is not proof of natural periodic renewal.
- No inventory, routine details, credential bytes or private host
  topology are included in this public evidence.

Subsequent guarded HTTP host acceptance passed, including live-call log
privacy. See [egress acceptance](../egress/README.md). Longer-duration
lifecycle, permanent boot configuration, resource review, natural renewal
and client/UI security review remain pending. CI verified anonymous pull
of the pinned candidate. Do not attach the gateway to the proxy outbound
network or grant agents root access.

### Persistent database and access-log privacy (supervised check)

Keep the existing SQLite bind mount and session key. AgentGateway 1.7.0
supports the following configuration (merge into the existing file; never
copy a real session key into documentation):

```yaml
config:
  database:
    url: sqlite:///config/data.db
  storage:
    mode: readOnly
  logging:
    level: info
frontendPolicies:
  accessLog:
    filter: "false"
```

Remove the deprecated config.logging.filter when using frontendPolicies.
The maintainer reported successful initialize and tools/list with both
request_logs and request_log_payloads counts unchanged before and after.
This verifies suppression for that test, not all possible live tool
responses, other telemetry sinks or prior stored data. Keep SQLite private;
do not delete existing records without separate approval.

Subsequent real device, smart-home and routine list calls through the
guarded HTTP chain also left both SQLite request log tables unchanged.
This verifies those calls, not every possible future telemetry path.
