#!/usr/bin/env python3
"""APP entrypoint for the local SQLite device simulator."""

import json
from pathlib import Path
import sqlite3
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).absolute().parent))
from simulator import read_state, restart_service  # noqa: E402

APP_PROTOCOL = "app.v1"
ACTIONS = ("health", "diagnose", "restart_service", "verify_health", "report")


def _emit(frame: dict) -> None:
    print(json.dumps(frame), flush=True)


def _fail(result: dict, message: str, *, validation: bool = False) -> dict:
    return {
        **result,
        "status": "failed",
        "error": {
            "code": "validation_error" if validation else "tool_execution_error",
            "class": "validation" if validation else "tool",
            "message": message,
            "retryability": "none" if validation else "operator",
        },
    }


def _invoke(request: dict) -> dict:
    result = {
        "type": "app.invoke.result.v1",
        "protocol_version": APP_PROTOCOL,
        "invoke_id": request["invoke_id"],
        "status": "success",
        "output": {},
        "artifact_hints": [],
        "evidence_hints": [],
        "metrics": {},
    }
    action = request.get("action")
    expected = {"service": "synchronization"} if action == "restart_service" else {}
    if action not in ACTIONS or request.get("input") != expected:
        return _fail(result, "Invalid device action or input.", validation=True)

    workspace = Path(request["paths"]["workspace_dir"])
    try:
        if action == "restart_service":
            result["output"] = restart_service(workspace)
            return result
        state = read_state(workspace)
    except (OSError, sqlite3.Error, ValueError, OverflowError):
        return _fail(result, "Cannot access valid device state.")

    if state["service_state"] == "failed":
        fault = "service_failed"
    elif not state["probe_available"]:
        fault = "probe_unavailable"
    else:
        fault = "none"

    if action == "diagnose":
        result["output"] = {"fault": fault}
    elif action == "verify_health":
        if fault != "none":
            message = {
                "service_failed": "The simulated service has failed.",
                "probe_unavailable": "The simulated probe is unavailable.",
            }[fault]
            return _fail(result, message)
        result["output"] = {"healthy": True}
    else:
        output = {**state, "healthy": fault == "none"}
        result["output"] = output
        if action == "report":
            result["evidence_hints"] = [
                {
                    "name": "device-report.json",
                    "contents": json.dumps(output, indent=2) + "\n",
                }
            ]
    return result


def main() -> int:
    """Exchange one handshake and one invoke over newline-delimited APP frames."""
    if not sys.stdin.readline():
        return 1
    _emit(
        {
            "type": "app.handshake.response.v1",
            "protocol_version": APP_PROTOCOL,
            "plugin": {"id": "device", "version": "0.1.0"},
            "adapter_kind": "process",
            "capabilities": {
                "actions": ACTIONS,
                "supports_cancel": False,
                "supports_health": False,
                "supports_artifact_hints": False,
                "supports_evidence_hints": True,
            },
        }
    )
    line = sys.stdin.readline()
    if line:
        _emit(_invoke(json.loads(line)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
