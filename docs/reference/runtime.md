<!-- Written by scripts/docs.py. Change the source instead. -->

# Protocol of the runtime

`yantrad` listens on the Unix socket `run/yantrad.sock` in the YantraStack folder. Each message is one line of JSON-RPC 2.0, at most 8 MB. The SDKs, the command line and the API all use it. Only the owner of the folder can open the socket, and every connection signs in with a token first: the administrator token in `run/admin.token`, which is new after each start, or the token that an application gets for one run.

```json
{"jsonrpc": "2.0", "id": 1, "method": "session.open", "params": {"token": "…"}}
{"jsonrpc": "2.0", "id": 2, "method": "tasks.run", "params": {"device": "sim-arm-01", "capability": "arm.home"}}
```

An error has a code that programs can rely on, a message for people, and details: `{"code": -32000, "message": "…", "data": {"code": "DEVICE_OFFLINE", "details": {…}}}`. Requests are answered in the order in which they are ready, not in which they were sent.

| Method | Permission | Parameters | What it does |
|---|---|---|---|
| `session.open` | – | `token` | Signs in. The first call of every connection. Answers with name, role and version. |
| `session.whoami` | any session | – | Name, role and grants of this session. |
| `system.status` | `system.read` | – | Version, uptime, memory, number of devices, tasks and applications, and whether physical motion is allowed. |
| `system.methods` | `system.read` | – | The names of these methods. |
| `system.doctor` | `system.read` | – | Checks of the installation, each with a result and a message. |
| `system.stop` | `system.admin` | – | Stops the runtime in order: tasks are cancelled, machines brought to rest, applications ended. |
| `config.list` | `config.read` | – | Every setting with its value, default, limits and explanation. See [settings](settings.md). |
| `config.set` | `config.write` | `key`, `value` | Changes one setting. Turning off physical motion disarms every machine. |
| `logs.tail` | `logs.read` | `limit`, `component`, `level` | The newest lines of the log. |
| `audit.list` | `audit.read` | `limit`, `before` | Who changed what, newest first. |
| `events.recent` | `events.read` | `topic`, `limit`, `before` | Recorded events, newest first. `*` stands for anything. Whoever may read tasks may read `task.*`. |
| `events.subscribe` | `events.read` | `topic` | Sends each new event as the notification `event`, until `streams.close`. |
| `streams.close` | any session | `stream` | Ends a subscription. |
| `drivers.list` | `drivers.read` | – | Installed drivers with their manifests and why one cannot be used. |
| `drivers.get` | `drivers.read` | `name` | One driver. |
| `drivers.rescan` | `devices.manage` | – | Looks for new drivers. |
| `devices.list` | `devices.read` | – | Every device with descriptor, capabilities, state, commissioning and fault. |
| `devices.get` | `devices.read` | `device` | One device. |
| `devices.discover` | `devices.read` | – | USB devices, and which driver knows them. |
| `devices.add` | `devices.manage` | `device`, `driver`, `config`, `auto_connect` | Registers a device. Hardware is connected when somebody asks for it, or at the next start with auto_connect. |
| `devices.remove` | `devices.manage` | `device` | Forgets a device. |
| `devices.connect` | `devices.control` | `device` | Starts the driver and connects. |
| `devices.disconnect` | `devices.control` | `device` | Ends the driver. Running tasks are stopped first. |
| `devices.read` | `devices.read` | `device`, `channels` | The present state, measured by the driver. |
| `devices.query` | `devices.read` | `device`, `name`, `params` | Something larger or rarer than the state, such as `camera`, `scene`, `map` or `locations`. |
| `devices.watch` | `devices.read` | `device`, `hz` | Sends the state as the notification `telemetry`, 0.1 to 60 times a second. |
| `devices.commission` | `devices.commission` | `device`, `record` | Records that a person has checked a physical machine. See [safety](../safety.md). |
| `devices.arm` | `devices.arm` | `device`, `ttl_s` | Allows a commissioned machine to move for a limited time. |
| `devices.disarm` | `devices.control` | `device` | Takes that back at once, and stops what moves. |
| `resources.list` | `devices.read` | – | Who uses which part of which machine. |
| `resources.lease` | `resources.lease` | `resource`, `ttl_s` | Reserves a part, such as `sim-arm-01/motion`, so that nobody else can use it. |
| `resources.release` | `resources.lease` | `resource` | Gives it back. |
| `tasks.check` | `tasks.run` | `device`, `capability`, `args` | Asks whether this would be possible, without creating a task. |
| `tasks.create` | `tasks.run` | `device`, `capability`, `args`, `timeout_ms`, `priority`, `on_busy`, `while_connected` | Creates a task. Nothing moves. With `while_connected` it is cancelled when this connection ends. |
| `tasks.plan` | the task's owner | `task` | Lets the driver check it against the machine as it is now. The plan has a basis that a start can insist on. |
| `tasks.start` | `tasks.run` | `task`, `basis`, `issued_at` | Checks it again and starts it. A physical task needs `issued_at`, the time of the decision in milliseconds. |
| `tasks.run` | `tasks.run` | like tasks.create and tasks.start | Both in one. |
| `tasks.steer` | `tasks.run` | `task`, `set_points`, `issued_at` | New aims for a task that can be steered. It stops when they stop coming. |
| `tasks.cancel` | `tasks.cancel` | `task`, `reason` | Asks for a stop and answers at once. The task has ended when `tasks.wait` says so. |
| `tasks.pause` | `tasks.cancel` | `task` | Holds a task that can pause. |
| `tasks.resume` | `tasks.cancel` | `task` | Lets it go on. |
| `tasks.get` | `tasks.read` | `task` | One task with every change of its state. |
| `tasks.list` | `tasks.read` | `device`, `state`, `owner`, `active`, `limit`, `before` | Tasks, newest first. |
| `tasks.wait` | `tasks.read` | `task`, `timeout_ms` | Answers when the task has ended, or with its present state after the time. |
| `apps.list` | `apps.read` | – | Installed applications. |
| `apps.get` | `apps.read` | `app` | One application with its newest 20 runs. |
| `apps.install` | `apps.manage` | `name`, `version`, `path`, `manifest` | Registers an unpacked application. Packages are checked and unpacked before by `yantra apps install` or the API. |
| `apps.uninstall` | `apps.manage` | `app` | Forgets it. Its files are deleted afterwards by `yantra apps uninstall` or the API, its data only on request. |
| `apps.start` | `apps.control` | `app`, `device`, `args` | Starts it in its sandbox. |
| `apps.stop` | `apps.control` | `app` | Ends it, and cancels what it started. |
| `apps.logs` | `logs.read` | `app`, `limit` | What it wrote. |

## Roles

| Role | May |
|---|---|
| admin | `*` |
| operator | `*.read`, `devices.control`, `devices.arm`, `tasks.run`, `tasks.cancel`, `apps.control`, `resources.lease` |
| viewer | `*.read` |

An application has exactly the permissions that its manifest asks for and that a person accepted at the installation.
