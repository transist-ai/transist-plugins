# Catalog CI

CI targets [Transist v0.3.0](https://github.com/transist-ai/transist/releases/tag/v0.3.0)
at `7e6ee5322efc0b383254d3408c98c4bda722d102`.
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
| Demo network declarations | `python3 -B scripts/check_demo_network.py --source-only --strict` checks the [network baseline](validation.md#offline-network-gate) and managed helper parity without a runtime |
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

## Transist v0.3.0 compatibility (30 minutes)

The second job checks out the catalog and runtime in separate directories.
It verifies the runtime commit and compares seven vendored schemas and two
shell helpers byte for byte. It checks provenance, CI boundaries, exact CLI
and admin version guards, package pins, step policies and tunnel pairs. It also
runs the Device simulator's unit tests.

The transport tests build a local Go peer and launch plugin processes with
synthetic credentials. They exercise successful and rejected CONNECT/TLS
exchanges. The job builds only the pinned CLI with Rust 1.88.0 and `Cargo.lock`.
It runs `workflows explain` for all 18 demos, including the restricted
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

For the compatibility job, set `RUNTIME` to an absolute path to a clean checkout
of [the pinned runtime](https://github.com/transist-ai/transist/tree/v0.3.0)
outside the catalog. Set `TRANSIST_BIN` to the [verified release CLI](compatibility.md#public-runtime-baseline).
From the catalog root, use Bash:

```bash
set -euo pipefail
unset PYTHONPATH
test "$(git -C "$RUNTIME" rev-parse HEAD)" = 7e6ee5322efc0b383254d3408c98c4bda722d102
test -z "$(git -C "$RUNTIME" status --porcelain)"
schemas=(tests/contracts/{app,runtime,tep}/*.schema.json)
test "${#schemas[@]}" -eq 7
for schema in "${schemas[@]}"; do
  cmp "$schema" "$RUNTIME/schemas/${schema#tests/contracts/}"
done
for helper in plugins/shell/{process_lifecycle,process_runner}.py; do
  cmp "$helper" "$RUNTIME/$helper"
done
python3 -B -m unittest discover -s plugins/device/tests
python3 -B tests/test_static_checks.py
python3 -B tests/test_public_release.py
python3 -B tests/test_document_contracts.py DocumentContractTests.test_finite_payload_and_vendored_provenance
python3 -B tests/test_process_runner.py HelperParityTests
python3 -B tests/test_installed_checker.py
python3 -B tests/services/tika_qdrant/test_fixture.py
python3 -B tests/test_demo_network.py
python3 -B tests/test_managed_connect.py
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
CI builds the CLI from pinned source. Full acceptance requires verified release
artifacts and [native sandbox evidence](validation.md#managed-dispatch-platforms).
See [client limits](compatibility.md#cli-limits), including the incompatible
Cursor build. Run relevant behavioral checks explicitly using
[Contributing](../CONTRIBUTING.md) and each package's guide.

The secrets scan does not inspect Git history. Continue to scan intended history
and approved exports separately for [publication](publication.md). The bespoke
privacy/link publication gate remains a local publication tool.
