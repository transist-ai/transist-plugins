# Microsoft Freehand CLI (`freehand.cli`)

The supplied demo requires [Transist v0.3.0 and reviewed grants](../../docs/compatibility.md#review-authority-before-use).

`exec_task` runs one headless [Freehand](https://github.com/microsoft/FreeHand)
task over Transist's process adapter. The wrapper uses Python's standard library
and Freehand's `-p - --json` interface. It does not add a system prompt, a tool
suite, an agent loop, or a copy of Freehand. Install `freehand-ai==0.1.3`
separately and make `freehand`, `python3` and `bash` available to the runtime.

## Use in a workflow

Pin `freehand.cli: 0.1.2` and invoke `process:freehand.cli/exec_task`. Start with
the [read-only demo](workflow.yaml), which requests network access to
`api.openai.com:443` only. Put the API key in the runtime's secret store as
`FREEHAND_API_KEY` and reference it with `with.secret_refs: [FREEHAND_API_KEY]`.
Allow process delivery to an external action in runtime policy. This action is
always `external`, including when the endpoint is on loopback; `--local-only`
does not dispatch it.

From a checkout, use a fresh standalone home for this unsigned source package:

```sh
transist home init --home "$DEMO_HOME" --mode standalone
transist plugins install --home "$DEMO_HOME" --path plugins/freehand.cli/plugin.yaml
transist plugins inspect --home "$DEMO_HOME" freehand.cli
# Set policy.profile: allowlist and enable process secret delivery.
transist workflows check --home "$DEMO_HOME" --path plugins/freehand.cli/workflow.yaml --inputs-file inputs.json --format json
# Review the source report. Missing grants can cause a nonzero exit.
transist workflows install --home "$DEMO_HOME" --path plugins/freehand.cli/workflow.yaml --approve
transist workflows check --home "$DEMO_HOME" freehand_cli_demo@0.1.2 --inputs-file inputs.json --format json
# If only grants are missing, use the policy source setup linked above.
transist workflows authorize --home "$DEMO_HOME" freehand_cli_demo@0.1.2 --inputs-file inputs.json --dry-run
# Review the grants and destination before applying interactively without --dry-run.
transist workflows check --home "$DEMO_HOME" freehand_cli_demo@0.1.2 --inputs-file inputs.json --live
```

`inputs.json` supplies `workspace` (a canonical absolute directory), `model`
(an ID available to your API key), and `prompt` (the task). Set up the secret
and resolve any policy findings before running. Authorize only the exact
missing authority reported by the check, then check again. Live readiness
checks binary prerequisites and the APP handshake, not model credentials or
network connectivity. The process adapter has no APP health endpoint.

| Input | Meaning |
| --- | --- |
| `prompt` / `prompt_file` | Use either workflow-level field. Transist reads the workflow-owned prompt file and injects its content as `prompt`; the plugin does not open that path. |
| `model` | Required Freehand model ID. |
| `provider` | `openai-responses` (default), `anthropic`, or `openai-chat`. Use a matching key and explicit workflow network policy. |
| `api_base` | Required only for `openai-chat`. Use an HTTPS base such as `https://gateway.example/v1`, or HTTP on literal loopback `127.0.0.1` or `::1`. No embedded credentials, query, or fragment. |
| `reasoning_effort` | Optional Freehand effort, subject to model support. |
| `context_files` | Up to 16 regular UTF-8 files, at most 64 KiB each. Added to the task in order. |
| `response_file` | Optional file for the exact final answer. The parent must exist. Prefer a managed document. |
| `timeout_ms` | Defaults to 600,000 ms and cannot exceed the runtime limit or one hour. |

Workflow `skills` injects rendered instructions. A runtime `request_changes`
gate decision adds the review reason to the task. Review metadata is not
authority or document content. To share the reviewed draft, bind it explicitly
as a managed `context_files` entry with `reviewed_by`. The full task, including
all appended sections, is limited to 96 KiB of UTF-8.

`context_files` and `response_file` accept workspace-relative paths, ordinary
absolute paths allowed by the runtime (including staged managed documents), or
`run://relative/path` in invocation-private staging. They reject parent traversal,
symlinks and other schemes. These fields cannot change the working directory.
`run://` scratch is removed after the invocation. Workspace files are mutable
and are not rolled back; for a cross-step handoff bind `response_file` to
`{$document: answer, access: write}` and a later `context_files` entry to
`{$document: answer, access: read}`.

## Output and lifecycle

The final structured `result` event supplies `response`, `model` and `provider`.
When Freehand exits with an error, the plugin reports the exit code and a fixed
reason for recognized failures. Raw error summaries and stderr are not saved.
The plugin never uses streamed narration as the answer. Provider events are
limited to 1 MiB each and the JSON-encoded answer to 768 KiB. An oversized or
missing answer fails the step. The plugin reports progress by event type, at
most once per second, with no tool output or message previews. It returns
canonical token usage and a `usage.json` artifact when Freehand reports counts.
The `freehand.json` evidence hint records the CLI version and event schema.

Transist controls the workspace, sandbox and process lifecycle. The demo
requires managed HTTPS to `api.openai.com:443`. A macOS probe of Freehand
0.1.3 OpenAI Responses confirmed CONNECT, Host, Basic and SNI. The fixture
rejected TLS and stopped the retrying child. Provider acceptance is unverified.

On cancellation or timeout the wrapper interrupts Freehand so it can stop its
active tool, then terminates the CLI if it does not exit. The wrapper starts a
fresh Freehand session per invocation; host login, project trust settings,
resume and raw transcripts are not part of this action.

## Environment

The wrapper forwards matching runtime `HTTPS_PROXY` and `https_proxy` secrets
only in managed mode. It excludes both from Freehand's tool shell and rejects
results that reflect the credentials. Other proxy settings and provider keys
are not forwarded.

| Variable | Source and policy |
| --- | --- |
| `PATH` | Required, inherited from the runtime and forwarded for Freehand and its tools. Allow only trusted tool directories. |
| `HOME` | Plugin-managed via `runtime://temp/home`; forwarded as a private home, never the operator's home. Allow runtime staging. |
| `FREEHAND_HOME` | Plugin-managed via `runtime://temp/freehand`; holds invocation-only Freehand state and config. Allow runtime staging. |
| `TMPDIR` | Runtime-managed; forwarded for the task file and child scratch. Allow runtime staging. |
| `PYTHONUTF8`, `PYTHONDONTWRITEBYTECODE` | Plugin-managed, set to `1` for the child for UTF-8 and to avoid bytecode writes. |
| `FREEHAND_API_KEY` | Required, no default. Runtime injects the declared secret; allow process delivery and redact it. Freehand's shell environment filter excludes it from regular tool inheritance. This filter is not isolation from hostile code running as the same user. |
| `FREEHAND_SESSION` | Managed by Freehand for its shell tools. Points at the invocation-only session. No operator setting or policy grant is needed. |

The package is unsigned source. Governed installation needs a reviewed signature
for the exact package bytes. The local gate-decision schema follows the Transist
runtime contract under MPL-2.0; see the repository `NOTICE`.

Offline tests use a fake CLI and no network or provider account:

```sh
env -u PYTHONPATH python3 -B -m unittest discover -s plugins/freehand.cli/tests
```

For the installed test with a fake CLI, run `scripts/check_installed.py` from
the repository root with `--package freehand.cli`, matching v0.3.0 CLI and admin
builds, and a disposable fixture base. It checks prompt-file injection,
managed-document handoff, usage, evidence and secret confinement.
