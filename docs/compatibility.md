# Compatibility

## Public runtime baseline

Target **Transist v0.2.0**. The reviewed source is commit
`c38db26a72b3451e7069c86752ad2e7028fe7d72`.
Use [verified platform-specific release artifacts](https://github.com/transist-ai/transist/blob/c38db26a72b3451e7069c86752ad2e7028fe7d72/docs/public/reference/release-artifact-verification.md).
The executables must report exactly `transist 0.2.0` and `transist-admin 0.2.0`.
A version string alone does not verify source identity or artifact integrity.
Do not substitute a sibling
development build when a release check fails.

Final acceptance is pending the published release and the native macOS and Linux
ARM64 gate. See [validation](validation.md) for commands and required evidence.

## Upgrade to v0.2.0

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

- [Plugin authoring](https://github.com/transist-ai/transist/blob/c38db26a72b3451e7069c86752ad2e7028fe7d72/docs/public/handbook/06-architecture-and-extension/03-plugin-authoring.md)
- [Plugin manifest](https://github.com/transist-ai/transist/blob/c38db26a72b3451e7069c86752ad2e7028fe7d72/docs/public/reference/plugin-manifest.md)
- [Workflow schema](https://github.com/transist-ai/transist/blob/c38db26a72b3451e7069c86752ad2e7028fe7d72/docs/public/reference/workflow-schema.md)

All 17 companion packages implement `transist.plugin.v1`.
Plugins and workflows [evolve independently](authoring.md#plugin-version-policy);
demo pins must match the respective local manifests. Runtime compatibility is a
separate tested baseline, not implied by matching version numbers. Seven vendored test
schemas match the reviewed commit byte-for-byte; [provenance](../tests/contracts/README.md)
records their paths and hashes. Schema equality is not installed acceptance.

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

The [runtime-bundled shell](https://github.com/transist-ai/transist/tree/c38db26a72b3451e7069c86752ad2e7028fe7d72/plugins/shell)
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
