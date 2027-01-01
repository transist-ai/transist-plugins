# Compatibility

## Choose the runtime

Use the same release for the catalog, managed HTTPS and offline contracts.
Start with a fresh home. Keep older binaries, homes and installed packages
together for existing runs.

### Public runtime baseline

The published [Transist v0.3.0 release](https://github.com/transist-ai/transist/releases/tag/v0.3.0)
uses commit `7e6ee5322efc0b383254d3408c98c4bda722d102`.
Use [verified platform-specific release artifacts](https://github.com/transist-ai/transist/blob/v0.3.0/docs/public/reference/release-artifact-verification.md).
The executables must report exactly `transist 0.3.0` and `transist-admin 0.3.0`.
A version string alone does not verify source identity or artifact integrity.
Do not substitute a sibling
development build when a release check fails.

Full adoption is [blocked](validation.md#managed-dispatch-platforms). The historical
ARM64 acceptance gate and the Linux ARM64-only Tika image do not establish
managed dispatch support.

## Historical migration to v0.2.0

- Start new runs in a fresh home. Use `--mode standalone` for unsigned local
  examples; `development` was removed. Keep the old binary and home together for
  unfinished runs.
- Remove `with.verified_authorization` from affected workflows. Use
  `control.gate.manual` for feedback and `control.gate.signoff` for signed
  approval or rejection. A standalone sign-off skip does not approve a document.
- Pass `--review-id` for plain feedback or `--review-request-id` for document
  feedback. Read the current ID from `runs gate review-id` or
  `runs gate review-request`. Reuse the ID if retrying the same submission.
- The runtime stores the plain `review_id` locally and removes it before sending
  the decision to a plugin. Package schemas and pins stay unchanged.

## Runtime sources of truth

Read the release-pinned runtime documentation:

- [Plugin authoring](https://github.com/transist-ai/transist/blob/v0.3.0/docs/public/handbook/06-architecture-and-extension/03-plugin-authoring.md)
- [Plugin manifest](https://github.com/transist-ai/transist/blob/v0.3.0/docs/public/reference/plugin-manifest.md)
- [Workflow schema](https://github.com/transist-ai/transist/blob/v0.3.0/docs/public/reference/workflow-schema.md)

All 18 companion packages implement `transist.plugin.v1`.
Plugins and workflows [evolve independently](authoring.md#plugin-version-policy);
demo pins must match the respective local manifests. Runtime compatibility is a
separate tested baseline, not implied by matching version numbers. Seven vendored test
schemas match the reviewed commit byte-for-byte; [provenance](../tests/contracts/README.md)
records their paths and hashes. Schema equality is not installed acceptance.

## Managed HTTPS

Eleven demos use managed HTTPS. Transist v0.2.0 lacks this contract.
Use the [offline gate](validation.md#offline-network-gate) to check declarations.

The [host contract](https://github.com/transist-ai/transist/blob/v0.3.0/docs/public/reference/network-policy.md#host-and-client-requirements)
supports managed dispatch only on Apple Silicon macOS (`sandbox-exec`) and
Linux x86-64 (GNU or Alpine musl). Linux ARM64 is unsupported for managed dispatch.
Linux requires Bubblewrap, private user, network and PID namespaces, and the
matching `transist-sandbox-launcher`. Unsupported targets fail closed.

`anthropic` and `openai.compatible` at `0.2.1`, plus `http` and `jira.rest` at `0.2.0`, use
the broker only for managed steps. They require the runtime's matching
`HTTPS_PROXY` and `https_proxy`, connect only to its numeric loopback address,
and authenticate HTTP/1.1 CONNECT before sending TLS. The broker resolves the
target. The plugin verifies the target certificate and hostname with SNI.
There is no redirect, direct retry or proxy authorization on the target
request. Treat both proxy variables as invocation secrets. Never configure
them by hand. Keep each credential scoped to one reviewed provider.

### Review authority before use

1. Select an isolated home with `policy.profile: allowlist` and capability
   checks enabled. Permissive standalone fails with `managed_egress_policy_required`.
   Leave global and workflow network defaults unchanged. Managed steps need
   a supported sandbox and cannot run with `--local-only`.
2. Install the exact plugin. From the intended workspace, run `workflows check
   --path ./workflow.yaml --inputs-file inputs.json --format json`. Review
   `report.required_capabilities` and `report.policy_suggestion`. A bound source
   check can report `secret_value: not_evaluated`. It does not check the secret.
3. Install the reviewed workflow. Use `workflows check <id>@<version>` with the
   same inputs and `--format json`. For managed steps, installed validation
   reports `secret_value: deferred_to_preflight`. If only grants are missing,
   `diagnostics.authorization.eligible` is true. Fix any other blockers first.
4. Ensure the default output directory `<home>/policy/workflow-authorizations/`
   exists and `policy.sources` includes `workflow-authorizations`. Alternatively,
   select a new `--policy-output` file under an existing loaded policy source.
   Review the plan with the same home, working directory and bound inputs:

   ```sh
   transist --home "$HOME_DIR" workflows authorize "$ID_VERSION" \
     --inputs-file inputs.json --dry-run --format json
   ```

   `--dry-run` writes no policy and creates no run. Check `policy_output`,
   `policy.workflow_grants`, the plugin pins and every resolved path. Each
   host/port pair needs a separate grant such as
   `{capability: network, resource: "https://api.anthropic.com:443", operations: [tunnel]}`.
   Plugin grants, `connect` and `redirect` do not cover it. Review secret read
   authority and process delivery policy separately.
5. To apply the reviewed plan, rerun `authorize` interactively without `--dry-run`
   or `--format json`. Repeat the installed check. Static success still means
   `not_ready`. Authorized `check --live` can start plugins and checks secret
   availability; a missing secret blocks launch. Require `ready` before dispatch.
   Review again when inputs, workspace, policy or pins change.

### CLI limits

`freehand.cli@0.1.2` passes the validated pair to Freehand and excludes it
from the tool shell. `git.cli@0.2.1` sets `GIT_HTTP_PROXY_AUTHMETHOD=basic`
only for managed children. Local macOS probes reached CONNECT and SNI with
Git 2.53.0 using that setting, `gh api` 2.86.0 using defaults and Freehand
0.1.3 OpenAI Responses with both proxy variables. These probes stopped
before a successful provider exchange. A separate [offline Git pull](validation.md#offline-git-pull)
verified a synthetic fast-forward. Live Git access, push and `gh pr list`
remain unverified. Git SSH, QUIC, clients ignoring proxies, and clients
waiting for a 407 challenge cannot use this broker.

**Cursor Agent `2026.12.10-878bda3` is incompatible.** In an isolated macOS
probe with `NODE_USE_ENV_PROXY` set to either `0` or `1`, it sent
`CONNECT api2.cursor.sh:443 HTTP/1.1` with preemptive Basic but
`Host: api2.cursor.sh` without `:443`. The v0.3.0 contract rejects that mismatch. Require
a compliant client; do not rewrite headers or relax the demo policy.

`gh copilot` reached compliant CONNECT only for `api.github.com`. The
remaining destinations and OpenSpec child paths are unverified. GitHub CLI
targets public GitHub API only. Neither Codex nor OpenCode reached a
verified tunnel in isolated tests.
Configure Codex for OpenAI (`api.openai.com`) and OpenCode for OpenRouter
(`openrouter.ai`) before using their demos. These declarations do not select
providers or prove client support. Other configurations require review.
Ollama requires a local model and `127.0.0.1:11434` within the sandbox's
loopback namespace. A host daemon is unreachable on Linux. Loopback policy
does not enforce individual ports or restrict a separate daemon's egress.

## Historical baseline and proposal for runtime #117

**Reviewed behavior.** [Runtime #117](https://github.com/transist-ai/transist/pull/117)
is separate from the v0.2.0 release. At merge `01e3c079`, the
[network contract](https://github.com/transist-ai/transist/blob/01e3c0795d5e8d80b95d9fde9ce7a54d82cb5395/docs/public/reference/network-policy.md)
rejects resolved process and MCP allowlists with `network_allowlist_unsupported`,
including inherited policies and cleanup. This happens before `--local-only`
narrowing. Missing policy at every level defaults to unrestricted `any`.

| Boundary | What the runtime enforces |
| --- | --- |
| Linux process/MCP | Bubblewrap and the launcher create a private network namespace. `none` disables loopback; `loopback` enables it inside that namespace. Host listeners are outside it. |
| macOS process/MCP | `sandbox-exec` denies outbound connections for `none`; `loopback` allows local connections without filtering endpoints. |
| HTTP adapter | Checks the service origin, port and TLS policy for handshake, health, invoke, redirects and cancellation. It cannot police calls made by that service. |

Neither local sandbox enforces host, port, TLS or redirect metadata. A
namespace-local test peer proves fixture behavior only. The catalog's
[`http` process client](../plugins/http/README.md) rejected loopback in
`0.1.0`. The `0.2.0` plugin change allows only listed literal loopback IPs
and ports in that mode, with same-origin redirects. This supports local
fixtures. The previous external demo requested a process allowlist and was
blocked under #117.

**Proposed, not shipped.** For bounded Anthropic, OpenAI-compatible and Jira
API actions, use separately versioned HTTP plugins with `provider_kind: external`.
The runtime would allow only the reviewed HTTPS APP service origin and port.
The operator would own a second boundary: one fixed upstream per deployment,
with independent egress controls, verified TLS and fixed methods and routes.
Reject redirects, arbitrary URLs, caller-supplied headers and proxy overrides.
Do not expose a generic relay, shell or workspace.

- Use exact `with.secret_refs` and a declared HTTP `header` binding for service
  authentication. Keep upstream credentials at the service. Missing HTTP secret
  authority blocks dispatch; never widen policy or reuse process grants.
- Bound input and output bytes, tokens, concurrency and total time. Handle APP
  cancellation by invocation ID, stop upstream I/O and discard late results.
  Report only observed usage. Redact credentials and sensitive payloads from
  errors, logs, traces and evidence. Keep run state and recovery local.
- Accept bounded JSON only. The [compiler](https://github.com/transist-ai/transist/blob/01e3c0795d5e8d80b95d9fde9ce7a54d82cb5395/crates/transist-compiler/src/validate/dataflow.rs#L224)
  limits `$document` to process invokes. Keep managed file actions local;
  never send staging paths or silently convert reviewed files into prompts.

**Decisions before adoption.** Agree who operates and trusts the service,
how to authenticate cancellation, and how to record upstream transfers and
uncertain outcomes. Decide whether the runtime needs an explicit, reviewed
document export/import contract or a host-owned provider transport.

Keep CLI wrappers and OpenSpec on process adapters. Restricted remote CLI
execution needs a runtime decision on enforceable egress for child processes.
Keep affected demos blocked. Review implicit `any` separately: use `none`
for local reads and echo; assess host Ollama access on Linux before choosing
loopback. Never remove an allowlist to make validation pass.

## Execution and publication boundary

Use Python 3.11 for maintained checks, native Go for Ollama, Docker for required
Tika/service fixtures, and the runtime's native sandbox (`sandbox-exec` on macOS,
bubblewrap on Linux). Package guides list additional prerequisites. Missing
required prerequisites or skipped required suites block release acceptance.
Required tests use deterministic providers; live credentials are unnecessary.

Packages are unsigned source examples in a source-only release. No publisher
signature, trust root or live-provider acceptance is supplied. Fixture trust
checks do not establish publisher signing. Governed adoption requires signatures
and approving trust for the exact selected bytes.

The [runtime-bundled shell](https://github.com/transist-ai/transist/tree/v0.3.0/plugins/shell)
and [companion shell](../plugins/shell/README.md) have separate payload identities.
Do not interchange bytes or signatures. Selected-byte changes require a new
digest and, for governed use, a matching signature. After initial publication,
also bump the affected plugin version and validate in a fresh home without
overwriting existing installs.

## Historical evidence

The [v0.1.0 acceptance record](https://github.com/transist-ai/transist-plugins/blob/9553f00f51f4fdd4e3b94981acd06c159d27984b/docs/validation.md)
covers the earlier baseline and source snapshot only.

The [archived compatibility record](history/compatibility.md),
[publication validation](history/validation.md) and
[Step 12 checkpoint](history/revised-workflow-authoring-step-12.md) retain older
development versions, source tuples and results. Their legacy links may be
inaccessible. They are not public reproduction targets and do not establish
acceptance of this public runtime or the final publication bytes.
