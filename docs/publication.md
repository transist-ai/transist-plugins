# Source catalog maintenance

This repository publishes reviewed, unsigned plugin source on `main`. It does
not publish repository-wide GitHub Releases or create new catalog version tags.
Existing tags are historical references. Use a commit SHA to select exact source.
No publisher-signed bundles or trust roots are supplied.

This checkout targets [unreleased runtime #128](compatibility.md#managed-https-candidate-128).
The candidate CI job does not establish release acceptance.

Plugins and demos follow the independent
[version policy](authoring.md#plugin-version-policy). Leave unchanged plugins at
their existing versions. Never replace selected package bytes under a published
version. Preserve prior bundles and homes for recovery.

## Review and validation

1. Review the inventory, package versions, README, compatibility, support and
   security documents. Confirm advertised contact and reporting channels work.
2. Review Apache-2.0 LICENSE/NOTICE, contributor rights and third-party
   provenance. Vendored `tests/contracts/` schemas retain MPL-2.0 and their
   [provenance](../tests/contracts/README.md). Preserve upstream legal credits.
   DCO and automated checks do not prove rights or ownership.
3. Run focused checks for the change. See [validation](validation.md) for the
   complete native macOS and Linux acceptance gate and its current status.
4. For full acceptance, list and export the approved inventory to a new absent
   directory outside the source:

   ```sh
   python3 -B scripts/check_public_snapshot.py --list
   python3 -B scripts/export_public_snapshot.py --destination "$EXPORT" --init-git
   ```

5. Review the export inventory, contents, modes and digest. Verify parity and
   run the complete documented gate against the exact export on both platforms.
   Include all 17 offline packages, every installed runner and the additional
   deterministic service suites. Run an independent Gitleaks scan of the
   export. Keep evidence outside it.
6. Record source and dependency commit SHAs, runtime artifact and binary hashes,
   commands, platform results, skips and limitations. A failed or skipped required
   check blocks full acceptance. Re-export and repeat after any source change.

Do not include Git history, private keys, credentials, caches, ignored local
material or compiled local binaries. Snapshot checks do not prove rights or
absence of all secrets. Scan any intended history separately. Catalog CI does not
replace export review, behavioral validation or native acceptance. Historical
evidence does not validate later source bytes. Live provider checks are excluded.
