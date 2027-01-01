#!/usr/bin/env python3
"""Exercise the installed Device plugin with disposable SQLite workspaces."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE.parents[1] / "tests"))
from installed_fixture import (  # noqa: E402
    TERMINAL,
    disposable_directory,
    runtime_binary,
    settle_runs,
)


def run(root: Path) -> None:
    """Check schemas, sandbox writes, repeat restarts and retained evidence."""
    home, operator = root / "home", root / "operator"
    operator.mkdir()
    env = {"HOME": str(operator), "TMPDIR": str(root), "PATH": os.environ["PATH"]}
    transist = runtime_binary()

    def cli(*args: str, expected: int = 0) -> str:
        completed = subprocess.run(
            [transist, "--home", str(home), *args, "--format", "json"],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert completed.returncode == expected, (
            args,
            completed.stdout,
            completed.stderr,
        )
        return completed.stdout

    def demo(*args: str) -> None:
        subprocess.run(
            [sys.executable, "-B", str(PACKAGE / "demo.py"), *args],
            cwd=root,
            env=env,
            check=True,
            timeout=30,
        )

    def recipe(name: str, access: str, *steps: tuple[str, str, dict]) -> Path:
        path = root / f"{name}.yaml"
        path.write_text(
            json.dumps(
                {
                    "schema": "transist.flow.v1",
                    "id": name,
                    "version": "0.1.0",
                    "plugins": {"device": "0.1.0"},
                    "inputs": {"repo_path": {"type": "string", "required": True}},
                    "workspace": {"path": "{{inputs.repo_path}}", "access": access},
                    "steps": [
                        {
                            "id": step,
                            "uses": f"process:device/{action}",
                            "network": {"mode": "none"},
                            "with": payload,
                        }
                        for step, action, payload in steps
                    ],
                }
            ),
            encoding="utf-8",
        )
        return path

    def install(path: Path) -> str:
        cli("workflows", "check", "--path", str(path))
        # Apply the local source installation plan in the disposable home.
        cli("workflows", "install", "--path", str(path), "--approve")
        return f"{path.stem}@0.1.0"

    def workflow(ref: str, name: str, workspace: Path, status: str) -> dict:
        binding = ("--input", f"repo_path={workspace}")
        readiness = json.loads(cli("workflows", "check", ref, "--live", *binding))
        assert readiness["status"] == "ready", readiness
        cli("workflows", "run", ref, "--run-ref", name, *binding)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            report = json.loads(cli("runs", "show", name))
            if report["status"] in TERMINAL:
                assert report["status"] == status, report
                return report
            time.sleep(0.05)
        raise AssertionError(f"{name} did not finish in 30 seconds")

    def result(report: dict, step: str) -> dict:
        record = report["steps"][step]["last_result"]
        assert record["execution"] == 1, record
        return record

    def assert_failure(report: dict, step: str, message: str) -> None:
        record = result(report, step)
        assert record["status"] == "failed", record
        assert record["error"] == {
            "code": "tool_execution_error",
            "class": "tool",
            "message": message,
            "retryability": "operator",
        }, record

    cli("home", "init", "--mode", "standalone")
    installed = json.loads(
        cli("plugins", "install", "--path", str(PACKAGE / "plugin.yaml"))
    )
    assert (installed["id"], installed["version"]) == ("device", "0.1.0"), installed
    installed_dir = Path(installed["dir"])
    assert not (installed_dir / "demo.py").exists()
    assert not (installed_dir / "tests").exists()
    assert "device" in cli("plugins", "list")
    assert "restart_service" in cli("plugins", "inspect", "device")

    cli("workflows", "check", "--path", str(PACKAGE / "workflow.yaml"))
    cli(
        "workflows",
        "install",
        "--path",
        str(PACKAGE / "workflow.yaml"),
        "--approve",
    )
    service = {"service": "synchronization"}
    restart_step = ("restart", "restart_service", service)
    denied_ref = install(recipe("fixture_denied", "read_only", restart_step))
    restart_ref = install(
        recipe(
            "fixture_restart",
            "full",
            restart_step,
            ("repeat", "restart_service", service),
        )
    )
    read_ref = install(
        recipe(
            "fixture_read",
            "read_only",
            ("diagnose", "diagnose", {}),
            ("report", "report", {}),
        )
    )
    verify_ref = install(
        recipe("fixture_verify", "read_only", ("verify", "verify_health", {}))
    )

    missing, healthy, failed, probe_down = (
        root / name for name in ("missing", "healthy", "failed", "probe-down")
    )
    missing.mkdir()
    for path in (healthy, failed, probe_down):
        demo("create", str(path), path.name)

    try:
        for name, action, payload in (
            ("extra", "health", {"path": "outside"}),
            ("wrong_service", "restart_service", {"service": "wrong"}),
            ("missing_service", "restart_service", {}),
        ):
            path = recipe(f"invalid_{name}", "read_only", ("invalid", action, payload))
            checked = json.loads(
                cli(
                    "workflows",
                    "check",
                    "--path",
                    str(path),
                    "--input",
                    f"repo_path={healthy}",
                    expected=1,
                )
            )
            assert any(
                check["code"] == "input_schema" and check["status"] == "failed"
                for check in checked["checks"]
            ), checked
        print("PASS installed input schemas reject extra, wrong and missing fields")

        ref = "device_demo@0.1.0"
        baseline = (healthy / "device.sqlite3").read_bytes()
        observed = workflow(ref, "device-healthy", healthy, "success")
        assert result(observed, "health")["output"] == {
            "device_id": "device-001",
            "service_state": "running",
            "probe_available": True,
            "restart_count": 0,
            "healthy": True,
        }
        assert (healthy / "device.sqlite3").read_bytes() == baseline
        absent = workflow(ref, "device-missing", missing, "failed")
        assert_failure(absent, "health", "Cannot access valid device state.")
        assert not list(missing.iterdir())
        print("PASS installed read-only health and missing state without DB creation")

        baseline = (failed / "device.sqlite3").read_bytes()
        denied = workflow(denied_ref, "device-denied", failed, "failed")
        assert_failure(denied, "restart", "Cannot access valid device state.")
        assert (failed / "device.sqlite3").read_bytes() == baseline
        print("PASS installed restart denied by read-only workspace")

        initial = workflow(read_ref, "device-before-restart", probe_down, "success")
        assert result(initial, "diagnose")["output"] == {"fault": "service_failed"}
        failed_service = workflow(verify_ref, "device-failed-service", failed, "failed")
        assert_failure(failed_service, "verify", "The simulated service has failed.")
        restarted = workflow(restart_ref, "device-restart", probe_down, "success")
        assert result(restarted, "restart")["output"] == {
            "changed": True,
            "restart_count": 1,
        }
        assert result(restarted, "repeat")["output"] == {
            "changed": False,
            "restart_count": 1,
        }
        print("PASS installed diagnosis priority, verification and duplicate restart")

        down = workflow(verify_ref, "device-probe-down", probe_down, "failed")
        assert_failure(down, "verify", "The simulated probe is unavailable.")
        report = workflow(read_ref, "device-report", probe_down, "success")
        assert result(report, "diagnose")["output"] == {"fault": "probe_unavailable"}
        reported = result(report, "report")
        assert reported["output"] == {
            "device_id": "device-001",
            "service_state": "running",
            "probe_available": False,
            "restart_count": 1,
            "healthy": False,
        }
        (evidence,) = [
            item
            for item in reported["evidence"]
            if Path(item["path"]).name == "000_device-report.json"
        ]
        evidence_path = Path(evidence["path"])
        assert evidence_path.is_relative_to(home / "runs" / "run_device-report")
        retained = evidence_path.read_bytes()
        assert evidence["bytes"] == len(retained)
        assert evidence["sha256"] == hashlib.sha256(retained).hexdigest()
        assert json.loads(retained.decode("utf-8")) == reported["output"]

        demo("restore-probe", str(probe_down))
        verified = workflow(verify_ref, "device-verified", probe_down, "success")
        assert result(verified, "verify")["output"] == {"healthy": True}
        restored = workflow(read_ref, "device-restored", probe_down, "success")
        assert result(restored, "diagnose")["output"] == {"fault": "none"}
        assert result(restored, "report")["output"]["restart_count"] == 1
        assert evidence_path.read_bytes() == retained
        print("PASS installed failed probe, probe restore and retained UTF-8 evidence")
        (lock,) = observed["asset_locks"]
        print(f"device plugin_dir_sha256={lock['sha256']}")
    finally:
        settle_runs(home, cli)


if __name__ == "__main__":
    with disposable_directory("device-e2e-") as directory:
        run(Path(directory))
    print("device installed workflows passed")
