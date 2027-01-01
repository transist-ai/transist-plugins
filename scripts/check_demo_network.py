#!/usr/bin/env python3
"""Check catalog network declarations and offline Transist v0.3.0 explanations."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from check_installed import executable
from check_plugin_structure import ROOT, read_document, regular_file, unique_json


# Existing omissions are visible debt. Never treat a missing policy as `none`.
DEFAULTS: dict[str, str] = {}


def _managed(*hosts: str) -> dict:
    return dict(
        mode="managed", allow_hosts=list(hosts), allow_ports=[443], tls_required=True
    )


_COPILOT = _managed("api.github.com", "api.githubcopilot.com", "github.com")


# Workflow policy, then ordered (step id, action, step policy) entries.
DEMOS = {
    name: (None, [(action, f"process:{name}/{action}", None)])
    for name, action in DEFAULTS.items()
}
DEMOS.update(
    {
        "codex.cli": (
            None,
            [("exec_task", "process:codex.cli/exec_task", _managed("api.openai.com"))],
        ),
        "opencode.cli": (
            None,
            [
                (
                    "exec_task",
                    "process:opencode.cli/exec_task",
                    _managed("openrouter.ai"),
                )
            ],
        ),
        "ollama.cli": (
            None,
            [
                (
                    "generate",
                    "process:ollama.cli/generate",
                    dict(
                        mode="loopback",
                        allow_hosts=["127.0.0.1"],
                        allow_ports=[11434],
                        tls_required=False,
                    ),
                )
            ],
        ),
        "cursor.cli": (
            None,
            [
                (
                    "exec_task",
                    "process:cursor.cli/exec_task",
                    _managed("api2.cursor.sh", "agentn.us.api5.cursor.sh"),
                )
            ],
        ),
        "github.cli": (
            None,
            [("pr_list", "process:github.cli/pr_list", _managed("api.github.com"))],
        ),
        "github.copilot.cli": (
            None,
            [("exec_task", "process:github.copilot.cli/exec_task", _COPILOT)],
        ),
        "jira.rest": (
            None,
            [
                (
                    "get_issue",
                    "process:jira.rest/get_issue",
                    _managed("your-domain.atlassian.net"),
                )
            ],
        ),
        "anthropic": (
            None,
            [
                (
                    "ask",
                    "process:anthropic/chat_complete",
                    _managed("api.anthropic.com"),
                )
            ],
        ),
        "freehand.cli": (
            None,
            [("ask", "process:freehand.cli/exec_task", _managed("api.openai.com"))],
        ),
        "openai.compatible": (
            None,
            [
                (
                    "ask",
                    "process:openai.compatible/chat_complete",
                    _managed("openrouter.ai"),
                )
            ],
        ),
        "http": (
            None,
            [
                (
                    "fetch_allowlisted_json",
                    "process:http/request",
                    _managed("httpbin.org"),
                )
            ],
        ),
        "openspec": (
            None,
            [
                (name, f"process:openspec/{name}", _COPILOT)
                for name in ("generate_plan", "verify")
            ],
        ),
        "git.cli": (
            {"mode": "none"},
            [("current_branch", "process:git.cli/current_branch", None)],
        ),
        "shell": ({"mode": "none"}, [("echo", "process:shell/echo", None)]),
        "device": ({"mode": "none"}, [("health", "process:device/health", None)]),
        "git.mcp": (
            {"mode": "none"},
            [
                (name, f"mcp:git.mcp/{name}", None)
                for name in ("current_branch", "list_branches")
            ],
        ),
        "text.http": (
            dict(
                mode="loopback",
                allow_hosts=["http://127.0.0.1:18765"],
                allow_ports=[18765],
                tls_required=False,
            ),
            [("analyze_demo", "http:text.http/analyze", None)],
        ),
        "tika.http": (
            dict(_managed("tika.example.invalid"), mode="allowlist"),
            [
                ("text", "http:tika.http/extract_text", None),
                ("metadata", "http:tika.http/extract_metadata", None),
            ],
        ),
    }
)
BLOCKED: set[str] = set()
CLIENTS = {
    "anthropic",
    "openai.compatible",
    "jira.rest",
    "http",
    "freehand.cli",
    "git.cli",
}


def _unsupported(workflow: dict | None, steps: list) -> list[str]:
    errors = []
    for index, (name, action, override) in enumerate(steps):
        adapter = action.split(":")[0]
        policy = override if override is not None else workflow
        if adapter in {"process", "mcp"} and policy and policy["mode"] == "allowlist":
            errors.append(
                f"flow.steps[{index}] '{name}' adapter '{adapter}': "
                "network_allowlist_unsupported: use HTTP for destination filtering, "
                "none for no outbound access, or loopback for loopback only"
            )
    return errors


def _source(path: Path, name: str) -> list[str]:
    flow = read_document(path)
    # This gate understands only flat, unconditional invoke steps.
    root_fields = {
        "schema",
        "id",
        "version",
        "plugins",
        "inputs",
        "workspace",
        "artifacts",
        "network",
        "steps",
    }
    step_fields = {"id", "uses", "with", "prompt", "skills", "network"}
    if flow.keys() - root_fields or any(
        step.keys() - step_fields for step in flow["steps"]
    ):
        raise ValueError("unreviewed workflow or step fields outside the flat baseline")
    workflow = flow.get("network")
    steps = [(s["id"], s["uses"], s.get("network")) for s in flow["steps"]]
    if json.dumps((workflow, steps), sort_keys=True) != json.dumps(
        DEMOS[name], sort_keys=True
    ):
        raise ValueError("review changed steps or network policy against DEMOS")
    for _, _, override in steps:
        policy = override if override is not None else workflow
        if policy is None and name in DEFAULTS:
            continue
        if not policy or policy["mode"] not in {
            "none",
            "loopback",
            "allowlist",
            "managed",
        }:
            raise ValueError("unexpected unrestricted network policy")
    errors = _unsupported(workflow, steps)
    if bool(errors) != (name in BLOCKED):
        raise ValueError("unsupported allowlist inventory changed; review BLOCKED")
    return errors


def _normalized(policy: dict | None) -> dict | None:
    if policy is None:
        return None
    return {"tls_required": False, "max_redirects": 0, **policy}


def _verify(
    result: subprocess.CompletedProcess, path: Path, name: str, errors: list[str]
) -> None:
    if errors:
        expected = [
            "Error: command dispatch failed",
            "Caused by:",
            f"  {len(errors)} workflow validation error(s):",
            *(f"  {i}. {error}" for i, error in enumerate(errors, 1)),
        ]
        if (
            result.returncode != 1
            or result.stdout
            or result.stderr.rstrip().splitlines() != expected
        ):
            raise ValueError("expected only the exact allowlist rejection(s)")
        return
    if result.returncode or result.stderr:
        raise ValueError(f"unexpected explain diagnostic (exit {result.returncode})")
    report = json.loads(result.stdout, object_pairs_hook=unique_json)
    if report["schema"] != "transist.workflow_explanation.v1":
        raise ValueError("unexpected explanation schema")
    if (
        report["assets"]["workflow.yaml"]["sha256"]
        != hashlib.sha256(path.read_bytes()).hexdigest()
    ):
        raise ValueError("explanation source mismatch")
    workflow, steps = DEMOS[name]
    if set(report["steps"]) != {f"root/steps/{step}" for step, _, _ in steps}:
        raise ValueError("explanation step inventory mismatch")
    for step, action, override in steps:
        actual = report["steps"][f"root/steps/{step}"]
        bound = actual["authority_requests"]["bound"]
        expected_pairs = []
        if override and override["mode"] == "managed":
            expected_pairs = [
                {"host": host, "port": port}
                for host in sorted(override["allow_hosts"])
                for port in override["allow_ports"]
            ]
        if (
            actual["action"] != action
            or bound.get("managed_pairs", []) != expected_pairs
            or bound["step_network"] != _normalized(override)
            or bound["workflow_network"] != _normalized(workflow)
        ):
            raise ValueError(f"{step}: unexpected action or bound network policy")


def _explain(binary: Path, path: Path, name: str, errors: list[str]) -> None:
    with tempfile.TemporaryDirectory(prefix="demo-network-") as directory:
        root = Path(directory).resolve()
        home = root / "absent"
        result = subprocess.run(
            [
                binary,
                "workflows",
                "explain",
                "--path",
                path,
                "--home",
                home,
                "--format",
                "json",
            ],
            cwd=root,
            env={"HOME": str(root), "PATH": os.defpath},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if os.path.lexists(home):
            raise ValueError("explain created its home")
        _verify(result, path, name, errors)


def main() -> int:
    """Check all demos, print separate debt counts and return a gate exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source-only", action="store_true", help="static CI only")
    mode.add_argument("--transist", type=Path, help="explicit v0.3.0 executable path")
    parser.add_argument("--strict", action="store_true", help="fail on known debt too")
    args = parser.parse_args()
    binary = None
    if args.transist:
        try:
            binary = executable(str(args.transist.resolve()), "transist")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            parser.error(str(error))
    packages = {p.name for p in (ROOT / "plugins").iterdir() if p.is_dir()}
    if packages != DEMOS.keys():
        print(
            f"Review demo inventory: {sorted(packages ^ DEMOS.keys())}", file=sys.stderr
        )
        return 1
    failed = 0
    for name in sorted(DEMOS):
        try:
            if name in CLIENTS:
                helper = regular_file(ROOT, f"plugins/{name}/managed_connect.py")
                if (
                    helper.read_bytes()
                    != (ROOT / "plugins/http/managed_connect.py").read_bytes()
                ):
                    raise ValueError("managed transport copies differ")
                manifest = read_document(helper.with_name("plugin.yaml"))
                if "managed_connect.py" not in manifest["package"]["files"]:
                    raise ValueError("managed transport missing from package.files")
            path = regular_file(ROOT, f"plugins/{name}/workflow.yaml")
            errors = _source(path, name)
            if binary:
                _explain(binary, path, name, errors)
            status = "restricted"
            if any(step and step["mode"] == "managed" for _, _, step in DEMOS[name][1]):
                status = "managed (declaration only)"
            if errors:
                status = f"BLOCKED network_allowlist_unsupported (steps: {len(errors)})"
            elif name in DEFAULTS:
                status = "UNRESTRICTED default"
            print(f"{name}: {status}")
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            subprocess.SubprocessError,
        ) as error:
            print(f"{name}: FAIL: {error}", file=sys.stderr)
            failed += 1
    if failed:
        print(f"{failed} unexpected failures", file=sys.stderr)
        return 1
    label = "source only" if not binary else "workflows explain"
    print(
        f"{label}: {len(DEMOS)} demos, {len(BLOCKED)} blocked, "
        f"{len(DEFAULTS)} unrestricted defaults"
    )
    return int(args.strict and bool(BLOCKED or DEFAULTS))


if __name__ == "__main__":
    raise SystemExit(main())
