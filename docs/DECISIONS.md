# Technical decision log

This record captures the project's durable decisions, their rationale,
consequences and review conditions. Read [AGENTS.md](../AGENTS.md) for
operational instructions. Accepted means the decision is agreed; it does
not imply that every implementation or test is complete.

## ADR-001 — Independent fork and SemVer

**Date:** 2026-11-26 · **Status:** Accepted

The project originates from snordquist/alexa-mcp 0.7.0, commit
a369d5f86858d8d43d4a982bedc5bffdaacccf0c. Keep MIT attribution, but use an
independent release lifecycle. The maintainer approved dropping the
hardened suffix and starting at 1.0.0-rc.1. Subsequent candidates use rc.2,
rc.3, etc.; stable 1.0.0 follows live acceptance. Use patch versions for
compatible fixes, minor versions for compatible features and major
versions for incompatible changes.

package.json is the application version authority; lockfile root metadata,
MCP handshake, OCI label and GHCR release tag must agree. The npm package
is private to prevent accidental npm publication. Keep old release names
and digests as historical facts, not rewritten aliases. No latest tag.

**Rationale:** avoid coupling the fork's roadmap and version numbers to
upstream while preserving provenance and avoiding version drift.

**Consequence:** 1.0.0-rc.1 requires a validated new build. Merely retagging
an older binary does not update its embedded version. For a stable
release whose embedded version changes, build and validate again.
If promoting an existing digest without rebuilding is ever desired,
document the embedded-version difference and obtain explicit approval
rather than violating the consistency rule.

## ADR-002 — Branching, documentation and controlled integration

**Date:** 2026-11-26 · **Status:** Accepted

Use feature/fix/docs branches from develop, PRs into develop (squash),
then reviewed promotion to main (merge preserving ancestry). Check the
exact head and successful CI. After each promotion verify the resulting
commit has both expected parents and the reviewed tree. If a previous
merge lost ancestry, reconcile only after verifying both trees and use
a non-force update; do not rewrite history. PR #10 restored ancestry and
its final merge had both expected parents. No automatic merge or direct unreviewed
promotion. Group related changes to limit redundant CI. Maintain an English
README, CHANGELOG (Keep a Changelog with Unreleased), and technical docs.
Add or supersede decisions here when changing a project-wide rule.

**Rationale:** maintain an auditable history, independent development and
release boundaries, and consistent instructions for future agents.

## ADR-003 — GitHub Free and efficient CI/CD

**Date:** 2026-11-26 · **Status:** Accepted

The maintainer uses GitHub Free. Keep the public repository and public
GHCR distribution; standard hosted Ubuntu runners only. Do not incur
paid charges or enable paid services without explicit permission.
Verify billing conditions before changing the architecture.
Use one automatic shared validation action, manual compatibility checks,
cancel superseded runs, timeouts and seven-day retention of compact
Trivy reports. No image archives as Actions artifacts. Avoid building
for publication on every commit. Dependabot checks weekly (npm, Docker,
Actions), with at most one open version-update PR per ecosystem toward
develop; no unattended merge.

**Rationale:** keep cost and maintenance overhead low without weakening
security checks. Public package visibility was confirmed by the maintainer;
anonymous download of RC.2 was subsequently confirmed by the maintainer.
The 2026-11-27 check used an empty Docker client configuration with cached
layers; cold-cache transfer is not a required acceptance gate.

## ADR-004 — Release gate and immutable deployment identity

**Date:** 2026-11-26 · **Status:** Accepted; candidate publishing implemented,
stable promotion and first stable publication completed.

Only publish with deliberate workflow_dispatch from main and explicit
confirmation. Use the exact tested linux/amd64 image from the validation
job; packages:write only where needed. Pin reviewed action and base-image
digests. Use the version as the GHCR tag, block existing tags, and record
the digest. Never treat a mutable tag as deployment identity. Retain the
previous image/digest and configuration for rollback. No automatic
deployment, no Watchtower updates and no unnecessary republishing.

Release gates include locked dependencies, npm audit and provenance,
unit/offline MCP tests, strict proxy patch, Docker build, user and
permissions checks, Compose validation and Trivy. Block critical and
fixable high findings; review unfixed highs rather than suppressing them.
No real account data in CI. Investigate failed attestations; never disable
the check merely to continue. The earlier eventsource-parser attestation
failure did not recur in later runs; its root cause is unknown.

**Rationale:** publish only reviewed artifacts and preserve recoverability.
A successful registry push does not prove anonymous access or live
Amazon integration. Base digests plus npm locks improve repeatability;
Debian security updates and changing scanner databases mean builds are
not guaranteed bit-for-bit reproducible.

## ADR-005 — Docker-first minimal runtime and low resource usage

**Date:** 2026-11-26 · **Status:** Accepted and implemented in candidate.

Target a headless Linux amd64 home server with Docker Compose v2.
Build with Node 22; run on Debian 13 with only the runtime and production
dependencies, no npm/Yarn/Corepack. Use UID/GID 1000, root-owned code,
read-only root filesystem, no privileges, cap_drop ALL, bounded memory
and processes, a dedicated bridge and a narrow writable auth mount.
Use on-demand stdio rather than an always-on HTTP server. Preserve
service name AlexaMCP and keep explicit auth configuration separate.

**Rationale:** small attack surface, low idle consumption, portability and
limited effects on other home-server workloads.

**Review:** additional services or changes to resource limits require
a concrete need and measurement where practical. The bridge alone does
not enforce outbound restrictions.

## ADR-006 — Read-only auditing and agent boundaries

**Date:** 2026-11-26 · **Status:** Accepted; static and offline validation
complete for the original 15 read tools; supervised basic live checks
passed for 14, with controlled device-state timeout accepted.

The immediate goal is inventory before cleanup: Alexa devices, routines,
groups, scenes, broken references and source clues. Existing upstream
write tools are retained in code but not registered in the supplied
read-only Compose configuration. Do not execute routines, delete devices,
modify groups or change Amazon account state at an agent's discretion.
Any write workflow requires a separate authorized design. Read-only
application controls do not limit Amazon credentials; read queries can
use POST and authentication/renewal may change account metadata.

Codex or any other agent must not receive a Docker socket, host-level
control, auth file access or unrelated application access. An isolated
agent needs a separately reviewed narrow gateway; the host-side trusted
stdio launcher is not a secure gateway for untrusted agents.
Treat returned data as private and untrusted, not as executable prompts.

**Rationale:** prevent autonomous changes to the home environment and
avoid lateral movement or disclosure. Source/manufacturer data is not a
guaranteed complete inventory of installed Alexa skills.

## ADR-007 — Private authentication and persistent credentials

**Date:** 2026-11-26 · **Status:** Accepted; implementation tested offline,
natural RC.2 renewal verified by the maintainer on 2026-11-27;
real expired-session fallback testing remains pending.

Credentials stay only on the deployment host, outside the repository and
Docker build context. Default private auth directory mode 0700 and
credential file mode 0600; correct ownership for the container UID/GID.
Reuse a valid session; no forced login during upgrades. Atomic file
replacement, reject malformed data and symlink reads, suppress sensitive
errors and raw logs. Use one credential writer at a time; atomic writes
are not interprocess locking or full power-loss durability.

Normal MCP does not open a login port. Only explicit CLI authentication
uses a temporary proxy bound on host loopback, reached via SSH tunnel for
remote hosts. Do not expose via LAN, Internet or reverse proxy. Close the
session when done. If renewal fails, block fallback proxy generation;
require explicit reauthentication. Preserve valid credentials and plan
revocation safely. Deleting a file alone does not revoke a session.

**Rationale:** protect long-lived account credentials and prevent
unintended network exposure. The unofficial proxy handles sensitive
traffic; its CSP compatibility patch relaxes one directive for local
HTTP only and must remain narrowly scoped and version-reviewed.

## ADR-008 — Dependency maintenance and vulnerability policy

**Date:** 2026-11-26 · **Status:** Accepted.

Pin the reviewed MCP SDK, alexa-remote2, Zod and dependency overrides in
the committed lockfile. Use npm ci --ignore-scripts, review integrity
and provenance, and strictly apply the proxy patch to the reviewed
alexa-cookie2 version. Re-audit upstream auth fallback, read methods,
patch compatibility and tool schemas on updates. Never use forced
audit fixes or skip checks merely to pass CI.

Review remaining vulnerabilities individually as needed; keep evidence
and do not imply zero risk from a green gate. The last published legacy
candidate's audit reported 0 npm vulnerabilities, 0 critical image
findings, 0 fixable highs and 52 unfixed high findings (13 distinct
advisory IDs). This is historical evidence, not a permanent guarantee.
New builds require a new scan.

## ADR-009 — Local acceptance and future development sequence

**Date:** 2026-11-26 · **Status:** Accepted plan; not all tasks implemented.

1. Independent versioning validation and promotion completed (PR #6).
2. Manual publication of 1.0.0-rc.1 and 1.0.0-rc.2 completed; see
   [GHCR.md](GHCR.md) and [CHANGELOG.md](../CHANGELOG.md) for evidence.
   RC.1 passed 14/15 basic live checks and exposed a device-state error
   handling defect. RC.2 live regression verified all other tools and controlled state
   timeout. Natural RC.2 renewal and anonymous pull confirmed on 2026-11-27.
3. Anonymous pull, image identity, independent candidate configuration,
   rollback preservation and stored-session reuse completed for RC.2.
4. Supervised RC.2 read-only inventory, controlled error handling, reuse
   and natural renewal verified; sanitized evidence in STABLE_ACCEPTANCE.md.
   Explicit reauthentication and live expired-session failure tests remain
   separate checks when needed.
5. Maintainer accepted residual risks on 2026-11-26 and reported completed
   live acceptance on 2026-11-27. Stable review, authorized promotion and manual
   1.0.0 publication completed on 2026-11-27; stable-image basic host regression and stored-session reuse subsequently
   passed. Post-test credential metadata, cleanup and natural stable-image
   renewal remain pending.
6. Implement and verify outbound network restrictions with narrowly scoped
   Amazon destinations and request semantics. Do not present the bridge
   as an allowlist; do not blindly block all POST requests.
7. Design a constrained Codex integration without granting the agent
   Docker access or credentials. Review permissions and threat model
   before any deployment.
8. Implement local JSON/CSV inventory export: on demand and optionally
   weekly, preserve last successful snapshot, keep history and distinguish
   unknown source/skill data from confirmed data. No credentials in
   exports. Store and restrict sensitive inventory locally.

The exporter, agent gateway and additional egress controls are distinct
features, not required for the first stable application version if its
live acceptance criteria are met and limitations are disclosed. Egress
restrictions and the restricted gateway must be reviewed before granting
an untrusted agent live account access. Any schedule is a future proposal,
not an active task or deployed service.

## ADR-010 — Bound live device-state requests and report errors explicitly

**Date:** 2026-11-26 · **Status:** Accepted; implementation published in RC.2;
controlled timeout and subsequent inventory verified live, state retrieval pending.

RC.1 live acceptance passed basic checks for 14 of 15 read tools. The
state endpoint returned a JSON message matching throttling patterns,
which the MCP handler incorrectly reported as success. The HTTP status
was not captured. The API remains unofficial; no guarantee of a
successful state response is possible.

For state queries, require nonempty deviceStates and an empty errors array,
otherwise return a sanitized MCP error with a stable code. Treat partial
results as errors rather than silently implying complete success. Keep
valid response shape unchanged. Use a 25-second application response
deadline after authentication, explicit 15-second upstream timeout and
60-second process-local cooldown on throttling or timeout. Permit one
outstanding state query per MCP process; retain the slot until the callback
settles, even after the deadline. Do not add retries or reset processes to
evade Amazon's limits. Other read tools are not gated by this state-query
guard. A never-settling callback can leave state queries blocked for the
session; close it normally after use. No cross-process rate limiter or
upstream cancellation is implemented.

**Rationale:** distinguish unavailable state from successful inventory,
avoid amplifying throttling, and bound waiting without exposing upstream
messages or weakening existing authentication/security controls.

**Acceptance:** synthetic regression checks; then a limited real query
after a normal quiet interval, confirming either valid state or an
explicit error within the response deadline. Record actual successful
state retrieval separately. No retries to bypass a rate limit.

## ADR-011 — Stable publication acceptance gate

**Date:** 2026-11-26 · **Status:** Accepted; 1.0.0 published, basic host regression passed; remaining host checks pending.

Reuse the single manual GHCR publication workflow for RC and stable
SemVer, with the same build, security and immutable-tag gates. Stable
versions additionally require explicit workflow approval and a
version-specific reviewed acceptance record in docs/stable-acceptance.json.
All acceptance fields start false; never mark them true without evidence
and maintainer approval. See [STABLE_ACCEPTANCE.md](STABLE_ACCEPTANCE.md).
Do not publish stable before natural RC.2 renewal, anonymous pull and
acceptance of the documented residual risks. This is a human evidence
gate, not a CI live account test. No secrets or paid services are added.
The version-specific record must be updated for future stable releases.

**2026-11-27 acceptance clarification:** the current criteria require an
anonymous pull of the reviewed digest, not a forced cold-cache layer
transfer. The maintainer reported a successful pull with an empty
DOCKER_CONFIG and cached layers, and successful natural RC.2 renewal.
Record that scope without claiming a fresh transfer or independent live
verification. Recommend a cold-cache pull of the published stable digest
in a disposable environment. All acceptance fields for 1.0.0 are now
recorded; review and explicit merge/publication authorization remain
separate requirements. Both authorized promotions and the manual stable
publication completed on 2026-11-27. The exact publication source, digest
and validation evidence are recorded in GHCR.md; no new publication is
required for documentation-only changes. The actual stable digest passed the maintainer-reported anonymous pull,
offline tests, stored-session reuse and nine basic live read checks.
Post-test credential metadata, cleanup and natural stable-image renewal
remain pending. Independent egress development may proceed without forcing
renewal; this does not authorize agent access or waive remaining tests.

## ADR-012 — Bound authenticated MCP stdio shutdown

**Date:** 2026-11-27 · **Status:** Proposed correction in 1.0.1-rc.1; CI and live acceptance pending.

The supervised guarded 1.0.0 inventory succeeded; closing stdin did not
finish within 45 seconds. The client interrupted the manager, which
returned 130. Independent Docker exec EOF and offline MCP closure passed.
Pinned alexa-remote2 8.1.1 creates a refresh timer on init and exposes
stop() to clear it and disconnect push; the timer is a likely cause, not
an independently measured sole cause.

The MCP process owns the remote from creation. On EOF, SIGINT or SIGTERM,
stop accepting new initialization and callback-wrapped requests, stop the
remote, close the transport and let active callbacks drain. Stop again on
a late initialization callback; preserve synchronous atomic cookie writes
already in flight. Failed initialization also releases its resources.
Do not change the renewal interval, disable renewal or reauthenticate.
Upstream requests cannot all be cancelled; a callback can transiently
create resources during shutdown. A ten-second unref'ed deadline exits
nonzero if handles remain, rather than reporting a clean shutdown.
Normal EOF should exit zero; signals retain conventional 130/143 status.
The egress manager still needs independent bounded lifecycle protection.

Test the actual entrypoint with synthetic remote initialization, a real
upstream stop(), long-lived timer, late callback, initialization failure,
signals and a stuck handle. No account data or network access in tests.
Use an independently published RC and supervised live acceptance before
the stable 1.0.1 release; do not mark the 1.0.0 acceptance record as
approval of a different version. Keep 1.0.0 as rollback. Reconcile the
separate Egress draft after the correction; allocate its ADR number then.

## ADR-013 — Optional native Streamable HTTP

**Date:** 2026-12-07 · **Status:** Implemented candidate; validation and live acceptance pending.

Keep stdio as the default. Add an explicit read-only HTTP mode with the
existing SDK, stateless JSON responses and one request-local MCP server
per POST. All handlers share the existing lazy Alexa connection and
process shutdown signal. No extra dependency, Docker socket or transport
sidecar. Sessionless operation is appropriate for the existing tools;
no unsolicited notifications or resumable streams. Limit request body,
connections and concurrent HTTP requests. Disconnected clients can leave
an upstream operation running; the HTTP cap is not an upstream rate limit.

Require a private file containing a 256-bit hex backend bearer token,
validate Host and reject browser Origin headers. Do not publish backend
ports. A dedicated internal Docker network connects only the gateway
and this backend; the existing outbound bridge is not an egress allowlist.
Gateway client authentication, authorization, TLS or loopback transport,
egress enforcement and real integration must be verified before access
by agents. Use one credential writer; never run stdio and HTTP together.

**Acceptance:** offline HTTP SDK handshake, tool inventory, missing auth,
negative security checks, concurrent requests, shutdown and existing CI.
Then reviewed gateway configuration, real device and routine reads, and
supervised credential reuse/renewal. No automatic publication.

## ADR-014 — Separate guarded egress component

**Date:** 2026-11-27 · **Status:** Implementation draft; stable application
baseline revised to the published shutdown-fix RC; new supervisor acceptance pending.

Use a self-contained egress/ folder and README, separate Compose project
rather than an override, Squid CONNECT without TLS interception, exact
Spain allowlist, and root-controlled on-demand launcher. Add temporary
host nftables table and default-deny network namespace rules before
starting real processes. This refines the earlier iptables-chain and
persistent-service design: nft transactions keep our rules separate from
Docker/Netavark and namespace rules block embedded DNS before DNAT.
No permanent systemd service is necessary when containers cannot restart
automatically and each guarded session reapplies policy. Review cleanup,
fail-closed behavior, DNS, scope and limitations in egress/THREAT_MODEL.md.

The maintainer approved separate host manager, system configuration and Docker
stack directories. Install code at /opt/alexa-egress-manager, configuration at
/etc/alexa-egress-manager, Docker files at /opt/containers-data/AlexaEgress,
temporary state at /run/alexa-egress-manager, and a fixed root-only command
at /usr/local/sbin/alexa-egress-manager. All three installation directories
must be root-controlled; refuse unsafe ancestors or existing destinations.
New directories are normalized to root:root without changing existing
ancestors. No changes to account credentials or existing stack files.

The initial guarded baseline was published 1.0.0. After its live EOF
failure, use the published 1.0.1-rc.1 digest as the provisional baseline.
Do not confuse it with stable acceptance; switch to a reviewed 1.0.1
stable digest after the separate publication gate. CI isolation checks pull and verify this exact artifact
anonymously, build the local Squid image, and test the actual installer
and installed entrypoint on an ephemeral runner. The existing shared
application CI continues to validate the current source build. A future
change of application baseline requires explicit digest and compatibility
review. Keep the stable application version unchanged during this
reconciliation; decide the next release version separately before
promotion or publication. Never republish 1.0.0.

Bound the manager independently of application cleanup. Relay stdin with
at most 64 KiB buffered and a 15-second deadline once EOF/HUP is observed.
Poll attached exec processes every 250 ms; proxy exit or output disconnect
fails the session. Stop/remove the project and verify containers, networks
and bridge absence before deleting only its guard table. Defer repeated
signals during bounded cleanup and preserve guard on uncertainty. Failures
return nonzero, including stuck child, proxy exit and interrupted session.
Use fixed synthetic check-only fixtures and disposable-runner fault tests.
This is not a continuous policy integrity monitor or proof of proxy health.

**Rationale:** preserve the accepted stable application while testing
the independent network enforcement layer against the actual artifact.

**Acceptance:** prior draft CI passed, but the reconciled branch requires
fresh CI, synthetic host checks, supervised positive TLS and live inventory
and natural renewal through the guarded path, interruption/recovery tests
and resource review. No deployment, stable egress release, or autonomous
agent access is authorized by reconciliation. Remaining stable-image
renewal observation does not block independent egress development.

## ADR-015 — Guarded HTTP ingress (development stage)

**Date:** 2026-12-07 · **Status:** Candidate implementation; manager CI and initial supervised guarded HTTP
host acceptance passed. Permanent startup, natural renewal and resource review pending.

Reconcile the independent draft with current develop and the published
1.1.0-rc.1 candidate, preserving the existing stdio mode. Use the same
application digest for regression CI, not a new release. Prior stdio
acceptance does not cover HTTP.

HTTP requires a third, isolated ingress bridge with exactly the trusted
gateway and the application's distinct ingress address. The namespace
policy must allow only gateway-initiated TCP 3001 and established replies;
the application must not initiate connections on this ingress network.
Keep the existing private proxy-only TCP 3128 path and explicit DNS drops.
Never attach the proxy to the gateway network. Both host and namespace
rules must be scoped and default-deny within guarded interfaces.

The candidate manager checks exact network membership, peer identity,
mounts, source/destination addresses and application listener binding,
guard-before-process startup, failure cleanup and rollback. Use a separate
HTTP supervisor; do not treat stdin EOF as HTTP lifecycle control. No
automatic restart, and do not release guards until the application is
stopped and its network attachments are removed. A trusted host manager
must control startup; ordinary Compose up must not start an unguarded app.

The maintainer requires persistent AgentGateway SQLite. Supervised
initialize/list with the new frontend access-log filter false kept both
request log tables unchanged. Retain the database; verify log privacy
again for real calls before autonomous access. Keep any future metadata-only
audit policy separate and tested. No live credentials or private inventory
in CI, logs or repository.

## ADR-016 — Optional boot-managed guarded HTTP service

**Date:** 2026-12-07 · **Status:** Proposed operator configuration; live permanent unit acceptance pending.

Initial guarded HTTP acceptance passed on the maintainer's host; see
[egress acceptance](../egress/README.md). Keep the existing application
candidate, private credentials, SQLite and gateway client authorization.
Avoid repeating unrelated live Amazon tests or forcing token renewal.

For always-on HTTP, an operator-managed systemd unit may start the
root-controlled manager after Docker and the trusted gateway. Keep the
legacy writer disabled. Persist the external isolated ingress attachment
and exact gateway address in the gateway Compose configuration. No
automatic restart of the guarded manager on failure. Preserve existing
fail-closed checks, apply guards before starting processes, and allow the
main manager time to clean up on shutdown. This refines ADR-014's
on-demand-only operating model without changing default stdio behavior.
Do not start unguarded containers via Compose or Watchtower.

Verify permanent startup, cleanup/recovery and resource usage separately.
No autonomous agent access or stable publication is implied. Observe
natural credential renewal when due without forcing it.

## How to update this record

Use the next ADR number. Include date, status, context, decision, rationale,
consequences and validation/review conditions. Mark an obsolete ADR
Superseded by the new ADR, retaining history. Distinguish maintainer-approved
requirements, engineering choices, and unimplemented proposals. Never
include actual credentials, private host addresses, device inventories
or account data in this public repository.
