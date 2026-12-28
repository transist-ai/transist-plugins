# Source catalog validation

## Status: full adoption blocked

The full catalog requires unreleased [runtime #128](compatibility.md#managed-https-candidate-128)
at `cc127a654747e5091766f3781ecdb2177af8756b`. The published v0.2.0
runtime is a schema baseline only. A compatible runtime release and complete
native acceptance evidence are still outstanding.

## Managed dispatch platforms

The [#128 host contract](https://github.com/transist-ai/transist/blob/cc127a654747e5091766f3781ecdb2177af8756b/docs/public/reference/network-policy.md#host-and-client-requirements)
supports managed dispatch only on **Apple Silicon macOS** and **Linux x86-64**
(GNU or Alpine musl). Linux ARM64 is unsupported for managed dispatch.
Other targets also reject managed mode without unrestricted fallback.

At `70aafeb`, the [hosted GNU runtime job](https://github.com/transist-ai/transist/actions/runs/52285818627/job/161699252170)
failed because Bubblewrap could not mount `/proc`. Its direct child `cc127a6`
changes only runtime CI. Require green [#128 assurance checks](https://github.com/transist-ai/transist/pull/128/checks)
for `cc127a6` before accepting Linux validation.
The catalog's synthetic tests and `workflows explain` do not exercise that sandbox.

The historical native macOS ARM64 and Linux ARM64 acceptance requirements
remain in place. The [Tika fixture](../plugins/tika.http/README.md) separately
requires a Linux ARM64 image. Neither provides Linux x86-64 managed dispatch
evidence. The existing ARM64 gate cannot establish full #128 adoption, and
an x86-64 run cannot replace the ARM64 gate.

## Offline network gate for runtime #128

Use the [pinned CLI build](ci.md#run-locally). No grants are needed to explain.
Neither official v0.2.0 nor #117 supports these managed demos.

```sh
python3 -B tests/test_demo_network.py
python3 -B tests/test_managed_connect.py
python3 -B scripts/check_demo_network.py --transist "$TRANSIST_BIN" --strict
```

The checker calls `workflows explain --format json` for each demo with a
fresh, absent `--home`. It checks source identity, actions and bound network
declarations, including the sorted managed pairs. Every demo must explain.
It never installs packages, runs steps or contacts providers. Explain does
not prove readiness or sandbox enforcement.

| Baseline | Demos |
| --- | --- |
| Managed API clients, port 443 | `anthropic`: `api.anthropic.com`; `http`: `httpbin.org`; `openai.compatible`: `openrouter.ai`; `jira.rest`: `your-domain.atlassian.net` (replace the placeholder in both URL and policy) |
| Managed CLI steps, port 443 | `codex.cli` and `freehand.cli`: `api.openai.com`; `opencode.cli`: `openrouter.ai`; `github.cli`: `api.github.com`; `cursor.cli`: `api2.cursor.sh`, `agentn.us.api5.cursor.sh` |
| Copilot endpoints, port 443 | `github.copilot.cli` and both `openspec` steps: `api.github.com`, `api.githubcopilot.com`, `github.com` |
| No outbound access | `git.cli`, `git.mcp`, `shell` |
| Loopback | `text.http`: `http://127.0.0.1:18765`; `ollama.cli`: `127.0.0.1:11434` (host daemon unavailable in a Linux network namespace) |
| HTTP adapter allowlist | `tika.http`: `tika.example.invalid:443` (placeholder service) |

All 17 demos must pass `--strict`: zero blocked and zero unrestricted
defaults. Static CI runs `--source-only` and checks
the inventory, step overrides and inherited policies without calling Transist.
It accepts only flat invokes. Cleanup, modules, conditional paths and other
new fields fail until the checker covers them.
Review changes to the baseline with each migration. Pin restrictions in `DEMOS`.

The transport suite builds a local Go `httptest` peer using only the standard
library. It checks the exact authenticated CONNECT frame, verified TLS and SNI,
credential separation, deadlines, response limits and denial paths. A Python
audit hook rejects target lookup and connections outside the fixture. The
installed loopback cases exercise the legacy paths. Neither suite proves live
provider or third-party CLI compatibility.

The [Jira attachment regression](../tests/test_managed_connect.py) checks direct
binary downloads at both `/rest/api/3/attachment/content/{id}` and the `/jira`
prefix. It requires `redirect=false`, preserves other query fields and rejects
303 and off-origin downloads without another connection. The non-managed
relocation test checks the original URL, per-file byte limit and relative paths.
The candidate `jira.rest@0.2.0` selected payload (15 files including `plugin.yaml`)
has `plugin_dir_sha256`:
`665fd4da142100b2b5f8b1572a3dba95d24ce2757492c9314c7f0ea6df2fb4bb`.
Recheck installed bytes against this digest before reusing prior evidence.

The macOS [client probes](compatibility.md#cli-limits) stopped before provider
acceptance. Git, `gh api` and Freehand reached SNI. `gh copilot` confirmed
CONNECT only for `api.github.com`. Cursor Agent `2026.12.10-878bda3` omitted
`:443` from `Host` and fails closed. Codex, OpenCode and OpenSpec remain
unverified. A passing explanation checks the declaration even for a blocked client.

### Offline Git pull

On Apple Silicon macOS, installed `git.cli@0.2.1` with Git 2.53.0 completed
a synthetic Hotfix `pull_current_branch` through the native sandbox and broker.
An offline-only #128 test CLI replaced the broker's private DNS and dial paths.
Git verified two TLS connections (discovery and pack transfer), fast-forwarded
and left the workspace clean. This covers neither live remotes nor pushes.

## Historical results: runtime v0.1.0

The complete gate passed on native **macOS ARM64 and Linux ARM64** on
2026-11-08 against identical exported source bytes, with zero required-suite
skips. Publication and validation of the eventual committed snapshot still
require a separate approval checkpoint. The target is public runtime **v0.1.0**, commit
**`44a762cdd8ec2d967497dbd5be5534618da61ec6`**; see
[compatibility](compatibility.md) and the
[public release](https://github.com/transist-ai/transist/releases/tag/v0.1.0).

| Required surface | Release status |
| --- | --- |
| Native macOS complete release-candidate gate | PASS: all 11 commands |
| Native Linux complete release-candidate gate | PASS: all 11 commands |
| Exact inventory/mode parity and independent secrets scan | PASS: 400 files; no unresolved findings |

### Observed coverage and environment

Both platforms passed 148 root tests, all 16 offline packages, all 15 registered
installed runners, native Go tests/race/vet, five host service-fixture tests, two
network-none container fixture tests, and the complete real Tika/Qdrant validator.
The latter includes hash-locked model provisioning, offline operation and runtime
network-isolation checks. Negative-test output is not a skipped suite.

| Tool/platform | macOS | Native Linux VM |
| --- | --- | --- |
| OS / kernel | macOS 15.7.7 (24G720), ARM64 | Linux 6.1.0-54-cloud-arm64, ARM64 |
| Python | 3.11.7 | 3.11.2 |
| Go | 1.22.5 | 1.22.12 |
| Docker | 26.1.3 | 20.10.24 |
| Compose | 2.27.0 | 1.29.2 |
| Gitleaks / actionlint | 8.30.0 / 1.7.12 | 8.30.0 / 1.7.12 |
| Sandbox | sandbox-exec | bubblewrap 0.8.0 |

Release executable SHA-256 identities:

| Platform | `transist` | `transist-admin` |
| --- | --- | --- |
| macOS ARM64 | `8dd6761fefb521b4f8778c8b6990c4f985c1073728ca61d7a8d15b735402670d` | `82230e43493e47ad46153f13ed64085976944931e099b3073277addd8d898b07` |
| Linux ARM64 | `593a9b5b470f57b785461a5ca73971c262ed11718e7465470ec1f4ae55d4c43b` | `4e0a23ef1cb525e1f3859967a57cc14157fe7e6e46efcdd8f3c8208a1d6ce181` |

The release archives and signed release manifest were verified against the public
release key; the Git tag itself is unsigned. Exact candidate inventories,
before/after hashes and per-command logs are retained in the external preparation
record. Documentation changes require a fresh export and full rerun before that
snapshot is approved. No earlier candidate's results substitute for final bytes.

Fixture repairs resolve virtualenv interpreter aliases before sandbox execution
and separate scanner/readiness setup budgets from the deadline behavior under
test. Direct APP 350ms deadline checks remain in place. A dedicated VM resolver
repair enabled Docker provisioning DNS without changing internal/none runtime
networks. Timing-sensitive lifecycle checks also failed during preparation; their
failures were retained, and complete serial validation passed with the original
process-exit and cleanup assertions. Run the gates without competing validation
jobs on the same machine.

## Full native acceptance gate (blocked)

The commands below retain the native macOS ARM64 and Linux ARM64 gate.
Record unsupported managed dispatch as a blocker, not a pass or an optional
skip. Collect [supported-host evidence](#managed-dispatch-platforms) separately.

For candidate rehearsals, use matching CLI and admin builds from the exact
#128 revision and label the evidence as development-only. For release acceptance,
first review a published runtime with managed HTTPS and update the version
checks and provenance together. Do not substitute official v0.2.0.

Use identical exported source bytes on both platforms and independently verified
platform-specific runtime release artifacts. Unset inherited `PYTHONPATH` before
installing `tests/requirements.txt` in an isolated Python 3.11 environment.
Provide native Go, a C compiler for `go test -race`, `gh`, Docker, platform
sandbox support and the pinned [static tools](ci.md).
Linux namespace-peer fixtures require controller `setns` privileges. Use a
dedicated native test VM with a root-owned source/fixture tree and a privileged
test controller; do not grant capabilities to an operator's Python installation
or weaken the runtime sandbox. This is a fixture prerequisite, not a plugin
deployment requirement.

On macOS, use a fixture directory outside `/private/tmp`. Place the source
export where the Docker daemon can read it; the Tika fixture bind-mounts files
from the export.
Set `EXPORT` to the reviewed export, `TRANSIST_BIN` and `TRANSIST_ADMIN_BIN` to
verified absolute executable paths, and `FIXTURE_BASE` to a fresh existing native
filesystem directory outside the export and runtime installation. The current
installed harness checks `0.2.0`, which the candidate also reports. Record
the source revision and binary hashes separately.
Put the directory containing those same binaries first on `PATH` when running
the Tika/Qdrant validator. The catalog install runner also needs a native `go`
on `PATH` that works with an isolated `HOME`.

From the exported repository root, run each command separately, retaining its
exit code and redacted stdout/stderr outside the snapshot:

```sh
python3 -B scripts/check_static.py
python3 -B scripts/check_demo_network.py --transist "$TRANSIST_BIN" --strict
python3 -B -m unittest discover -s tests -p 'test_*.py'
python3 -B scripts/check_plugins.py
python3 -B scripts/check_public_snapshot.py --list
python3 -B scripts/check_installed.py \
  --transist-bin "$TRANSIST_BIN" \
  --admin-bin "$TRANSIST_ADMIN_BIN" \
  --fixture-base "$FIXTURE_BASE"
gitleaks dir --redact --no-banner "$EXPORT"
```

Require offline coverage for all 17 public packages and every registered
installed runner, with zero required-suite skips or zero-test substitutes. Use
`scripts/check_installed.py --list` with the same binary and fixture arguments
to record the runner inventory. The `runtime-compatibility` runner checks
installation, selected bytes and authored demos; it does not dispatch providers.
Run additional
deterministic suites outside the runners, including the
[Tika/Qdrant fixture](../tests/services/tika_qdrant/README.md), using their
documented entrypoints. Missing prerequisites and command failures block the gate.
Run the host fixture units with `-p test_fixture.py`. The service validator also
runs `test_tika_fixture.py` inside its locked network-none container: those tests
require root-only certificate ownership changes and model-provider dependencies,
not an operator's host Python environment.
From `plugins/ollama.cli/`, also run `go test ./...`, `go test -race ./...` and
`go vet ./...`: the Python offline runner's smoke does not replace native Go tests.
Required checks use deterministic provider fixtures; authenticated live-provider
checks are excluded and need no credentials. [CI](ci.md) runs a focused subset.

## Evidence required before changing status

Record exact source/export inventory and executable-mode identities, release
artifact and binary hashes, OS/tool versions, commands, exit codes, coverage,
skips, limitations and independent scanner findings. Require zero unresolved
secret findings and unchanged tested source bytes. After any source or docs
change, regenerate the export and repeat the complete gate on both platforms.
Validate the final committed snapshot again before recording full acceptance.

Fixture signing/trust checks are separate from publisher signing. Publication is
unsigned source-only; no signed payloads, operational trust or live-provider
acceptance are claimed. See [publication](publication.md).

## Development archive

The [original publication record](history/validation.md),
[compatibility record](history/compatibility.md) and
[Step 12 record](history/revised-workflow-authoring-step-12.md) preserve their
original results and provenance. Package-local validation records labelled
historical likewise remain development evidence, not public v0.1.0 acceptance.
