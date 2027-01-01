# Device

`device@0.1.0` is a local `process` plugin for Transist v0.3.0. It uses
Python 3.11 and its standard SQLite library. It simulates `device-001` and
one service, `synchronization`, without a network or a real device.

## Actions

| Action | Input | Result and effect |
| --- | --- | --- |
| `health` | `{}` | Returns `device_id`, `service_state`, `probe_available`, `restart_count` and `healthy`. Healthy means the service is running and the probe is available. |
| `diagnose` | `{}` | Returns `fault`: `service_failed` takes priority over `probe_unavailable`; otherwise returns `none`. |
| `restart_service` | `{"service": "synchronization"}` | In one SQLite transaction, changes `failed` to `running` and adds one to `restart_count`. An already running service succeeds with `changed: false` and the same count. |
| `verify_health` | `{}` | Returns `healthy: true` or fails the step with a message describing the failed service or unavailable probe. |
| `report` | `{}` | Returns the health fields and attaches the same values as UTF-8 `device-report.json`. Transist stores it as `000_device-report.json` in the run's evidence. |

Set `network.mode: none` and bind the workflow workspace to the directory
containing `device.sqlite3`. The plugin reads state only from the APP
`paths.workspace_dir`. Actions accept no path arguments or URI schemes. Read
actions work with workspace access `read_only`. Restart needs `full` access
for the database and SQLite's transaction journal. The probe is unaffected
by restart. Missing or invalid state fails the action without creating a database.
The report does not write into the workspace.

## Environment

| Variable | Use | Policy |
| --- | --- | --- |
| `PATH` | Required at startup by `/usr/bin/env` to find `python3`; use a runtime PATH with a trusted Python 3.11. | Keep the runtime's executable search path; no secret injection or redaction. |
| `TMPDIR` | Runtime-managed; the process adapter supplies private temporary storage. The plugin does not override it or use it for device state. | No operator override or secret injection. |

The plugin reads no other environment settings and starts no child processes.
It requires no credentials or user Python modules.

## Run the health demo

From the catalog root, use the [verified binaries](../../docs/compatibility.md#public-runtime-baseline).
Set `LAB` to an existing, canonical, absolute path to a fresh lab directory,
separate from any operational Transist home. `H` and `LAB/device` must be new.

```sh
H="$LAB/home"
python3 -B plugins/device/demo.py create "$LAB/device" healthy
transist --home "$H" home init --mode standalone
transist --home "$H" plugins install --path plugins/device/plugin.yaml
transist --home "$H" workflows install --path plugins/device/workflow.yaml
transist --home "$H" workflows check device_demo@0.1.0 --input "repo_path=$LAB/device" --live
transist --home "$H" workflows run device_demo@0.1.0 --input "repo_path=$LAB/device" --run-ref health
transist --home "$H" runs show health
```

The final run shows `healthy: true` and `restart_count: 0`. Setup also accepts
`failed` (service failed, probe available) and `probe-down` (both unavailable).
`python3 -B plugins/device/demo.py restore-probe "$LAB/device"` only restores the
probe. To reset, create a new workspace. `demo.py` runs from the source checkout;
it is not part of the installed plugin.
