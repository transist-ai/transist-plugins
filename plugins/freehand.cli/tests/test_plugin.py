"""Run actual APP conversations and child processes without a live provider."""

import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator

from fake_freehand import KEY

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE.parents[1] / "tests"))
from support import app_invoke_request  # noqa: E402


class FreehandTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        for name in ("home", "freehand", "bin", "workspace", "managed"):
            (self.root / name).mkdir()
        target = self.root / "bin" / "freehand"
        shutil.copyfile(Path(__file__).with_name("fake_freehand.py"), target)
        target.chmod(0o755)
        self.env = {
            "PATH": f"{self.root / 'bin'}:{Path(sys.executable).parent}:{os.defpath}",
            "HOME": str(self.root / "home"),
            "FREEHAND_HOME": str(self.root / "freehand"),
            "TMPDIR": str(self.root),
            "FREEHAND_API_KEY": KEY,
            "OTHER_PROVIDER_KEY": "must-not-be-forwarded",
        }

    def wire(self, **payload: object) -> str:
        """Build a handshake and invoke with distinct workspace and staging paths."""
        request = app_invoke_request(
            "exec_task",
            {"prompt": "Check this café task.", "model": "test", **payload},
            self.root,
        )
        request["paths"]["workspace_dir"] = str(self.root / "workspace")
        if payload.get("model", "").startswith("managed-"):
            request["policy"]["network"] = dict(
                source="step",
                mode="managed",
                allow_hosts=["api.openai.com"],
                allow_ports=[443],
                tls_required=True,
            )
        handshake = {"type": "app.handshake.request.v1", "protocol_version": "app.v1"}
        return "\n".join(map(json.dumps, (handshake, request))) + "\n"

    def invoke(self, **payload: object) -> tuple[list[dict], dict]:
        """Run the plugin executable, checking stdout and stderr confidentiality."""
        result = subprocess.run(
            [sys.executable, str(PACKAGE / "plugin.py")],
            env=self.env,
            input=self.wire(**payload),
            text=True,
            capture_output=True,
            check=True,
            timeout=5,
        )
        self.assertEqual(result.stderr, "")
        self.assertNotIn(KEY, result.stdout)
        frames = [json.loads(line) for line in result.stdout.splitlines()]
        return frames, frames[-1]

    def test_managed_proxy(self) -> None:
        """Forward only for managed calls and reject reflected credentials."""
        proxy = "http://transist:" + "a" * 64 + "@127.0.0.1:1234"
        self.env.update(HTTPS_PROXY=proxy, https_proxy=proxy, NO_PROXY="*")
        self.assertEqual(self.invoke()[1]["status"], "success")
        self.assertEqual(self.invoke(model="managed-ok")[1]["status"], "success")
        frames, result = self.invoke(model="managed-reflect")
        self.assertEqual(result["status"], "failed")
        self.assertNotIn("a" * 64, json.dumps(frames))

    def test_compact_result_and_managed_file_io(self) -> None:
        context = self.root / "managed" / "draft"
        context.write_text("This is managed context.", encoding="utf-8")
        answer = self.root / "managed" / "answer"
        frames, result = self.invoke(
            model="bound-io", context_files=[str(context)], response_file=str(answer)
        )
        self.assertEqual(
            frames[0]["plugin"], {"id": "freehand.cli", "version": "0.1.2"}
        )
        self.assertEqual(frames[1]["type"], "app.invoke.progress.v1")
        self.assertEqual(result["status"], "success")
        schema = json.loads(
            (PACKAGE / "schemas/exec_task.output.schema.json").read_text()
        )
        Draft202012Validator(schema).validate(result["output"])
        self.assertEqual(result["output"]["response"], "Complete answer café\n")
        self.assertEqual(answer.read_text(), "Complete answer café\n")
        self.assertEqual(result["usage"]["total_tokens"], 13)
        self.assertEqual(
            json.loads(result["artifact_hints"][0]["contents"]), result["usage"]
        )
        self.assertEqual(
            json.loads(result["evidence_hints"][0]["contents"])["cli_version"], "0.1.3"
        )
        self.assertNotIn("extra tool output", json.dumps(frames))
        self.assertNotIn(str(self.root), json.dumps(frames))

    def test_skills_and_gate_feedback(self) -> None:
        _, result = self.invoke(
            model="composed",
            skills_rendered="Use the supplied skill.",
            gate_decision={
                "schema": "transist.gate_decision.v1",
                "run_id": "run",
                "step_id": "review",
                "gate_id": "gate",
                "decision": "request_changes",
                "decided_at_ms": 1,
                "reason": "Fix the example.",
            },
        )
        self.assertEqual(result["status"], "success")

    def test_invalid_input_never_launches(self) -> None:
        link = self.root / "workspace" / "link"
        link.symlink_to(self.root / "home")
        cases = (
            {"context_files": ["link"]},
            {"response_file": "run://../outside"},
            {"prompt": "é" * 50000},
            {"model": "--help"},
            {"provider": "openai-chat", "api_base": "http://remote.example/v1"},
        )
        for payload in cases:
            with self.subTest(field=next(iter(payload))):
                _, result = self.invoke(**payload)
                self.assertEqual(result["error"]["code"], "validation_error")
                self.assertFalse((self.root / "freehand" / "config.json").exists())

    def test_failed_calls_publish_no_answer_or_usage(self) -> None:
        answer = self.root / "managed" / "answer"
        for model, error in (
            ("nonzero", "tool_execution_error"),
            ("no-result", "protocol_error"),
            ("overflow", "protocol_error"),
            ("reflect-key", "tool_execution_error"),
            ("wait", "timeout_error"),
        ):
            with self.subTest(model=model):
                _, result = self.invoke(
                    model=model, timeout_ms=300, response_file=str(answer)
                )
                self.assertEqual(result["error"]["code"], error)
                self.assertEqual(result["output"], {})
                self.assertNotIn("usage", result)
                self.assertFalse(answer.exists())

    def test_failed_calls_report_only_known_reasons(self) -> None:
        for model, suffix in (
            ("missing-model", ": the provider could not find the model or endpoint"),
            ("rate-limited", ": the provider rate-limited the request"),
            ("usage-limit", ": usage limit reached"),
            ("nonzero", ""),
        ):
            with self.subTest(model=model):
                _, result = self.invoke(model=model)
                self.assertEqual(result["error"]["code"], "tool_execution_error")
                self.assertEqual(
                    result["error"]["message"], f"Freehand exited with status 1{suffix}"
                )
                self.assertEqual(result["output"], {})

    def test_sigterm_while_running(self) -> None:
        with subprocess.Popen(
            [sys.executable, str(PACKAGE / "plugin.py")],
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        ) as process:
            try:
                process.stdin.write(self.wire(model="wait").encode())
                process.stdin.flush()
                # The progress event confirms the child started before cancellation.
                self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                self.assertIn(b"handshake.response", process.stdout.readline())
                self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                self.assertIn(b"invoke.progress", process.stdout.readline())
                process.send_signal(signal.SIGTERM)
                stdout, stderr = process.communicate(timeout=5)
                self.assertEqual(stderr, b"")
                self.assertEqual(json.loads(stdout)["error"]["code"], "cancelled")
            finally:
                if process.poll() is None:
                    process.kill()
