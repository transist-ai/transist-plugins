#!/usr/bin/env python3
"""Install the exact plugin and run it with synthetic credentials and no network."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from fake_freehand import KEY

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE.parents[1] / "tests"))
from installed_fixture import (  # noqa: E402
    disposable_directory,
    runtime_binary,
    settle_runs,
)


def run(root: Path) -> None:
    """Assert readiness, document handoff, usage and secret confinement."""
    workspace, home = root / "workspace", root / "home"
    binary_dir = workspace / "bin"
    workspace.mkdir()
    binary_dir.mkdir()
    (root / "operator").mkdir()
    fake = binary_dir / "freehand"
    shutil.copyfile(Path(__file__).with_name("fake_freehand.py"), fake)
    fake.chmod(0o755)
    env = {
        "PATH": f"{binary_dir}:{os.environ['PATH']}",
        "HOME": str(root / "operator"),
        "TMPDIR": str(root),
        "FREEHAND_API_KEY": KEY,
    }
    transist = runtime_binary()

    def cli(*args: str) -> str:
        completed = subprocess.run(
            [transist, "--home", str(home), *args, "--format", "json"],
            cwd=workspace,
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
        )
        assert KEY not in completed.stdout + completed.stderr
        assert completed.returncode == 0, (args, completed.stdout, completed.stderr)
        return completed.stdout

    cli("home", "init", "--mode", "standalone")
    config = home / "config.yaml"
    text = config.read_text()
    assert "process: false" in text
    config.write_text(text.replace("process: false", "process: true"))
    cli("plugins", "install", "--path", str(PACKAGE / "plugin.yaml"))
    assert "freehand.cli" in cli("plugins", "list")
    assert "exec_task" in cli("plugins", "inspect", "freehand.cli")
    cli("workflows", "check", "--path", str(PACKAGE / "workflow.yaml"))
    flow = root / "fixture.yaml"
    (root / "task.md").write_text("Check this café task.\n", encoding="utf-8")
    flow.write_text(
        json.dumps(
            {
                "schema": "transist.flow.v1",
                "id": "freehand_fixture",
                "version": "0.1.0",
                "plugins": {"freehand.cli": "0.1.0"},
                "network": {"mode": "none"},
                "workspace": {"path": str(workspace), "access": "read_only"},
                "documents": {
                    "draft": {
                        "kind": "file",
                        "max_bytes": 128,
                        "initial": "This is managed context.",
                    },
                    "answer": {"kind": "file", "max_bytes": 128},
                },
                "steps": [
                    {
                        "id": "ask",
                        "uses": "process:freehand.cli/exec_task",
                        "prompt_file": "task.md",
                        "with": {
                            "model": "bound-io",
                            "secret_refs": ["FREEHAND_API_KEY"],
                            "context_files": [{"$document": "draft", "access": "read"}],
                            "response_file": {"$document": "answer", "access": "write"},
                        },
                    }
                ],
            }
        )
    )
    cli("workflows", "check", "--path", str(flow))
    cli("workflows", "install", "--path", str(flow), "--approve")
    ref = "freehand_fixture@0.1.0"
    readiness = json.loads(cli("workflows", "check", ref, "--live"))
    assert readiness["status"] == "ready", readiness
    try:
        cli("workflows", "run", ref, "--run-ref", "freehand_fixture")
        deadline = time.monotonic() + 15
        while True:
            report = json.loads(cli("runs", "show", "freehand_fixture"))
            if report["status"] in {"success", "failed", "canceled"}:
                break
            assert time.monotonic() < deadline, report
            time.sleep(0.05)
        result = report["steps"]["ask"]["last_result"]
        assert report["status"] == "success", result
        assert result["output"]["response"] == "Complete answer café\n", result
        run_root = home / "runs" / "run_freehand_fixture"
        documents = run_root / "documents"
        heads = json.loads((documents / "heads.json").read_text())
        digest = heads["answer"]["blob"]["sha256"]
        assert (
            documents / "blobs" / digest
        ).read_bytes() == "Complete answer café\n".encode()
        assert "usage.json" in json.dumps(result), result
        assert "freehand.json" in json.dumps(result), result
        for path in run_root.rglob("*"):
            if path.is_file():
                assert KEY.encode() not in path.read_bytes(), path.name
        digest = next(
            lock["sha256"] for lock in report["asset_locks"] if lock["kind"] == "plugin"
        )
        print(f"freehand.cli plugin_dir_sha256={digest}")
    finally:
        settle_runs(home, cli)


if __name__ == "__main__":
    with disposable_directory("freehand-e2e-") as temporary:
        run(Path(temporary).resolve())
    print("freehand.cli installed workflow passed")
