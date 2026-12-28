"""Lock the public catalog and its active release instructions."""

from __future__ import annotations

from pathlib import Path
import re
import sys
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_plugin_structure  # noqa: E402
from check_public_snapshot import candidate_files  # noqa: E402

PACKAGES = frozenset(
    {
        "anthropic",
        "codex.cli",
        "cursor.cli",
        "freehand.cli",
        "git.cli",
        "git.mcp",
        "github.cli",
        "github.copilot.cli",
        "http",
        "jira.rest",
        "ollama.cli",
        "openai.compatible",
        "opencode.cli",
        "openspec",
        "shell",
        "text.http",
        "tika.http",
    }
)


class PublicReleaseTests(unittest.TestCase):
    """Reject missing packages, drifting pins and obsolete active instructions."""

    def test_exact_catalog_and_demo_pins(self) -> None:
        """Catalog releases are valid and demo pins match each local manifest."""
        paths = candidate_files(ROOT)
        manifests = [
            path
            for path in paths
            if len(path.parts) == 3
            and path.parts[0] == "plugins"
            and path.name == "plugin.yaml"
        ]
        self.assertEqual({path.parent.name for path in manifests}, PACKAGES)
        versions = {}
        for path in manifests:
            with self.subTest(path=str(path)):
                manifest = yaml.safe_load((ROOT / path).read_text())
                self.assertEqual(manifest["schema"], "transist.plugin.v1")
                self.assertEqual(manifest["id"], path.parent.name)
                self.assertTrue(
                    check_plugin_structure.is_release_version(manifest["version"])
                )
                versions[manifest["id"]] = manifest["version"]
        for path in paths:
            if path.parts[0] != "plugins" or path.suffix not in {".yaml", ".yml"}:
                continue
            document = yaml.safe_load((ROOT / path).read_text())
            if not isinstance(document, dict) or document.get("schema") not in {
                "transist.flow.v1",
                "transist.module.v1",
            }:
                continue
            with self.subTest(path=str(path)):
                self.assertTrue(
                    check_plugin_structure.is_release_version(document["version"])
                )
                for package, version in document.get("plugins", {}).items():
                    self.assertIn(package, PACKAGES)
                    self.assertTrue(check_plugin_structure.is_release_version(version))
                    self.assertEqual(version, versions[package])

    def test_candidate_contract(self) -> None:
        """Lock changed package pins and require explicit, step-only managed HTTPS."""
        for package, version in {
            "anthropic": "0.2.0",
            "openai.compatible": "0.2.0",
            "jira.rest": "0.2.0",
            "http": "0.2.0",
            "freehand.cli": "0.1.2",
            "git.cli": "0.2.1",
        }.items():
            flow = yaml.safe_load(
                (ROOT / "plugins" / package / "workflow.yaml").read_text()
            )
            self.assertEqual(flow["plugins"], {package: version})
        managed = set()
        for package in PACKAGES:
            path = ROOT / "plugins" / package / "workflow.yaml"
            flow = yaml.safe_load(path.read_text())
            for step in flow["steps"]:
                policy = step.get("network", flow.get("network", {}))
                self.assertIn(
                    policy.get("mode"), {"managed", "none", "loopback", "allowlist"}
                )
                if policy["mode"] != "managed":
                    continue
                managed.add(package)
                self.assertNotIn("network", flow)
                self.assertTrue(step["uses"].startswith("process:"))
                self.assertIs(policy["tls_required"], True)
                self.assertEqual(policy["allow_ports"], [443])
                self.assertEqual(policy.get("max_redirects", 0), 0)
                self.assertTrue(policy["allow_hosts"])
        self.assertEqual(
            managed,
            PACKAGES
            - {"shell", "git.cli", "git.mcp", "ollama.cli", "text.http", "tika.http"},
        )

    def test_active_documentation_uses_public_runtime(self) -> None:
        """Current reader entrypoints must not require the private development line."""
        paths = [
            "README.md",
            "CONTRIBUTING.md",
            "SECURITY.md",
            "docs/authoring.md",
            "docs/compatibility.md",
            "docs/validation.md",
            "docs/publication.md",
            "docs/ci.md",
            "tests/services/tika_qdrant/README.md",
            *(f"plugins/{package}/README.md" for package in sorted(PACKAGES)),
        ]
        for path in paths:
            with self.subTest(path=path):
                text = (ROOT / path).read_text()
                self.assertNotIn("transist-ai/transist.oss", text)
                self.assertIsNone(re.search(r"\b0\.12(?:\.0)?\b", text))
        compatibility = (ROOT / "docs/compatibility.md").read_text()
        self.assertIn("a7c0d1dcba272868eee38be1b116c2456b76826b", compatibility)
        self.assertIn("`transist 0.2.0` and `transist-admin 0.2.0`", compatibility)
        for path in (
            "README.md",
            "docs/validation.md",
            "docs/compatibility.md",
            "docs/ci.md",
            "docs/authoring.md",
        ):
            text = (ROOT / path).read_text()
            self.assertIn("cc127a654747e5091766f3781ecdb2177af8756b", text, path)
            self.assertIn("#128", text, path)
            self.assertIn("v0.2.0", text, path)
            if path in ("docs/validation.md", "docs/compatibility.md", "docs/ci.md"):
                self.assertIn("52285818627/job/161699252170", text, path)
                self.assertIn("`70aafeb`", text, path)
                self.assertIn(
                    "https://github.com/transist-ai/transist/pull/128/checks",
                    text,
                    path,
                )


if __name__ == "__main__":
    unittest.main()
