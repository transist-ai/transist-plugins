# Catalog CI

CI targets unreleased runtime #128 at `cc127a654747e5091766f3781ecdb2177af8756b`.
Published v0.2.0 and #117 cannot explain the managed demos.
[Full adoption is blocked](validation.md#managed-dispatch-platforms).
Managed dispatch supports only Apple Silicon macOS and Linux x86-64
(GNU or Alpine musl). Linux ARM64 is unsupported for managed dispatch.
The historical ARM64 gate and the ARM64-only Tika image do not test that Linux backend.

[Plugin checks](../.github/workflows/plugin-ci.yml) runs on pull requests and
pushes to `main`. Two Ubuntu 24.04 jobs run in parallel. New runs cancel
superseded runs for the same PR or branch. Actions are SHA-pinned, checkout does
not persist credentials, and the token grants only `contents: read`.

## Static checks (5 minutes)

| Check | Scope |
| --- | --- |
| Canonical source structure | `plugins/<id>/`, required source files/tests, manifest identity and adapter/action/entrypoint consistency |
| Payload and schemas | Explicit contained `package.files`, Draft 2020-12 action schemas and selected local references; see [authoring](authoring.md) |
| YAML/JSON syntax | Git-listed public YAML and JSON documents, including duplicate-key rejection |
| Demo network declarations | `python3 -B scripts/check_demo_network.py --source-only --strict` checks the [#128 candidate](validation.md#offline-network-gate-for-runtime-128) and managed helper parity without a runtime |
| Python formatting/lint | Black 25.1.0 and flake8 7.2.0 on every Git-listed Python file, including tooling and tests |
| Go formatting | `gofmt -l` using Go 1.22.12; no compilation, vet or tests |
| Workflow lint | actionlint 1.7.12; optional host-discovered ShellCheck/Pyflakes checks are disabled for consistent results |
| Secrets | Gitleaks 8.30.0 with redacted findings, scanning current source bytes only |

Python dependencies are declared in `tests/requirements.txt`. CI downloads
prebuilt actionlint and Gitleaks releases and verifies their SHA-256 digests
before extraction. It does not compile either tool or use an organization-only
licensed action.

`scripts/check_static.py` enumerates tracked and nonignored new files through
Git. The scanner receives a short-lived copy of that inventory, with no Git
internals, ignored private material, tool installs or caches. This is not the
publication exporter and performs no staging, history copying or signing.
Scanner input is removed even if the scan fails. Findings and tool failures
fail the job. The explicit `scripts/gitleaks.toml` uses the pinned scanner's
default rules; inherited Gitleaks configuration, fingerprint ignores and inline
allow comments cannot suppress findings. There are no fixture exceptions.

## Managed HTTPS candidate (30 minutes)

The second job checks out the catalog and runtime in separate directories.
It verifies the runtime commit and compares the seven vendored schemas with
the candidate byte for byte. It checks CI boundaries, package pins, step
policies, helper parity and rejection of incorrect tunnel pairs.

The transport tests build a local Go peer and launch plugin processes with
synthetic credentials. They exercise successful and rejected CONNECT/TLS
exchanges. The job builds only the pinned CLI with Rust 1.88.0 and `Cargo.lock`.
It runs `workflows explain` for all 17 demos, including the restricted
[HTTP example](../plugins/http/workflow.yaml) for `httpbin.org:443`.
The strict gate fails on a missing restriction or unexpected destination.

## Run locally

Use Python 3.11, Go 1.22.12, actionlint 1.7.12 and Gitleaks 8.30.0 on `PATH`.
Install Python development dependencies in an isolated environment:

```sh
python3 -m pip install -r tests/requirements.txt
python3 -B scripts/check_demo_network.py --source-only --strict
python3 -B scripts/check_static.py
```

For the candidate job, set `RUNTIME` to an absolute path to a clean checkout
of [the pinned runtime](https://github.com/transist-ai/transist/tree/cc127a654747e5091766f3781ecdb2177af8756b)
outside the catalog. From the catalog root, use Bash with Rust 1.88.0 installed:

```bash
set -euo pipefail
test "$(git -C "$RUNTIME" rev-parse HEAD)" = cc127a654747e5091766f3781ecdb2177af8756b
test -z "$(git -C "$RUNTIME" status --porcelain)"
for schema in tests/contracts/{app,runtime,tep}/*.schema.json; do
  cmp "$schema" "$RUNTIME/schemas/${schema#tests/contracts/}"
done
python3 -B tests/test_static_checks.py
python3 -B tests/test_public_release.py
python3 -B tests/test_demo_network.py
python3 -B tests/test_managed_connect.py
(cd "$RUNTIME" && cargo +1.88.0 build --locked -p transist-cli --bin transist)
export TRANSIST_BIN="$RUNTIME/target/debug/transist"
python3 -B scripts/check_demo_network.py --transist "$TRANSIST_BIN" --strict
```

The structure-only check is `python3 -B scripts/check_plugin_structure.py`.
Obtain native tool binaries from the pinned
[actionlint release](https://github.com/rhysd/actionlint/releases/tag/v1.7.12) and
[Gitleaks release](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.0),
verifying the published checksums. CI's Linux archive digests are embedded in
the workflow; other platforms have their own release checksums.

## Boundary

CI does not run installed workflows, install sandbox support, use real
provider credentials or export publication snapshots. Synthetic transport
and offline explanations do not prove sandbox enforcement or client readiness.
At `70aafeb`, the [runtime GNU job](https://github.com/transist-ai/transist/actions/runs/52285818627/job/161699252170)
failed when Bubblewrap could not mount `/proc`. The follow-up `cc127a6`
changes only runtime CI. Require green [#128 assurance checks](https://github.com/transist-ai/transist/pull/128/checks)
on that exact head. Catalog CI cannot provide this evidence.
See [client limits](compatibility.md#cli-limits), including the incompatible
Cursor build. Run relevant behavioral checks explicitly using
[Contributing](../CONTRIBUTING.md) and each package's guide.

The secrets scan does not inspect Git history. Continue to scan intended history
and approved exports separately for [publication](publication.md). The bespoke
privacy/link publication gate remains a local publication tool.
