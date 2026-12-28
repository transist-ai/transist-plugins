#!/usr/bin/env python3
"""One headless Freehand task over the Transist process adapter's APP protocol."""

from __future__ import annotations

import base64
import json
import os
import re
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import managed_connect  # noqa: E402

ACTION = "exec_task"
PROVIDERS = ("openai-responses", "anthropic", "openai-chat")
KEY = "FREEHAND_API_KEY"
PROMPT_BYTES = 96 * 1024
CONTEXT_BYTES = 64 * 1024
EVENT_BYTES = 1024 * 1024
RESPONSE_BYTES = 768 * 1024  # Leave room for the rest of the serialized APP frame.
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,255}")
SAFE_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+-]{0,63}")
HTTP_STATUS = re.compile(
    r"(?: \(HTTP ([0-9]{3})\)(?:, still after retrying for [0-9]+s)?"
    r"| answered HTTP ([0-9]{3}))$"
)
HTTP_FAILURES = {
    "401": "the provider rejected the API key",
    "402": "the provider reported insufficient credit or quota",
    "403": "the provider refused access",
    "404": "the provider could not find the model or endpoint",
    "413": "the provider rejected the request size",
    "429": "the provider rate-limited the request",
}
ERRORS = {
    "validation_error": ("validation", "none"),
    "secret_resolution_error": ("secret", "operator"),
    "configuration_error": ("configuration", "none"),
    "cancelled": ("cancellation", "none"),
    "timeout_error": ("timeout", "operator"),
    "protocol_error": ("protocol", "none"),
    "tool_execution_error": ("tool", "operator"),
}


class ActionError(Exception):
    """An APP error with a fixed message safe to include in run records."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _emit(message_type: str, **fields: object) -> None:
    print(
        json.dumps({"type": message_type, "protocol_version": "app.v1", **fields}),
        flush=True,
    )


def _data_path(value: str, paths: dict) -> Path:
    if not value or "\0" in value:
        raise ValueError()
    root = Path(paths["workspace_dir"])
    if value.startswith("run://"):
        root, value = Path(paths["run_root"]), value.removeprefix("run://")
        if not value or value.startswith("/"):
            raise ValueError()
    path = Path(value)
    if "://" in value or ".." in path.parts or path == Path("."):
        raise ValueError()
    # Absolute paths include runtime-staged managed documents. The sandbox,
    # not this data argument, controls which absolute paths can be opened.
    target = root / path
    if target.resolve() != target:
        raise ValueError()
    return target


def _open_regular(path: Path, flags: int) -> int:
    fd = os.open(path, flags | os.O_NONBLOCK | os.O_NOFOLLOW, 0o600)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError()
    return fd


def _compose(payload: dict, paths: dict) -> bytes:
    prompt = payload["prompt"]
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError()
    parts = [prompt]
    if skills := payload.get("skills_rendered"):
        parts.append("# Workflow skills\n\n" + skills)
    gate = payload.get("gate_decision") or {}
    if gate.get("decision") == "request_changes":
        parts.append(
            "# Requested changes\n\n"
            + (gate.get("reason") or "Review the draft again.")
        )
    for index, value in enumerate(payload.get("context_files", []), 1):
        if index > 16:
            raise ValueError()
        path = _data_path(value, paths)
        with os.fdopen(_open_regular(path, os.O_RDONLY), "rb") as handle:
            content = handle.read(CONTEXT_BYTES + 1)
        if len(content) > CONTEXT_BYTES:
            raise ActionError("validation_error", "context file exceeds 64 KiB")
        parts.append(f"# Context file {index}\n\n" + content.decode("utf-8"))
    task = "\n\n".join(parts).encode("utf-8")
    if len(task) > PROMPT_BYTES:
        raise ActionError("validation_error", "composed task exceeds 96 KiB")
    return task


def _command(payload: dict, provider: str) -> list[str]:
    model = payload["model"]
    if not MODEL.fullmatch(model) or provider not in PROVIDERS:
        raise ValueError()
    command = [
        "freehand",
        "-p",
        "-",
        "--json",
        "--provider",
        provider,
        "--model",
        model,
        "--api-key-env",
        KEY,
    ]
    if effort := payload.get("reasoning_effort"):
        if effort not in ("none", "low", "medium", "high", "xhigh", "max"):
            raise ValueError()
        command.extend(("--effort", effort))
    if provider == "openai-chat":
        base = payload.get("api_base", "")
        url = urlsplit(base)
        if (
            not base.isascii()
            or len(base) > 1024
            or any(c.isspace() or not c.isprintable() for c in base)
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or url.port == 0
            or not (
                url.scheme == "https"
                or (url.scheme == "http" and url.hostname in ("127.0.0.1", "::1"))
            )
        ):
            raise ValueError()
        command.extend(("--api-base", base))
    elif "api_base" in payload:
        raise ValueError()
    return command


def _events(
    child: subprocess.Popen, tick: Callable[[], None], invoke_id: str
) -> tuple[dict, str | None]:
    assert child.stdout is not None
    pending = bytearray()
    session = None
    result = {}
    last_progress = -float("inf")
    with selectors.DefaultSelector() as selector:
        selector.register(child.stdout, selectors.EVENT_READ)
        while True:
            tick()
            if not selector.select(0.05):
                continue
            block = os.read(child.stdout.fileno(), 16384)
            if not block:
                break
            pending.extend(block)
            lines = pending.split(b"\n")
            pending = lines.pop()
            for line in lines:
                if len(line) > EVENT_BYTES:
                    raise ActionError("protocol_error", "Freehand event exceeds 1 MiB")
                try:
                    event = json.loads(line)
                except (ValueError, RecursionError):
                    raise ActionError(
                        "protocol_error", "invalid Freehand JSON event"
                    ) from None
                if not isinstance(event, dict) or result:
                    raise ActionError(
                        "protocol_error", "unexpected Freehand JSON event"
                    )
                kind = event.get("type")
                if kind == "session":
                    if session is not None or event.get("schema") != 1:
                        raise ActionError(
                            "protocol_error", "unsupported Freehand event schema"
                        )
                    session = event.get("version") or ""
                elif kind == "result":
                    result = event
                elif (
                    kind in ("model_call", "tool_start", "retry", "text", "reasoning")
                    and time.monotonic() - last_progress >= 1
                ):
                    _emit(
                        "app.invoke.progress.v1",
                        invoke_id=invoke_id,
                        stream=kind,
                        delta_lines=1,
                    )
                    last_progress = time.monotonic()
            if len(pending) > EVENT_BYTES:
                raise ActionError("protocol_error", "Freehand event exceeds 1 MiB")
    if pending:
        raise ActionError("protocol_error", "incomplete Freehand JSON event")
    while child.poll() is None:
        tick()
        time.sleep(0.05)
    tick()
    return result, session


def _run(
    command: list[str],
    task: bytes,
    paths: dict,
    key: str,
    tick: Callable[[], None],
    invoke_id: str,
    proxy: dict[str, str],
) -> tuple[dict, str | None, int]:
    env = {
        name: os.environ[name] for name in ("PATH", "HOME", "FREEHAND_HOME", "TMPDIR")
    }
    env.update({"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", KEY: key})
    env.update(proxy)
    # Freehand preserves config across its own commands and filters the shell's
    # environment. This is not a security boundary against a hostile process.
    config = {"shell_environment_policy": {"exclude": [KEY, *proxy]}}
    (Path(env["FREEHAND_HOME"]) / "config.json").write_text(
        json.dumps(config), encoding="utf-8"
    )
    with tempfile.TemporaryFile(dir=env["TMPDIR"]) as stdin:
        stdin.write(task)
        stdin.seek(0)
        tick()
        with subprocess.Popen(
            command,
            cwd=paths["workspace_dir"],
            env=env,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as child:
            try:
                result, version = _events(child, tick, invoke_id)
            finally:
                if child.poll() is None:
                    # Let Freehand interrupt its active bash tool before forcing
                    # exit. The runtime keeps ownership of the invocation boundary.
                    child.send_signal(signal.SIGINT)
                    try:
                        child.wait(timeout=0.25)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
            return result, version, child.returncode


def _failure_message(event: dict, code: int) -> str:
    """Classify a Freehand failure without including its raw summary."""
    fallback = f"Freehand exited with status {code}"
    if event.get("status") == "stopped_usage_limit":
        return f"{fallback}: usage limit reached"
    summary = event.get("summary")
    if event.get("status") != "error" or not isinstance(summary, str):
        return fallback
    header = summary.partition(": ")[0]
    status = HTTP_STATUS.search(header)
    if not status:
        return fallback
    status_code = status[1] or status[2]
    if status_code.startswith("5"):
        return f"{fallback}: the provider returned a server error"
    reason = HTTP_FAILURES.get(status_code)
    if reason is None:
        return fallback
    return f"{fallback}: {reason}"


def _terminal(request: dict, interrupted: Callable[[], bool]) -> dict:
    frame = {
        "status": "success",
        "output": {},
        "artifact_hints": [],
        "evidence_hints": [],
        "metrics": {},
    }
    try:
        if request["action"] != ACTION:
            raise ValueError()
        payload, paths = request["input"], request["paths"]
        provider = payload.get("provider", PROVIDERS[0])
        command = _command(payload, provider)
        task = _compose(payload, paths)
        destination = (
            _data_path(payload["response_file"], paths)
            if "response_file" in payload
            else None
        )
        timeout = min(
            payload.get("timeout_ms", 600_000),
            request.get("max_timeout_ms", 3_600_000),
        )
        if type(timeout) is not int or not 1 <= timeout <= 3_600_000:
            raise ValueError()
        deadline = time.monotonic() + timeout / 1000

        def tick() -> None:
            if interrupted():
                raise ActionError("cancelled", "Freehand invocation cancelled")
            if time.monotonic() >= deadline:
                raise ActionError("timeout_error", "Freehand invocation timed out")

        key = os.environ.get(KEY, "")
        if (
            not key
            or not key.isascii()
            or any(c.isspace() or not c.isprintable() for c in key)
        ):
            raise ActionError("secret_resolution_error", "Freehand API key unavailable")
        proxy = {}
        network = (request.get("policy") or {}).get("network") or {}
        if network.get("mode") == "managed":
            managed_connect.validate(network)
            proxy = {name: os.environ[name] for name in ("HTTPS_PROXY", "https_proxy")}
        try:
            event, version, code = _run(
                command, task, paths, key, tick, request["invoke_id"], proxy
            )
        except (OSError, KeyError):
            raise ActionError(
                "configuration_error",
                "cannot start or read Freehand in the invocation environment",
            ) from None
        if code == 130:
            raise ActionError("cancelled", "Freehand invocation interrupted")
        if code != 0:
            raise ActionError("tool_execution_error", _failure_message(event, code))
        summary = event.get("summary")
        model = event.get("model")
        if (
            version is None
            or event.get("status") != "done"
            or not isinstance(summary, str)
            or not summary.strip()
            or not isinstance(model, str)
            or not MODEL.fullmatch(model)
        ):
            raise ActionError(
                "protocol_error", "Freehand did not return a complete successful result"
            )
        if len(json.dumps(summary)) > RESPONSE_BYTES:
            raise ActionError(
                "tool_execution_error",
                "Freehand response exceeds the APP output budget",
            )
        known = (
            key,
            base64.b64encode(key.encode()).decode().rstrip("="),
            base64.urlsafe_b64encode(key.encode()).decode().rstrip("="),
        )
        if proxy:
            known += managed_connect.credentials()
        if any(
            value in text for text in (summary, model, str(version)) for value in known
        ):
            raise ActionError(
                "tool_execution_error", "Freehand result contains credential material"
            )
        tick()
        if destination is not None:
            with os.fdopen(
                _open_regular(destination, os.O_WRONLY | os.O_CREAT), "wb"
            ) as handle:
                handle.truncate(0)
                handle.write(summary.encode("utf-8"))
        frame["output"] = {"response": summary, "model": model, "provider": provider}
        if isinstance(version, str) and SAFE_VERSION.fullmatch(version):
            frame["evidence_hints"] = [
                {
                    "name": "freehand.json",
                    "contents": json.dumps({"cli_version": version, "event_schema": 1}),
                }
            ]
        raw = event.get("usage")
        counts = {
            name: raw[name]
            for name in ("input_tokens", "output_tokens")
            if isinstance(raw, dict)
            and type(raw.get(name)) is int
            and 0 <= raw[name] < 2**63
        }
        if counts:
            if len(counts) == 2:
                counts["total_tokens"] = sum(counts.values())
            usage = {"provider": provider, "model": model, **counts}
            frame["usage"] = usage
            frame["artifact_hints"] = [
                {"name": "usage.json", "contents": json.dumps(usage)}
            ]
    except (ValueError, TypeError, KeyError, OSError):
        return _failure(
            frame,
            ActionError("validation_error", "invalid Freehand input or file data"),
        )
    except ActionError as error:
        return _failure(frame, error)
    return frame


def _failure(frame: dict, error: ActionError) -> dict:
    kind, retryability = ERRORS[error.code]
    return {
        **frame,
        "status": "failed",
        "error": {
            "code": error.code,
            "class": kind,
            "retryability": retryability,
            "message": str(error),
        },
    }


def main() -> int:
    """Serve the APP handshake and one invocation, with no provider data on stderr."""
    try:
        handshake = json.loads(sys.stdin.readline())
        if (
            handshake.get("type") != "app.handshake.request.v1"
            or handshake.get("protocol_version") != "app.v1"
        ):
            return 1
        _emit(
            "app.handshake.response.v1",
            plugin={"id": "freehand.cli", "version": "0.1.2"},
            adapter_kind="process",
            capabilities={
                "actions": [ACTION],
                "supports_cancel": True,
                "supports_health": False,
                "supports_artifact_hints": True,
                "supports_evidence_hints": True,
            },
        )
        line = sys.stdin.readline()
        if not line:
            return 0
        request = json.loads(line)
        if (
            request.get("type") != "app.invoke.request.v1"
            or request.get("protocol_version") != "app.v1"
            or not request.get("invoke_id")
        ):
            return 1
    except (ValueError, AttributeError):
        return 1
    cancelled = False

    def cancel(_signum: int, _frame: object) -> None:
        nonlocal cancelled
        cancelled = True

    signal.signal(signal.SIGTERM, cancel)
    signal.signal(signal.SIGINT, cancel)
    _emit(
        "app.invoke.result.v1",
        invoke_id=request["invoke_id"],
        **_terminal(request, lambda: cancelled),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
