<!-- Written by scripts/docs.py. Change the source instead. -->

# Settings

Read and change them with `yantra config`, in Studio under Settings, or in `config.json` in the YantraStack folder while the runtime does not run. Safety settings ask for confirmation, and turning them on is written into the audit log.

| Setting | Meaning | Default | Limits | Takes effect |
|---|---|---|---|---|
| `runtime.log_level` | Smallest severity written to the log: debug, info, warning or error. | `"info"` | – | at once |
| `runtime.heartbeat_ms` | How often each connected driver is asked for its status. | `1000` | 100 to 60000 | at the next start |
| `runtime.heartbeat_timeout_ms` | A driver that stays silent this long is stopped and its device marked faulted. | `5000` | 200 to 120000 | at once |
| `runtime.cancel_grace_ms` | How long a driver may take to confirm a cancellation before the task is marked faulted. | `3000` | 100 to 60000 | at once |
| `runtime.python` | Python interpreter used for Python drivers and applications. | the Python of the installation | – | at once |
| `runtime.driver_paths` | Extra folders searched for driver packages. | `[]` | – | at the next start |
| `runtime.discovery` | Watch for USB serial devices being plugged in or removed. | `true` | – | at the next start |
| `runtime.event_retention` | Number of system events kept on disk. | `20000` | 100 to 5e+06 | at once |
| `runtime.task_retention_days` | Finished tasks older than this are deleted. | `90` | 1 to 3650 | at once |
| `safety.allow_physical_motion` | Allow commissioned physical devices to be armed. Off by default. | `false` | – | at once |
| `safety.arm_ttl_s` | Longest time a device stays armed before it must be armed again. | `300` | 5 to 3600 | at once |
| `safety.max_command_age_ms` | A start request older than this is refused as stale. | `5000` | 100 to 600000 | at once |
| `apps.allow_unsandboxed` | Run applications without operating-system isolation when no sandbox is available. | `false` | – | at once |
