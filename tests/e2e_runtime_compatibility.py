#!/usr/bin/env python3
"""Install each exact package and check its authored demo without dispatch."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

import yaml

from installed_fixture import disposable_directory, json_args, runtime_binary

PACKAGES = Path(__file__).resolve().parents[1] / "plugins"
PRESENCE_ONLY_BINARIES = ("codex", "freehand", "ollama", "opencode")


def payload_digest(directory: Path, files: list[str]) -> str:
    """Hash sorted package paths, full Unix file modes and bytes like Transist."""
    digest = hashlib.sha256()
    for relative in sorted(files):
        path = directory / relative
        digest.update(relative.encode() + b"\0")
        digest.update(path.stat().st_mode.to_bytes(4, "little"))
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()


def check_package(manifest: Path) -> None:
    """Check exact installed bytes, manifest identity and the package's demo."""
    package = manifest.parent.name
    with disposable_directory(f"compat-{package}-") as temporary:
        root = Path(temporary).resolve()
        home, binary_dir, source = (root / name for name in ("home", "bin", "source"))
        binary_dir.mkdir()
        source.mkdir()
        env = {
            **{
                name: os.environ[name]
                for name in ("LANG", "LC_ALL")
                if name in os.environ
            },
            "HOME": str(root),
            "TMPDIR": str(root),
            "PATH": f"{binary_dir}:{os.environ['PATH']}",
        }
        for name in PRESENCE_ONLY_BINARIES:
            stub = binary_dir / name
            stub.write_text(
                '#!/bin/sh\n: > "$0.invoked"\n'
                'echo "Unexpected provider invocation" >&2\nexit 1\n'
            )
            stub.chmod(0o755)

        def cli(*args: str, rejected: str | None = None) -> Any:
            """Run one runtime command and read its structured result."""
            result = subprocess.run(
                [runtime_binary(), "--home", str(home), *json_args(args)],
                cwd=source,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            if rejected is not None:
                assert result.returncode != 0 and rejected in result.stderr, result
                return None
            assert result.returncode == 0, (package, args, result.stdout, result.stderr)
            if args[:2] == ("home", "init"):
                return None
            return json.loads(result.stdout)

        cli("home", "init", "--mode", "standalone")
        demo = manifest.with_name("workflow.yaml")
        flow = yaml.safe_load(demo.read_text())
        dependencies = flow["plugins"]
        assert package in dependencies, (package, dependencies)
        for dependency, version in dependencies.items():
            path = PACKAGES / dependency / "plugin.yaml"
            declared = yaml.safe_load(path.read_text())
            assert declared["version"] == version, (dependency, version)
            files = ["plugin.yaml", *declared["package"]["files"]]
            package_source = path.parent
            if dependency == "ollama.cli":
                package_source = source / dependency
                for relative in files:
                    destination = package_source / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if relative != "bin/ollama.cli":
                        shutil.copy2(path.parent / relative, destination)
                subprocess.run(
                    [
                        "sh",
                        str(path.parent / "build.sh"),
                        str(package_source / "bin/ollama.cli"),
                    ],
                    cwd=source,
                    env={
                        **env,
                        "GOCACHE": str(root / "go-cache"),
                        "GOMODCACHE": str(root / "go-mod-cache"),
                    },
                    check=True,
                    timeout=300,
                )
            installed = cli(
                "plugins", "install", "--path", str(package_source / path.name)
            )
            (inspected,) = cli("plugins", "inspect", dependency)
            for field in ("id", "version", "adapter"):
                assert inspected[field] == declared[field], (dependency, field)
            assert [action["name"] for action in inspected["actions"]] == [
                action["name"] for action in declared["actions"]
            ], dependency
            directory = Path(installed["dir"])
            assert {
                path.relative_to(directory).as_posix()
                for path in directory.rglob("*")
                if path.is_file()
            } == set(files), dependency
            digest = payload_digest(directory, files)
            assert digest == payload_digest(package_source, files), dependency
            print(f"{dependency}@{version} plugin_dir_sha256={digest}", flush=True)

        report = cli("workflows", "check", "--path", str(demo))
        assert report["mode"] == "authored" and report["valid"] is True, report
        if package == "shell":
            legacy = source / "legacy.yaml"
            flow["steps"] = [
                {
                    "id": "review",
                    "control": "control.gate.manual",
                    "with": {"verified_authorization": True},
                }
            ]
            legacy.write_text(yaml.safe_dump(flow))
            cli(
                "workflows",
                "check",
                "--path",
                str(legacy),
                rejected="verified_authorization",
            )
            cli("home", "init", "--mode", "development", rejected="development")
        assert not list(binary_dir.glob("*.invoked")), package
        print(
            f"PASS {package}: installed manifest, payload and authored demo", flush=True
        )


def main() -> None:
    """Require one checked demo for every public package directory."""
    manifests = sorted(PACKAGES.glob("*/plugin.yaml"))
    assert manifests, "No package manifests found"
    for manifest in manifests:
        check_package(manifest)


if __name__ == "__main__":
    main()
