#!/usr/bin/env python3
"""Synthetic Freehand executable: exercise the wire without a model or network."""

import json
import os
from pathlib import Path
import sys
import time

KEY = "fixture-only-freehand-canary"


def emit(**event: object) -> None:
    """Write one Freehand JSON event."""
    print(json.dumps(event), flush=True)


def main() -> int:
    """Check launch context and exercise headless success and failure cases."""
    args = sys.argv[1:]
    assert args[:3] == ["-p", "-", "--json"]
    assert args[args.index("--api-key-env") + 1] == "FREEHAND_API_KEY"
    assert os.environ["FREEHAND_API_KEY"] == KEY
    assert "OTHER_PROVIDER_KEY" not in os.environ
    home = Path(os.environ["FREEHAND_HOME"])
    assert home != Path(os.environ["HOME"])
    assert KEY not in (home / "config.json").read_text()
    task = sys.stdin.read()
    model = args[args.index("--model") + 1]
    if model.startswith("managed-"):
        proxy = os.environ["HTTPS_PROXY"]
        assert proxy == os.environ["https_proxy"]
        assert "NO_PROXY" not in os.environ
        assert proxy not in (home / "config.json").read_text()
        exclusions = json.loads((home / "config.json").read_text())[
            "shell_environment_policy"
        ]["exclude"]
        assert set(exclusions) == {"FREEHAND_API_KEY", "HTTPS_PROXY", "https_proxy"}
        if model == "managed-reflect":
            emit(type="session", schema=1, version="0.1.3", path=str(home))
            emit(type="result", status="done", summary=proxy, model=model)
            return 0
    else:
        assert "HTTPS_PROXY" not in os.environ
        assert "https_proxy" not in os.environ
    emit(type="session", schema=1, version="0.1.3", path=str(home))
    emit(type="model_call", turn=1)
    if model == "wait":
        time.sleep(30)
    if model == "overflow":
        print(" " * (1024 * 1024 + 1), flush=True)
        return 0
    if model == "no-result":
        emit(type="text", delta="looks like an answer")
        return 0
    if model == "nonzero":
        emit(type="result", status="error", summary=KEY)
        print(KEY, file=sys.stderr)
        return 1
    if model == "missing-model":
        emit(
            type="result",
            status="error",
            summary=f"api.openai.com does not know the model (HTTP 404): {KEY}",
        )
        return 1
    if model == "rate-limited":
        emit(
            type="result",
            status="error",
            summary=(
                "api.openai.com is limiting requests (HTTP 429), "
                f"still after retrying for 2s: {KEY}"
            ),
        )
        return 1
    if model == "usage-limit":
        emit(type="result", status="stopped_usage_limit", summary=KEY)
        return 1
    if model == "bound-io":
        assert Path.cwd().name == "workspace"
        assert task.startswith("Check this café task.")
        assert "This is managed context." in task
    if model == "composed":
        assert "Use the supplied skill." in task
        assert "Fix the example." in task
    if model in ("gate-request_changes", "gate-approved"):
        with Path("gate-observations.jsonl").open("a") as observations:
            observations.write(json.dumps({"model": model}) + "\n")
        if model == "gate-request_changes":
            assert "# Requested changes\n\nTighten the wording café" in task
        else:
            assert "# Requested changes" not in task
    emit(type="tool_end", result="extra tool output")
    emit(type="text", delta="not the final answer")
    emit(
        type="result",
        status="done",
        summary=KEY if model == "reflect-key" else "Complete answer café\n",
        model=model,
        usage={"input_tokens": 9, "cached_tokens": 2, "output_tokens": 4},
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
