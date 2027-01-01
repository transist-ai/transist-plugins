"""Offline regressions for the catalog's Transist v0.3.0 network gate."""

import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_demo_network as gate  # noqa: E402


class DemoNetworkTests(unittest.TestCase):
    """Keep accepted debt exact and fail closed on ambiguous results."""

    def test_inheritance_and_overrides(self) -> None:
        """Only effective process and MCP allowlists are unsupported."""
        allow = {"mode": "allowlist"}
        errors = gate._unsupported(
            allow,
            [
                ("local", "process:a/read", {"mode": "none"}),
                ("tool", "mcp:b/read", None),
                ("remote", "http:c/read", None),
            ],
        )
        self.assertEqual(len(errors), 1)
        self.assertIn("flow.steps[1] 'tool' adapter 'mcp'", errors[0])
        self.assertEqual(
            len(gate._unsupported({"mode": "none"}, [("ask", "process:a/run", allow)])),
            1,
        )

    def test_policy_drift(self) -> None:
        """Dropping restrictions or widening a known failure must fail."""
        path = gate.ROOT / "plugins/anthropic/workflow.yaml"
        for policy in (None, {"mode": "any"}, {"mode": "allowlist"}):
            flow = gate.read_document(path)
            flow["steps"][0]["network"] = policy
            with mock.patch.object(gate, "read_document", return_value=flow):
                with self.assertRaises(ValueError):
                    gate._source(path, "anthropic")

    def test_unreviewed_invocations(self) -> None:
        """Do not ignore cleanup, modules or conditional paths in static CI."""
        path = gate.ROOT / "plugins/shell/workflow.yaml"
        invoke = {
            "id": "extra",
            "uses": "process:shell/exec",
            "network": {"mode": "any"},
        }
        for field, value in (
            ("cleanup", [{"when": ["failed"], "steps": [invoke]}]),
            ("modules", {"extra": "modules/extra.yaml"}),
            ("if", {"guard": "true", "then": [invoke]}),
        ):
            flow = gate.read_document(path)
            target = flow["steps"][0] if field == "if" else flow
            target[field] = value
            with self.subTest(field=field), mock.patch.object(
                gate, "read_document", return_value=flow
            ):
                with self.assertRaisesRegex(ValueError, "flat baseline"):
                    gate._source(path, "shell")

    def test_local_demos(self) -> None:
        """Local examples deny outbound traffic and retain existing plugin pins."""
        for name, pin in (
            ("shell", "0.1.0"),
            ("git.cli", "0.2.1"),
            ("device", "0.1.0"),
        ):
            path = gate.ROOT / "plugins" / name / "workflow.yaml"
            flow = gate.read_document(path)
            self.assertEqual(flow["version"], "0.1.1" if name == "shell" else pin)
            self.assertEqual(flow["plugins"], {name: pin})
            self.assertEqual(flow.pop("network"), {"mode": "none"})
            with mock.patch.object(gate, "read_document", return_value=flow):
                with self.assertRaises(ValueError):
                    gate._source(path, name)

    def test_exact_rejection(self) -> None:
        """Reject success, partial errors, extra errors and unrelated exits."""
        path = gate.ROOT / "plugins/openspec/workflow.yaml"
        self.assertEqual(gate._source(path, "openspec"), [])
        errors = gate._unsupported(
            {"mode": "allowlist"},
            [(name, action, None) for name, action, _ in gate.DEMOS["openspec"][1]],
        )
        self.assertEqual(len(errors), 2)
        stderr = (
            "Error: command dispatch failed\nCaused by:\n"
            f"  2 workflow validation error(s):\n  1. {errors[0]}\n  2. {errors[1]}\n"
        )
        for code, text in (
            (0, ""),
            (1, stderr.split("  2.")[0]),
            (1, stderr + "another failure\n"),
            (1, stderr.replace("verify", "other")),
            (2, stderr),
        ):
            with self.assertRaises(ValueError):
                gate._verify(
                    subprocess.CompletedProcess([], code, "", text),
                    path,
                    "openspec",
                    errors,
                )

    def test_empty_success_is_not_evidence(self) -> None:
        """A zero exit needs a valid explanation."""
        with self.assertRaises(ValueError):
            gate._verify(
                subprocess.CompletedProcess([], 0, "", ""), Path(), "shell", []
            )

    def test_managed_pair_drift(self) -> None:
        """A correct source digest cannot excuse missing or extra tunnel grants."""
        path = gate.ROOT / "plugins/http/workflow.yaml"
        step = gate.read_document(path)["steps"][0]
        bound = {
            "workflow_network": None,
            "step_network": gate._normalized(step["network"]),
        }
        report = {
            "schema": "transist.workflow_explanation.v1",
            "assets": {
                "workflow.yaml": {
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest()
                }
            },
            "steps": {
                f"root/steps/{step['id']}": {
                    "action": step["uses"],
                    "authority_requests": {"bound": bound},
                }
            },
        }
        pair = {"host": "httpbin.org", "port": 443}
        for pairs in (
            [],
            [pair, pair],
            [dict(pair, port=80)],
            [dict(pair, host="other.test")],
        ):
            bound["managed_pairs"] = pairs
            with self.assertRaisesRegex(ValueError, "bound network policy"):
                gate._verify(
                    subprocess.CompletedProcess([], 0, json.dumps(report), ""),
                    path,
                    "http",
                    [],
                )

    def test_home_write(self) -> None:
        """Detect creation of the absent home and remove the temporary root."""
        with mock.patch.object(subprocess, "run") as run:

            def write_home(command: list, **kwargs: object) -> None:
                """Simulate an unexpected home write during explain."""
                home = command[command.index("--home") + 1]
                self.assertFalse(home.exists())
                self.assertEqual(command[1:3], ["workflows", "explain"])
                home.mkdir()

            run.side_effect = write_home
            with self.assertRaisesRegex(ValueError, "created its home"):
                gate._explain(Path("/binary"), Path("workflow.yaml"), "shell", [])
            self.assertFalse(run.call_args.kwargs["cwd"].exists())

    def test_previous_cli_cannot_supply_release_evidence(self) -> None:
        """Reject the old CLI before asking it to explain any workflow."""
        with mock.patch.object(sys, "argv", ["gate", "--transist", sys.executable]):
            with mock.patch.object(
                subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 0, "transist 0.2.0\n", ""),
            ) as run, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as result:
                    gate.main()
                self.assertEqual(result.exception.code, 2)
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0][-1], "--version")

    def test_catalog_gate(self) -> None:
        """Require complete inventory and zero unrestricted or blocked demos."""
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
            io.StringIO()
        ), mock.patch.object(sys, "argv", ["gate", "--source-only"]):
            self.assertEqual(gate.main(), 0)
            sys.argv.append("--strict")
            self.assertEqual(gate.main(), 0)
            self.assertFalse(gate.DEFAULTS or gate.BLOCKED)
            sys.argv.pop()
            with tempfile.TemporaryDirectory() as root:
                (Path(root) / "plugins").mkdir()
                with mock.patch.object(gate, "ROOT", Path(root)):
                    self.assertEqual(gate.main(), 1)


if __name__ == "__main__":
    unittest.main()
