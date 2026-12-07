# Alexa MCP Egress Proxy

**Status: experimental, not released.** This optional component is developed
independently of the current application release. Do not deploy it until CI
and supervised host acceptance have passed. It is not a shared proxy for agents.

## Architecture

```text
Trusted host launcher (root; exclusive session lock)
  | applies scoped host and container-namespace rules
  | starts inert containers, verifies policies, then launches programs
  v
Alexa MCP -- stdio (no published port, read-only tools)
  |
  | IPv4 TCP 3128 only; no direct DNS or Internet
  v
Squid -- exact-host HTTPS CONNECT allowlist, no TLS interception
  |
  | separate bridge; DNS to specified resolvers, TCP 443 via selected uplink
  v
Amazon endpoints
```

The proxy has no credential mount, Docker socket or published ports.
The application has only the existing credential directory, never the
proxy's outbound network. Both use a read-only root filesystem, dropped
capabilities, non-root users, no restart and bounded resources.

## Files

- `Dockerfile`: Debian-based Squid image, pinned base and security updates.
- `compose.yml`: complete independent project; no Compose override merging.
- `allowed-domains.txt`: exact initial allowlist for Spain.
- `squid.conf.template`: CONNECT-only policy, cache and access logs disabled.
- `policy.py`: generates dedicated host and namespace nftables rules.
- `run.py`: guarded launch, preflight, cleanup and session lock.
- `install.py` and `alexa-egress-manager`: fresh root-controlled installation and fixed command entrypoint.
- `readiness.mjs`, `probe.mjs`, `test_policy.py`: live negative probes and synthetic policy tests.
- `.env.example`: generic example; keep the actual .env local.
- [Threat model](THREAT_MODEL.md): trust boundaries and limitations.

## Prerequisites and trust

Linux amd64, rootful local Docker Engine 28+ (isolated bridge support),
Compose 2.33.1+ (gateway priority), Python 3, nftables, iproute2 and nsenter.
Node 22.21+ with native proxy support. The current draft CI baseline is the published 1.1.0-rc.1 candidate
(Node 22), pinned to its immutable digest in .env.example. The launcher
supports both guarded stdio and explicit HTTP, with separate lifecycle supervision.
The launcher requires root and must live in a root-owned directory whose
ancestors are not group/world writable. Never expose this script, Docker
socket, root SSH or arbitrary command execution to agents. Review all files
and image identities before running any privileged command. This component
does not change global firewall policies or enable nftables.service.

## Build and configure (only after the development PR is reviewed)

From a reviewed repository checkout:

```sh
docker build --no-cache --pull -t local/alexa-egress:reviewed egress
docker image inspect --format '{{.Id}}' local/alexa-egress:reviewed
```

Review and scan this local image, including unfixed findings. The build uses
updated Debian packages, so it is not bit-for-bit reproducible. The proxy
is not yet published to GHCR. Pin the resulting local sha256 image ID;
do not use a mutable tag in the launcher configuration.

Pull and verify the exact published application image before using the launcher.
The launcher never pulls images or builds at runtime.

```sh
docker pull --platform linux/amd64 ghcr.io/ridgarou/alexa-mcp@sha256:c7b6e6e90a315bf73587fd8139d157aea59fa326e58d0db34865513765bf1e71
docker image inspect --format 'Version={{index .Config.Labels "org.opencontainers.image.version"}} Revision={{index .Config.Labels "org.opencontainers.image.revision"}}' ghcr.io/ridgarou/alexa-mcp@sha256:c7b6e6e90a315bf73587fd8139d157aea59fa326e58d0db34865513765bf1e71
```

Expect version 1.1.0-rc.1 and revision `cb4a803f6056c1df7500c0d915fb2443f47796ba`.
The normal stable installation remains independent and available for rollback.
The egress component is not included in the published 1.0.0 application image.

## Install the manager and Docker stack

The host manager is separate from the two Docker containers. Its fixed
installation layout is:

| Path | Purpose |
| --- | --- |
| `/opt/alexa-egress-manager/` | Python manager and Node diagnostic probes |
| `/etc/alexa-egress-manager/` | Local .env and configuration example |
| `/opt/containers-data/AlexaEgress/` | Dockerfile, AlexaEgress.yml, Squid policy and documentation |
| `/usr/local/sbin/alexa-egress-manager` | Root-only administration command |
| `/run/alexa-egress-manager/` | Session lock and generated temporary configuration |

All three installation directories are root:root, mode 0700; all their
ancestors must be root-owned, non-symlink directories with no group/other
write permission. The local .env must be root-owned mode 0600. Do not mount
these paths writable into Codex, Hermes or another agent; container UID 0
or Docker API access can defeat ordinary filesystem permissions.

Before installation, inspect the existing parent with
`namei -l /opt/containers-data`. If it is not root controlled, stop.
A root-owned ancestor with setgid and no group/other write permission is
acceptable. New directories and files are explicitly normalized to root:root;
setgid is not inherited into the installed directories. The existing parent
is left unchanged. Do not recursively change ownership or permissions of
existing stacks.

From a reviewed, pinned checkout, prepare a new staging directory and copy
only reviewed files. Do not execute unreviewed code as root.

```sh
sudo test ! -e /opt/alexa-egress-staging
sudo install -d -m 0700 /opt/alexa-egress-staging
sudo cp -a egress/. /opt/alexa-egress-staging/
sudo chown -R root:root /opt/alexa-egress-staging
sudo chmod -R go-w /opt/alexa-egress-staging
sudo /usr/bin/python3 -I -B /opt/alexa-egress-staging/install.py
```

The installer refuses existing destinations, including the previous
experimental layout and runtime directory. It does not modify Docker,
the firewall, credentials, other stacks or existing configuration.
It installs only an explicit file list, never a local .env from source.
The command uses an isolated Python interpreter and fixed paths.
After successful installation remove the reviewed staging copy.

Create the configuration separately (fresh installation only):

```sh
sudo test ! -e /etc/alexa-egress-manager/.env
sudo install -m 0600 /etc/alexa-egress-manager/.env.example /etc/alexa-egress-manager/.env
sudoedit /etc/alexa-egress-manager/.env
```

Set the reviewed app digest (the example uses the published 1.1.0-rc.1 candidate),
proxy image ID, selected physical uplink, auth directory and disjoint
IPv4 networks. Check existing Docker/Podman subnets and all host routes.
The launcher rejects overlaps. The Spain-specific locale and exact
allowlist are intentionally narrow. No credentials in .env or Git.
An installed Dockerfile can also be built with
`sudo docker build --pull -t local/alexa-egress:reviewed /opt/containers-data/AlexaEgress`;
scan the resulting image before configuring its immutable ID.

## Check without accessing the Amazon account

```sh
sudo /usr/local/sbin/alexa-egress-manager check
```

This uses an empty synthetic auth directory, not your actual session.
It builds/pulls nothing at runtime. It checks Compose, installs a new
host table, starts inert sleep placeholders, checks actual network
attachments/image IDs, installs namespace policy before executing any
application code, parses/starts Squid and runs negative connectivity
probes. On successful completion it removes its own containers, networks,
and firewall table. Output is diagnostic stderr only.

Optional positive test (one unauthenticated HTTPS request with verified TLS,
not an account login):

```sh
sudo /usr/local/sbin/alexa-egress-manager check --amazon
```

If the synthetic check fails during startup, repeat only after reviewing cleanup.
The optional `check --diagnostics` flag exposes bounded Squid startup diagnostics
and listener status on failure. It is rejected in real session mode; review
local network details before sharing output. No access logging is enabled.
Squid runs attached in the foreground so startup exit status is visible.
ICMP pinger and persistent network measurements are disabled.

Each isolation probe reports a fixed identifier, PASS/FAIL and a bounded
status code, including on failure. An explicit proxy denial must be HTTP 403;
a timeout or arbitrary error is not accepted as proof of that ACL. Direct
TCP tests distinguish timeout/no-route from connection refusal. DNS tests
combine a raw UDP query, resolver status and independent host evidence.
The embedded Docker DNS must increment its pre-DNAT drop counter. The
public resolver must increment its drop counter or be proven unreachable
by route lookup in the application namespace. A resolver ECONNREFUSED
alone is not sufficient. No DNS answers or raw upstream errors are logged.
The entire expected result sequence must pass before starting MCP.

If a check fails, investigate; do not broaden the allowlist or remove a
guard just to pass. CI does not need Amazon credentials.

## Supervised MCP session

Only after acceptance, with no other MCP/auth process accessing the same
credential directory:

```sh
sudo /usr/local/sbin/alexa-egress-manager run
```

This command is a stdio transport for a trusted MCP client, not an
interactive shell. Do not run compose up or exec manually to start the
application in protected mode. The launcher checks the auth directory's
ownership/mode and running bind mounts, and serializes its own sessions.
The ordinary deployment does not share the lock; stop all legacy sessions
first. Do not use any other writer or agent while this session is active.

The existing credential renewal path should use Node's native environment
proxy. Interactive first login/reauthentication is **not supported in this
guarded mode**. Do not expose a login proxy via Squid. If authentication
expires, close the guarded session and use the explicitly approved legacy
loopback SSH-tunnel authentication procedure only after reviewing the
temporary broader egress risk. Never overwrite valid credentials.

## Firewall, DNS and lifecycle

A dedicated transient `inet alexa_guard` host table is applied atomically.
Its INPUT/FORWARD hooks at priority -10 are after destination NAT and
before standard filter chains. It does not flush or change Docker,
iptables-nft or Netavark tables. Allowed packets still traverse normal
host rules. Namespace OUTPUT hooks at -150 are before Docker's DNS DNAT
at -100. No loopback DNS exception is present in the application policy.
The proxy uses explicit DNS resolvers (1.1.1.1, 1.0.0.1); private, reserved,
connected and explicitly routed IPv4 destinations are denied, with the
reviewed DNS routes excepted. IPv6 IP traffic is denied in both namespaces.
The proxy may still query arbitrary names if the trusted proxy itself is
compromised; this is not a guarantee of zero exfiltration.

The attached MCP exec is supervised by a bounded 64 KiB stdin relay. EOF
closes child stdin and starts a 15-second independent deadline (including
queued input); a stuck process fails rather than keeping the session open.
The manager polls the attached Squid exec every 250 ms and fails if it exits.
This does not prove Squid responsiveness or continuously verify policy or
routes. Child stderr is suppressed. A disconnected output pipe also fails.
A normal exit or interrupt removes the project before removing its host
guard. Repeated SIGINT/SIGTERM during bounded cleanup are deferred. A
failed cleanup retains the guard, attempts a targeted stop, and requires
manual inspection. A success marker is emitted only after cleanup.
SIGINT/SIGTERM return 130/143. No idle or total session timeout is imposed.

CI exercises the installed manager with empty synthetic auth using
`check --lifecycle mcp` (real offline MCP handshake/EOF) and
`check --lifecycle stuck` (fixed intentionally stuck Node process).
The disposable runner harness also stops only the test proxy and sends
SIGTERM to the test manager while checking concurrent launch rejection.
These options are check-only; never use fault injection on live sessions. No persistent service is needed: the next session reapplies policy.
A hard kill, Docker failure or interrupted cleanup can leave resources.
A subsequent launch refuses to proceed when existing project resources or
the host table are present. Do not delete the guard while any project
container is running. Recovery is an explicit root operation:

```sh
sudo docker ps -a --filter label=com.docker.compose.project=alexa-egress
sudo docker network ls --filter label=com.docker.compose.project=alexa-egress
sudo nft list table inet alexa_guard
```

After reviewing the IDs, stop/remove **only** the identified project
containers, then remove its two empty networks, then delete only
`inet alexa_guard` with `sudo nft delete table inet alexa_guard`.
Do not use global prune, flush ruleset, or restart Docker. Inspect any
remaining session directories under /run/alexa-egress-manager; they contain generated
config and possibly synthetic auth, not a copy of the real credential file.
Do not delete the lock while a launcher is running.

## Current acceptance evidence

The initial installed manager passed supervised host isolation (15/15),
unauthenticated verified TLS, and live inventory with 1.0.0. Normal EOF
then timed out. Published 1.0.1-rc.1 subsequently passed supervised live
inventory and normal closure with and without Egress, and 14 basic live
read-tool checks through Egress in one session (no live device-state
query). Credential file ownership/mode passed before and after the latter
session; renewal was not observed. These results refer to the prior
manager revision, not this new supervisor. New lifecycle CI and host
acceptance, cleanup inspection and natural renewal remain pending.
No stable egress release or agent access approved.

## Acceptance checklist

- Static tests, anonymous pull and identity of the pinned application candidate,
  CI proxy build, Squid parse/start, negative isolation probes, image
  vulnerability scan and verified cleanup. Shared application CI separately
  validates the current source build.
- Host checks with synthetic auth, including known live host/LAN services,
  DNS and direct IP/IPv6 paths, missing guard and concurrent launch.
- Positive verified TLS through native Node proxy, real supervised inventory
  and natural renewal; observe denied destinations without raw auth logs.
- Review proxy DNS resolution and TLS limitations; measure active and idle
  resource use. Review fresh image scan findings.
- Test interruption and recovery; verify existing unrelated services remain
  functional. No direct autonomous agent access until a restricted gateway
  and the operation-level controls have been reviewed.

A destination allowlist is not a method/path allowlist. CONNECT does not
inspect Amazon requests or guarantee a read-only Amazon account. See the
[threat model](THREAT_MODEL.md) before considering it a security boundary.

## Guarded HTTP mode (candidate; initial supervised acceptance passed)

Do not run the HTTP Compose override manually. The manager now accepts
`check --http --amazon` (synthetic credentials/token, one allowed TLS check)
and `run --http` (supervised live session). Complete the optional HTTP
configuration group in .env. The trusted gateway must already be attached
to a dedicated internal IPv4 bridge named `alexa-mcp-ingress` with
`com.docker.network.bridge.name=br-alexa-mcp` and
`com.docker.network.bridge.gateway_mode_ipv4=isolated`, at its exact
configured address. No other peer may be attached. Choose disjoint local
subnets. The external ingress network is operator-owned and is not removed
by manager cleanup. Keep the gateway's existing client authentication,
authorization, loopback publication and SQLite privacy policy.

The backend token must be an existing 64-byte lowercase hex regular
file, UID/GID 1000:1000, mode 0600, under root-controlled ancestors.
Only the read-only backend token mount is added. A separate copy for
the gateway and its independent client credential remain operator-managed.
The manager checks the gateway identity, runtime restrictions and peer
membership before and after creating the inert backend, then installs
namespace rules before starting Squid and the app. A local readiness
probe enters only the gateway network namespace and checks missing and
valid backend credentials without contacting Amazon. HTTP supervision
does not depend on stdin. Unexpected app/proxy exit or observed ingress
membership change ends the session and removes the guarded containers
before the firewall. No automatic restart or system service is installed.

Existing installation directories require a reviewed upgrade; the fresh
installer intentionally refuses to overwrite them. From a reviewed root-owned
staging directory, run `python3 -I -B upgrade.py` only with the guarded
manager stopped. It verifies the existing installation and lock, refuses
active guarded resources, backs up the replaced files and local .env under
/var/backups, and preserves the actual .env. Review the new example; do not
reuse an obsolete image reference. It neither runs Docker services nor
changes any firewall rules. Stop the old AlexaMCP
before using real credentials. Do not start the old and guarded services
together. The supervised acceptance below does not authorize unattended agent access.

### Guarded HTTP host acceptance (2026-12-07)

The maintainer reported the following on the exact manager revision
[d95c5e4](https://github.com/ridgarou/alexa-mcp/commit/d95c5e49f98618cedaaed3878a0f2eae7c88da16),
using the immutable published 1.1.0-rc.1 application and AgentGateway 1.7.0:

- Both [application CI](https://github.com/ridgarou/alexa-mcp/actions/runs/47815819346)
  and [egress CI](https://github.com/ridgarou/alexa-mcp/actions/runs/47815819412)
  passed, including upgrade preservation, HTTP authentication, reverse
  connection denial, other-peer denial, proxy failure and targeted cleanup.
- A locally cached proxy build initially had six fixable high findings
  (two OpenSSL CVEs across three packages). Rebuilding with no cache
  resolved these; fresh host scan: 53 high, zero critical, zero fixable.
  The local build is not reproducible from the base digest alone.
- The manager refused to launch while a legacy container still had
  writable credential access. Cleanup passed; the old writer was
  subsequently stopped before the guarded launch.
- Host startup passed all 15 negative probes, kernel DNS evidence,
  unauthenticated verified Amazon TLS, backend HTTP readiness and
  successful supervised gateway initialization.
- Real device, smart-home inventory and routine list calls succeeded
  through the complete guarded chain with the stored session. SQLite
  request and payload table counts remained unchanged. No inventory
  contents, counts, tokens or private network settings are recorded here.

These results establish initial supervised guarded HTTP acceptance, not
stable release approval, indefinite session reliability or autonomous
agent authorization. Natural renewal, permanent boot configuration,
host shutdown/recovery and idle resource review remain pending. Do not
force renewal or repeat live inventory merely to record documentation.

### Optional persistent systemd service (operator-managed)

After supervised acceptance, persist the external ingress attachment and
static gateway IP in the gateway's Compose file, removing its old
unguarded backend-network attachment. Preserve the existing SQLite mount,
gateway authentication and loopback port. Configure gateway restart
`unless-stopped` if boot startup is desired. Keep the legacy standalone
AlexaMCP disabled and stopped, with configuration available for rollback.

Stop the transient guarded manager first and confirm its scoped resources
and guard table are removed before recreating the gateway. Never start the
legacy credential writer and guarded service together. The ingress network
is externally managed; do not remove it during ordinary gateway recreation.

Example operator-owned unit for a gateway container named AgentGateway:

```ini
[Unit]
Description=Guarded Alexa MCP HTTP service
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=simple
UMask=0077
ExecStartPre=/usr/bin/timeout 90s /bin/sh -ec "until /usr/bin/docker inspect --type container --format '{{.State.Running}}' AgentGateway 2>/dev/null | /usr/bin/grep -qx true; do /usr/bin/sleep 2; done"
ExecStart=/usr/local/sbin/alexa-egress-manager run --http
Restart=no
KillMode=mixed
TimeoutStartSec=110s
TimeoutStopSec=150s
SuccessExitStatus=143 SIGTERM

[Install]
WantedBy=multi-user.target
```

Install as /etc/systemd/system/alexa-egress.service, verify with
systemd-analyze verify, daemon-reload, then enable and start it. The bounded
pre-start wait checks only that Docker has started the gateway; the manager
enforces peer identity and all other launch gates. Type=simple reports
active before the actual guarded readiness marker. Normal starts retain
the negative isolation probes, but do not require a separate positive
Amazon probe. KillMode=mixed lets the main manager perform cleanup on
SIGTERM before systemd kills remaining children after its timeout.
Restart=no intentionally fails closed on a proxy exit, changed gateway
identity or failed guard; investigate rather than blindly retry.
Stop the manager before gateway recreation or updates, then start it again.
If cleanup is incomplete, use the documented targeted recovery and never
remove active guards. This example has not yet been accepted on the live
host as a permanent unit.
