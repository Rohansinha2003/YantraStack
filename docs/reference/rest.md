<!-- Written by scripts/docs.py. Change the source instead. -->

# REST API

The service (`yantra studio`, or `yantra-api.service` on an installed computer) offers this under `/api/v1`. The same description for tools is in [openapi.json](../../packages/protocols/openapi.json), and a running service gives it at `/api/v1/openapi.json`. Live data comes over the WebSocket `/api/v1/stream`, see [TypeScript SDK](typescript.md); gRPC for robots is described in [robot.proto](../../packages/protocols/yantra/v1/robot.proto).

Sign in with an API token: `Authorization: Bearer yantra_t_…`. Create one with `yantra users token LABEL --role viewer`, or in Studio under Settings. An error has the form `{"error": {"code", "message", "details"}}`: 400 and 422 the request is wrong, 401 not signed in, 403 not allowed, 404 does not exist, 409 not possible right now, 413 too large, 429 too many requests, 503 the runtime or the database does not answer.

Times that are integers count milliseconds since 1970. A value with a unit is an object, see [interfaces](interfaces.md).

## Access

| Request | What it does | Body, or parameters (? may be left out) | Answer |
|---|---|---|---|
| `POST /api/v1/auth/code` | Exchange the one-time code from `yantra studio` for a session. | [Code](#code) | [Me](#me) |
| `POST /api/v1/auth/login` | Sign in with a name and a password. Sets a session cookie. | [Login](#login) | [Me](#me) |
| `POST /api/v1/auth/logout` | End this session. | – | [Done](#done) |
| `GET /api/v1/auth/me` | Who is signed in, and with which role. | – | [Me](#me) |
| `POST /api/v1/auth/password` | Your own password. Ends your other sessions and your API tokens. | [NewPassword](#newpassword) | [Done](#done) |
| `GET /api/v1/auth/tokens` | Your own sessions and API tokens. | – | list of [TokenOut](#tokenout) |
| `POST /api/v1/auth/tokens` | Create an API token for a script. It can have your role or a lower one. | [NewToken](#newtoken) | [CreatedToken](#createdtoken) |
| `DELETE /api/v1/auth/tokens/{token_id}` | End one of your sessions, or make one of your API tokens invalid. | – | [Done](#done) |
| `GET /api/v1/users` | Everyone who may sign in, with role and last sign-in. | – | list of [UserOut](#userout) |
| `POST /api/v1/users` | Name, password and role: viewer, operator or admin. | [NewUser](#newuser) | [UserOut](#userout) |
| `DELETE /api/v1/users/{name}` | Ends the user's sessions and tokens. The last administrator cannot be removed. | – | [Done](#done) |
| `PATCH /api/v1/users/{name}` | Change the role or the password, or lock the account. Ends the user's sessions. | [ChangeUser](#changeuser) | [UserOut](#userout) |

## AI

| Request | What it does | Body, or parameters (? may be left out) | Answer |
|---|---|---|---|
| `GET /api/v1/ai/hardware` | What models can run on here. | – | [AiHardware](#aihardware) |
| `GET /api/v1/ai/models` | Models on this computer, with their purpose, origin and measurements. | – | list of [ModelOut](#modelout) |
| `POST /api/v1/ai/models` | Keep a signed .ymodel file. Send the file as the body of the request. | – | [ModelOut](#modelout) |
| `POST /api/v1/ai/models/{name}/benchmark` | Measure how long the model takes for one picture on this computer, now. | [Benchmark](#benchmark) | [BenchmarkOut](#benchmarkout) |
| `DELETE /api/v1/ai/models/{name}/{version}` | Only models that somebody added can be removed. | – | [Done](#done) |
| `GET /api/v1/ai/proposals` | Requests in words and what became of them, newest first. | `limit`? | list of [ProposalOut](#proposalout) |
| `POST /api/v1/ai/proposals` | Interpret a request, let the device check it, and rehearse it on a copy of the simulation. Nothing moves. | [NewProposal](#newproposal) | [ProposalOut](#proposalout) |
| `GET /api/v1/ai/proposals/{proposal}` | One proposal with its steps, checks, rehearsal and report. | – | [ProposalOut](#proposalout) |
| `POST /api/v1/ai/proposals/{proposal}/reject` | Decide against a proposal. Nothing moves. | – | [ProposalOut](#proposalout) |
| `POST /api/v1/ai/proposals/{proposal}/run` | Approve a proposal in your name and start it. Each step still passes every check of the runtime. | [Decide](#decide) | [ProposalOut](#proposalout) |
| `GET /api/v1/ai/providers` | Who can turn words into steps, and what each one is told. | – | list of [ProviderOut](#providerout) |
| `GET /api/v1/ai/see` | Take a picture and find coloured objects in it, if the camera measures distance. With `model`, a network gives a second opinion on each shape. | `device`, `camera`?, `model`? | [SeenOut](#seenout) |
| `GET /api/v1/ai/settings` | Who interprets requests in words, and with which model. | – | [AiSettings](#aisettings) |
| `PUT /api/v1/ai/settings` | A model server must be in this network. Interpreters outside this computer only get what `GET /ai/providers` says. | [AiSettings](#aisettings) | [AiSettings](#aisettings) |
| `GET /api/v1/ai/track` | Ask again and again to follow objects: each keeps its number while you do. Forgotten after 30 s without a question. | `device`, `camera`? | [TracksOut](#tracksout) |
| `GET /api/v1/credentials` | Which secrets are stored. Their values are never given out. | – | list of [CredentialOut](#credentialout) |
| `DELETE /api/v1/credentials/{name}` | The service that needed it cannot be used until there is a new one. | – | [Done](#done) |
| `PUT /api/v1/credentials/{name}` | Encrypt and keep a secret for an outside service. | [Secret](#secret) | [Done](#done) |

## Applications

| Request | What it does | Body, or parameters (? may be left out) | Answer |
|---|---|---|---|
| `GET /api/v1/apps` | Installed applications and whether they run. | – | list of [AppOut](#appout) |
| `POST /api/v1/apps/packages` | Add a signed .yapp file to the local registry. Send the file as the body of the request. | – | [PackageOut](#packageout) |
| `GET /api/v1/apps/registry` | Applications that can be installed from this computer, without a network. | – | list of [PackageOut](#packageout) |
| `DELETE /api/v1/apps/{name}` | Its data stays on this computer unless `delete_data` is given. | `delete_data`? | [Done](#done) |
| `GET /api/v1/apps/{name}` | One application with its last runs and its installed versions. | – | [AppDetail](#appdetail) |
| `POST /api/v1/apps/{name}/install` | Install a version from the registry of this computer, with the permissions that its manifest asks for. | [InstallApp](#installapp) | [AppOut](#appout) |
| `GET /api/v1/apps/{name}/logs` | The newest lines that the application wrote. | `limit`? | list of string |
| `POST /api/v1/apps/{name}/rollback` | Go back to the version that was installed before. | – | [AppOut](#appout) |
| `POST /api/v1/apps/{name}/start` | Connect the device and start the application in its sandbox. | [StartApp](#startapp) | [AppOut](#appout) |
| `POST /api/v1/apps/{name}/stop` | Ask the application to end. What it started is cancelled. | – | [AppOut](#appout) |
| `POST /api/v1/console/run` | Run a Python program in the application sandbox, with the permissions you choose. One at a time per person. | [RunCode](#runcode) | [AppOut](#appout) |

## Devices

| Request | What it does | Body, or parameters (? may be left out) | Answer |
|---|---|---|---|
| `GET /api/v1/devices` | Every registered device with what it offers and how it is. | – | list of [DeviceOut](#deviceout) |
| `POST /api/v1/devices` | Register a device with a driver. Nothing is connected yet. | [NewDevice](#newdevice) | [DeviceOut](#deviceout) |
| `GET /api/v1/devices/discover` | Boards on USB serial ports and cameras that are there now, and the drivers that may fit. Nothing is opened or switched on. | – | list of [PortOut](#portout) |
| `DELETE /api/v1/devices/{device}` | Forget a device. Its history stays. | – | [Done](#done) |
| `GET /api/v1/devices/{device}` | One device with what it offers and how it is. | – | [DeviceOut](#deviceout) |
| `POST /api/v1/devices/{device}/arm` | Allow a commissioned machine to move for a short time. | [Arm](#arm) | anything |
| `POST /api/v1/devices/{device}/commission` | Record that a person has checked a physical machine. This does not replace a safety assessment. | [Commissioning](#commissioning) | [DeviceOut](#deviceout) |
| `POST /api/v1/devices/{device}/connect` | Start its driver and connect. Nothing moves. | – | [DeviceOut](#deviceout) |
| `POST /api/v1/devices/{device}/diagnose` | Read-only checks. Nothing moves. | – | list of [Check](#check) |
| `POST /api/v1/devices/{device}/disarm` | End the permission to move at once, and stop what moves. This is not an emergency stop. | – | [DeviceOut](#deviceout) |
| `POST /api/v1/devices/{device}/disconnect` | Stop what runs on it and end its driver. | – | [DeviceOut](#deviceout) |
| `GET /api/v1/devices/{device}/history` | Connections, faults and changes of one device. | `before`?, `limit`? | [EventPage](#eventpage) |
| `DELETE /api/v1/devices/{device}/lease` | Give a reservation back before its time is over. | – | anything |
| `POST /api/v1/devices/{device}/lease` | Reserve the device, so that nobody else can move it between your tasks. | [Lease](#lease) | anything |
| `GET /api/v1/devices/{device}/query/{name}` | Ask for something specific: `scene`, `locations`, `frames`, `camera`, `map`, `recordings`, `digital`... Parameters are given in the address. | – | anything |
| `GET /api/v1/devices/{device}/readings` | Stored sensor values. Long periods are summarized as the average, lowest and highest value of each interval. | `minutes`?, `points`? | list of [Series](#series) |
| `GET /api/v1/devices/{device}/state` | The present state, measured by the driver now. | `channels`? | object |
| `GET /api/v1/resources` | Who owns or has reserved which device. | – | anything |

## Drivers

| Request | What it does | Body, or parameters (? may be left out) | Answer |
|---|---|---|---|
| `GET /api/v1/drivers` | Installed drivers, and why one cannot be used here. | – | list of [DriverOut](#driverout) |
| `POST /api/v1/drivers/rescan` | Look for new drivers in the driver folders. | – | list of [DriverOut](#driverout) |
| `POST /api/v1/drivers/{name}/check` | Run the conformance suite on a separate copy of the driver. Operations are only run for simulated drivers. | – | list of [Check](#check) |

## Firmware

| Request | What it does | Body, or parameters (? may be left out) | Answer |
|---|---|---|---|
| `POST /api/v1/devices/{device}/firmware` | Write a package to an Arduino board. The old program is saved first, and the new one has to answer. | [InstallFirmware](#installfirmware) | [DeviceOut](#deviceout) |
| `GET /api/v1/firmware` | Signed packages on this computer. Nothing is downloaded. | – | list of [FirmwareOut](#firmwareout) |
| `POST /api/v1/firmware/packages` | Keep a signed .yfw file. Send the file as the body of the request. This does not touch any board. | – | [FirmwareOut](#firmwareout) |

## Fleet

| Request | What it does | Body, or parameters (? may be left out) | Answer |
|---|---|---|---|
| `GET /api/v1/fleet` | Which fleet this computer belongs to, and how others recognise it. | – | [FleetOut](#fleetout) |
| `POST /api/v1/fleet/codes` | A code with which one computer can join within 15 minutes. | – | [FleetCode](#fleetcode) |
| `POST /api/v1/fleet/commands` | Hands every command out once. Waits for one if there is none yet. | [CollectCommands](#collectcommands) | [CollectedCommands](#collectedcommands) |
| `POST /api/v1/fleet/join` | With a code that a person got from this fleet. | [JoinFleet](#joinfleet) | [Joined](#joined) |
| `POST /api/v1/fleet/leave` | Sent by a computer that no longer wants to report here. | – | [Done](#done) |
| `DELETE /api/v1/fleet/membership` | Stop reporting to the hub. It works without the hub, too. | – | [Done](#done) |
| `PUT /api/v1/fleet/membership` | What the fleet may do on this computer. | [Permit](#permit) | [Membership](#membership) |
| `GET /api/v1/fleet/nodes` | The computers of this fleet, and when each was last heard. | – | list of [NodeSummary](#nodesummary) |
| `DELETE /api/v1/fleet/nodes/{node}` | The computer is no longer accepted. What it reported stays in the history. | – | [Done](#done) |
| `GET /api/v1/fleet/nodes/{node}` | The last reported state of a computer, and its newest tasks, events and commands. | – | [NodeDetail](#nodedetail) |
| `POST /api/v1/fleet/nodes/{node}/commands` | Ask a computer to do something its owner allows. It collects the command itself, usually at once. This is not an emergency stop. | [FleetCommandIn](#fleetcommandin) | [FleetCommandOut](#fleetcommandout) |
| `POST /api/v1/fleet/sync` | What is new on a member. The reply says up to where its journal has arrived. | [FleetReport](#fleetreport) | [Synced](#synced) |

## System

| Request | What it does | Body, or parameters (? may be left out) | Answer |
|---|---|---|---|
| `GET /api/v1/audit` | Who did what on this computer: settings, arming, users, installations. | `actor`?, `before`?, `limit`? | [AuditPage](#auditpage) |
| `GET /api/v1/events` | What happened on this computer. Events of other computers are found under `fleet`. | `topic`?, `severity`?, `source`?, `before`?, `limit`? | [EventPage](#eventpage) |
| `GET /api/v1/logs` | The newest lines of the runtime's log. | `limit`?, `component`?, `level`? | list of object |
| `GET /api/v1/metrics` | Prometheus text format. Give Prometheus an API token with the role viewer. | – | string |
| `GET /api/v1/preferences` | What Studio remembers for you, such as the theme. | – | object |
| `PUT /api/v1/preferences/{key}` | Remember something for you. | [Setting](#setting) | [Done](#done) |
| `GET /api/v1/settings` | Settings of the runtime with value, default, limits and meaning. | – | list of [SettingOut](#settingout) |
| `PUT /api/v1/settings/{key}` | `restart_required` in the list says whether it takes effect at the next start. | [Setting](#setting) | object |
| `GET /api/v1/system` | Versions, the load of this computer, and whether the runtime and the database work. | – | [SystemOut](#systemout) |
| `GET /api/v1/system/backups` | Backups on this computer, newest first. | – | list of [BackupOut](#backupout) |
| `POST /api/v1/system/backups` | Settings, history, applications and their data in one file, without keys and tokens. The runtime may keep running. | – | [BackupOut](#backupout) |
| `DELETE /api/v1/system/backups/{name}` | This cannot be undone. | – | [Done](#done) |
| `GET /api/v1/system/backups/{name}` | The file itself. | – | – |
| `POST /api/v1/system/backups/{name}/restore` | Stop the runtime, put the backup back, and start again. Refused while a task is running. | – | object |
| `GET /api/v1/system/doctor` | Checks of the installation, each with a result and a message. | – | list of [Check](#check) |
| `GET /api/v1/system/network` | The network interfaces of this computer, and where this service can be reached. | – | [NetworkOut](#networkout) |
| `GET /api/v1/system/report` | A ZIP file with logs, settings and device states, without keys and tokens. | – | – |
| `POST /api/v1/system/restart` | Stop the runtime and start it again. Applications end, machines are disconnected, and nothing that ran is repeated. Refused while a task is running. | – | [Done](#done) |
| `POST /api/v1/system/start` | Start the runtime if it is not running. | – | [Done](#done) |
| `GET /api/v1/system/storage` | What takes up space, and for how long records are kept. | – | [StorageOut](#storageout) |
| `PUT /api/v1/system/storage/retention` | How many days records are kept. Older ones are deleted within an hour. | [Retention](#retention) | [Done](#done) |
| `GET /api/v1/system/telemetry` | Processor, memory, disk and network of this computer over time. | `minutes`?, `points`? | list of [Series](#series) |
| `GET /api/v1/system/updates` | The installed version, and the one that can be gone back to. Nothing is downloaded. | – | [UpdatesOut](#updatesout) |
| `POST /api/v1/system/updates` | Upload a signed release (.yup). On a computer that YantraStack manages, it is installed, started and checked at once, and undone if it does not work. Otherwise it is used after the next restart. | – | [UpdateStarted](#updatestarted) |
| `POST /api/v1/system/updates/rollback` | Go back to the release before. | – | [UpdateStarted](#updatestarted) |
| `GET /healthz` | For monitoring. Says nothing about the robots, and needs no sign-in. | – | [Health](#health) |

## Tasks

| Request | What it does | Body, or parameters (? may be left out) | Answer |
|---|---|---|---|
| `GET /api/v1/tasks` | Newest first, one page at a time. | `device`?, `state`?, `owner`?, `active`?, `before`?, `limit`? | [TaskPage](#taskpage) |
| `POST /api/v1/tasks` | Create a task without running it. Plan it next, then start it. | [NewTask](#newtask) | [TaskOut](#taskout) |
| `POST /api/v1/tasks/check` | Ask the machine whether an operation is possible right now. Nothing moves, and no task is created. | [CheckTask](#checktask) | [PlanOut](#planout) |
| `POST /api/v1/tasks/run` | Create and start in one step. The task is validated first and refused if it is not possible. | [RunTask](#runtask) | [TaskOut](#taskout) |
| `GET /api/v1/tasks/{task}` | One task with every change of its state. | – | [TaskOut](#taskout) |
| `POST /api/v1/tasks/{task}/plan` | Check the task against the machine and the scene. `plan.valid` tells whether it is possible. | – | [TaskOut](#taskout) |
| `POST /api/v1/tasks/{task}/start` | Start a task that was created. `simulation` has to say what the machine is, and `basis` can insist on the plan that a person saw. | [StartTask](#starttask) | [TaskOut](#taskout) |
| `POST /api/v1/tasks/{task}/steer` | Update what a running task aims for. Repeat it several times a second; the machine stops when the updates stop. The live stream does the same with less effort. | [SteerTask](#steertask) | [Done](#done) |
| `POST /api/v1/tasks/{task}/{action}` | Stop, pause or continue a task. Cancelling is a controlled stop, not an emergency stop. | – | [TaskOut](#taskout) |

## Objects

### Active

| Field | Type |
|---|---|
| `active` | integer |

### AiHardware

| Field | Type |
|---|---|
| `cpu` | boolean |
| `gpu` | boolean |
| `gpu_provider` | string or null |
| `onnxruntime` | string or null |

### AiSettings

| Field | Type |  |
|---|---|---|
| `claude_model`? | string |  |
| `local_model`? | string |  |
| `local_url`? | string |  |
| `provider`? | one of `offline`, `claude`, `local` |  |
| `share_picture`? | boolean | Also send the camera picture to the provider. |

### AppDetail

| Field | Type |  |
|---|---|---|
| `installed_at` | integer |  |
| `manifest` | [AppManifest](#appmanifest) |  |
| `name` | string |  |
| `run` | [AppRun](#apprun) or null |  |
| `runs` | list of [RunRecord](#runrecord) |  |
| `state` | string |  |
| `version` | string |  |
| `versions` | list of string | Installed versions, oldest first. An earlier one can be used again. |

### AppManifest

| Field | Type |
|---|---|
| `args` | object of [Param](#param) |
| `description` | string |
| `permissions` | list of string |
| `publisher` | string |
| `requires` | [Requires](#requires) |
| `signed_by` | string or null |
| `title` | string |

### AppOut

| Field | Type |
|---|---|
| `installed_at` | integer |
| `manifest` | [AppManifest](#appmanifest) |
| `name` | string |
| `run` | [AppRun](#apprun) or null |
| `state` | string |
| `version` | string |

### AppRun

| Field | Type |
|---|---|
| `cpu_seconds` | number |
| `device` | string |
| `id` | string |
| `memory_bytes` | integer |
| `memory_limit_bytes` | integer |
| `pid` | integer |
| `started_at` | integer |

### Arm

| Field | Type |
|---|---|
| `ttl_s`? | integer |

### AuditOut

| Field | Type |
|---|---|
| `action` | string |
| `actor` | string |
| `at` | date-time |
| `details` | object |
| `id` | integer |
| `outcome` | string |
| `target` | string |

### AuditPage

| Field | Type |
|---|---|
| `items` | list of [AuditOut](#auditout) |
| `next` | integer or null |

### BackupOut

| Field | Type |
|---|---|
| `created_at` | integer |
| `name` | string |
| `reason` | string |
| `size_bytes` | integer |
| `version` | string |

### Benchmark

| Field | Type |
|---|---|
| `device`? | one of `cpu`, `gpu` |
| `runs`? | integer |
| `version`? | string |

### BenchmarkOut

| Field | Type |
|---|---|
| `device` | string |
| `first_ms` | number |
| `median_ms` | number |
| `p95_ms` | number |
| `provider` | string |
| `runs` | integer |

### Capability

| Field | Type |
|---|---|
| `description` | string |
| `exclusive` | list of string |
| `name` | string |
| `one_of` | list of list of string |
| `params` | object of [Param](#param) |
| `pausable` | boolean |
| `physical_motion` | boolean |
| `steering` | [Steering](#steering) or null |

### ChangeUser

| Field | Type |
|---|---|
| `disabled`? | boolean or null |
| `password`? | string or null |
| `role`? | one of `viewer`, `operator`, `admin` or null |

### Check

| Field | Type |
|---|---|
| `check` | string |
| `message` | string |
| `result` | one of `ok`, `warn`, `fail`, `skip` |

### CheckTask

| Field | Type |
|---|---|
| `args`? | object |
| `capability` | string |
| `device` | string |

### Code

| Field | Type |
|---|---|
| `code` | string |

### CollectCommands

| Field | Type |
|---|---|
| `results`? | list of [CommandResult](#commandresult) |
| `wait_s`? | number |

### CollectedCommand

| Field | Type |
|---|---|
| `by` | string |
| `expires_at` | integer |
| `id` | string |
| `method` | string |
| `params` | object |

### CollectedCommands

| Field | Type |
|---|---|
| `commands` | list of [CollectedCommand](#collectedcommand) |
| `now` | integer |

### CommandResult

| Field | Type |
|---|---|
| `id` | string |
| `result` | object |
| `state` | one of `done`, `refused`, `expired` |

### Commissioning

Statements by a person who has checked the machine. All of them are needed.

| Field | Type |
|---|---|
| `approved_by` | string |
| `emergency_stop_tested` | boolean |
| `limits_reviewed` | boolean |
| `notes`? | string |
| `risk_assessment_done` | boolean |

### CreatedToken

| Field | Type |  |
|---|---|---|
| `id` | string |  |
| `label` | string |  |
| `role` | one of `viewer`, `operator`, `admin` |  |
| `token` | string | Shown once. Only a hash is stored. |

### CredentialOut

| Field | Type |
|---|---|
| `name` | string |
| `stored` | boolean |
| `stored_at` | date-time or null |
| `stored_by` | string or null |
| `title` | string |

### DatabaseState

| Field | Type |  |
|---|---|---|
| `behind` | string | Why the history is not up to date. Empty when it is. |
| `engine` | string |  |

### Decide

| Field | Type |  |
|---|---|---|
| `simulation` | boolean | True for a simulated device, false for hardware. A mismatch is refused. |

### DeviceOut

| Field | Type |
|---|---|
| `armed_by` | string or null |
| `armed_until` | integer or null |
| `auto_connect` | boolean |
| `capabilities` | list of [Capability](#capability) |
| `commissioning` | object or null |
| `config` | object |
| `descriptor` | object or null |
| `driver` | string |
| `driver_version` | string or null |
| `fault` | [Fault](#fault) or null |
| `id` | string |
| `interfaces` | list of string |
| `last_seen_at` | integer or null |
| `link` | one of `offline`, `starting`, `online`, `faulted`, `reconnecting` or string |
| `simulated` | boolean |
| `status` | object or null |

### Done

| Field | Type |
|---|---|
| `done` | string |

### DriverOut

| Field | Type |
|---|---|
| `capabilities` | list of string |
| `compatible` | boolean |
| `config` | object of [Param](#param) |
| `description` | string |
| `devices` | list of string |
| `interfaces` | list of string |
| `name` | string |
| `path` | string |
| `platforms` | list of string |
| `problems` | list of string |
| `protocol` | integer |
| `publisher` | string |
| `runtime` | string |
| `simulated` | boolean |
| `version` | string |

### EventOut

| Field | Type |
|---|---|
| `at` | date-time |
| `data` | object |
| `id` | integer |
| `severity` | string |
| `source` | string |
| `topic` | string |

### EventPage

| Field | Type |  |
|---|---|---|
| `items` | list of [EventOut](#eventout) |  |
| `next` | integer or null | Pass as 'before' to get the next page. |

### Exit

| Field | Type |
|---|---|
| `text` | string |

### Fault

| Field | Type |
|---|---|
| `code` | string |
| `message` | string |

### FirmwareOut

| Field | Type |
|---|---|
| `board` | string |
| `processor` | string |
| `sha256` | string |
| `signed_by` | string |
| `source` | string |
| `version` | string |

### FleetCode

| Field | Type |
|---|---|
| `code` | string |
| `expires_at` | date-time |

### FleetCommandIn

| Field | Type |  |
|---|---|---|
| `lasts_s`? | integer | If the computer cannot be reached within this time, it is never carried out. |
| `method` | one of `stop_all`, `tasks.cancel`, `tasks.run`, `apps.start`, `apps.stop`, `devices.connect`, `devices.disconnect`, `devices.disarm` |  |
| `params`? | object |  |

### FleetCommandOut

| Field | Type |  |
|---|---|---|
| `created_at` | date-time |  |
| `expires_at` | date-time |  |
| `finished_at` | date-time or null |  |
| `id` | string |  |
| `method` | string |  |
| `params` | object |  |
| `requested_by` | string |  |
| `result` | object or null |  |
| `state` | one of `waiting`, `delivered`, `done`, `refused`, `expired`, `unanswered` | 'unanswered': it was handed over, and nobody knows whether it was carried out. |

### FleetOut

| Field | Type |  |
|---|---|---|
| `certificate` | string or null | SHA-256 of the certificate of this service. A computer that joins checks it. |
| `membership` | [Membership](#membership) or null |  |
| `reachable` | boolean | False if this service only listens for this computer itself. |

### FleetReport

| Field | Type |  |
|---|---|---|
| `allow` | one of `watch`, `stop`, `operate` |  |
| `apps`? | list of object or null | As from `apps`. Only when something changed. |
| `audit`? | list of [ReportedAudit](#reportedaudit) |  |
| `devices`? | list of object or null | As from `devices`. Only when something changed. |
| `drivers`? | list of object or null | As from `drivers`. Only when something changed. |
| `events`? | list of [ReportedEvent](#reportedevent) |  |
| `platform` | string |  |
| `problem`? | string |  |
| `status`? | [ReportedStatus](#reportedstatus) or null |  |
| `tasks`? | list of object | As from `tasks`: those that began, changed or ended. |
| `telemetry`? | list of [Measurement](#measurement) |  |

### Health

| Field | Type |
|---|---|
| `database` | boolean |
| `ok` | boolean |
| `runtime` | boolean |

### HostLoad

| Field | Type |
|---|---|
| `cpu_percent` | number |
| `disk_free_bytes` | integer |
| `disk_total_bytes` | integer |
| `memory_total_bytes` | integer |
| `memory_used_bytes` | integer |
| `network_received_bytes` | integer |
| `network_sent_bytes` | integer |

### InstallApp

| Field | Type |
|---|---|
| `version`? | string or null |

### InstallFirmware

Writing replaces the program on the board, so the person has to say so.

| Field | Type |
|---|---|
| `board` | string |
| `confirm` | boolean |
| `version` | string |

### Interface

| Field | Type |  |
|---|---|---|
| `addresses` | list of string |  |
| `name` | string |  |
| `speed_mbps` | integer or null | As the operating system reports it. Many wireless adapters report nothing. |
| `up` | boolean |  |

### JoinFleet

Sent by a computer that wants to be part of this fleet.

| Field | Type |  |
|---|---|---|
| `allow`? | one of `watch`, `stop`, `operate` | What its owner lets the fleet do there. |
| `code` | string | Shown once, in Studio under Fleet or by `yantra fleet code`. |
| `name` | string |  |
| `platform`? | string |  |
| `public_key` | string | Ed25519, base64. Every later request is signed with its private half. |
| `version`? | string |  |

### Joined

| Field | Type |
|---|---|
| `hub` | string |
| `node` | string |
| `now` | integer |

### LastUpdate

| Field | Type |
|---|---|
| `at` | integer |
| `error` | string or null |
| `now` | string or null |
| `ok` | boolean |
| `version` | string or null |

### Lease

| Field | Type |
|---|---|
| `ttl_s`? | integer |

### Login

| Field | Type |
|---|---|
| `name` | string |
| `password` | string |

### Me

| Field | Type |
|---|---|
| `kind` | string |
| `name` | string |
| `role` | one of `viewer`, `operator`, `admin` |

### Measurement

| Field | Type |
|---|---|
| `at` | integer |
| `metric` | string |
| `value` | number |

### Membership

What this computer reports to, if it is a member of another computer's fleet.

| Field | Type |  |
|---|---|---|
| `allow` | one of `watch`, `stop`, `operate` |  |
| `connected` | boolean |  |
| `hub` | string |  |
| `hub_name` | string |  |
| `last_contact_at` | integer or null |  |
| `message` | string |  |
| `name` | string | The name of this computer in that fleet. |

### ModelOut

| Field | Type |
|---|---|
| `bytes` | integer |
| `description` | string |
| `labels` | list of string |
| `license` | string |
| `measured` | object |
| `name` | string |
| `signed_by` | string or null |
| `source` | one of `bundled`, `added` |
| `task` | string |
| `title` | string |
| `training` | object |
| `version` | string |

### NetworkOut

| Field | Type |  |
|---|---|---|
| `address` | string | Where this service was reached for this request. |
| `interfaces` | list of [Interface](#interface) |  |
| `name` | string | The name of this computer. |
| `only_this_computer` | boolean |  |

### NewDevice

| Field | Type |
|---|---|
| `auto_connect`? | boolean |
| `config`? | object |
| `driver` | string |
| `id` | string |

### NewPassword

| Field | Type |  |
|---|---|---|
| `current`? | string | Empty if no password was set yet. |
| `new` | string |  |

### NewProposal

| Field | Type |  |
|---|---|---|
| `device` | string |  |
| `provider`? | one of `offline`, `claude`, `local` or string | Who interprets the words. Empty for the one chosen in the settings. |
| `text` | string |  |

### NewTask

| Field | Type |
|---|---|
| `args`? | object |
| `capability` | string |
| `device` | string |
| `on_busy`? | one of `queue`, `reject` |
| `timeout_s`? | number |

### NewToken

| Field | Type |
|---|---|
| `days`? | integer |
| `label` | string |
| `role`? | one of `viewer`, `operator`, `admin` |

### NewUser

| Field | Type |
|---|---|
| `name` | string |
| `password` | string |
| `role`? | one of `viewer`, `operator`, `admin` |

### NodeApp

| Field | Type |
|---|---|
| `name` | string |
| `state` | string |
| `title` | string |
| `version` | string |

### NodeDetail

| Field | Type |
|---|---|
| `apps` | list of [NodeApp](#nodeapp) |
| `commands` | list of [FleetCommandOut](#fleetcommandout) |
| `computer` | [NodeOut](#nodeout) |
| `devices` | list of [NodeDevice](#nodedevice) |
| `events` | list of [EventOut](#eventout) |
| `measurements` | object of number |
| `tasks` | list of [NodeTask](#nodetask) |

### NodeDevice

| Field | Type |
|---|---|
| `armed_until` | date-time or null |
| `capabilities` | list of [Capability](#capability) |
| `driver` | string |
| `health` | string |
| `id` | string |
| `link` | string |
| `manufacturer` | string |
| `model` | string |
| `simulated` | boolean |

### NodeOut

| Field | Type |  |
|---|---|---|
| `allow` | one of `watch`, `stop`, `operate` |  |
| `enrolled_at` | date-time |  |
| `id` | string |  |
| `last_seen_at` | date-time or null |  |
| `local` | boolean |  |
| `name` | string |  |
| `online` | boolean | It reported within the last 20 seconds. |
| `platform` | string |  |
| `problem` | string |  |
| `version` | string |  |

### NodeSummary

| Field | Type |  |
|---|---|---|
| `active_tasks` | integer |  |
| `allow` | one of `watch`, `stop`, `operate` |  |
| `armed` | integer |  |
| `devices` | integer |  |
| `enrolled_at` | date-time |  |
| `faulted` | integer |  |
| `hardware` | integer | Devices that are not simulated. |
| `id` | string |  |
| `last_seen_at` | date-time or null |  |
| `local` | boolean |  |
| `name` | string |  |
| `online` | boolean | It reported within the last 20 seconds. |
| `online_devices` | integer |  |
| `platform` | string |  |
| `problem` | string |  |
| `version` | string |  |

### NodeTask

| Field | Type |
|---|---|
| `capability` | string |
| `created_at` | date-time |
| `device` | string |
| `error` | string or null |
| `finished_at` | date-time or null |
| `id` | string |
| `owner` | string |
| `simulated` | boolean |
| `state` | string |

### Online

| Field | Type |
|---|---|
| `online` | integer |
| `total` | integer |

### PackageOut

| Field | Type |
|---|---|
| `description` | string |
| `installed_version` | string or null |
| `name` | string |
| `permissions` | list of string |
| `publisher` | string |
| `requires` | [Requires](#requires) |
| `signed_by` | string or null |
| `source` | one of `bundled`, `registry` |
| `title` | string |
| `version` | string |

### Param

One argument: of a capability, an application or a driver's settings.

| Field | Type |
|---|---|
| `default` | string or number or boolean or null |
| `enum` | list of string or number or null |
| `frame` | string or null |
| `help` | string or null |
| `length` | integer or null |
| `max` | number or list of number or null |
| `min` | number or list of number or null |
| `required` | boolean |
| `type` | one of `number`, `integer`, `boolean`, `string`, `vector3`, `numbers` |
| `unit` | string or null |

### Permit

| Field | Type |
|---|---|
| `allow` | one of `watch`, `stop`, `operate` |

### PlanOut

What the device answered. Its driver may add more, such as `tool_path` and `stages`.

| Field | Type |  |
|---|---|---|
| `basis` | string | Identifies the scene that was looked at. Give it when starting, and a changed scene is refused. |
| `duration_s` | number or null |  |
| `issues` | list of object | Why it is not possible: code, message and the argument it is about. |
| `valid` | boolean |  |

### Platform

| Field | Type |
|---|---|
| `machine` | string |
| `name` | string |
| `python` | string |
| `release` | string |
| `system` | string |

### Point

| Field | Type |
|---|---|
| `at` | date-time |
| `high` | number |
| `low` | number |
| `value` | number |

### PortMatch

| Field | Type |
|---|---|
| `driver` | string |
| `name` | string |

### PortOut

A USB serial port or a camera, the drivers that may fit, and the device that already uses it.

| Field | Type |
|---|---|
| `device` | string or null |
| `kind` | one of `serial`, `camera` |
| `matches` | list of [PortMatch](#portmatch) |
| `path` | string |
| `product` | string or null |

### ProposalOut

| Field | Type |
|---|---|
| `approved_at` | integer or null |
| `approved_by` | string |
| `asked_by` | string |
| `at` | integer |
| `device` | string |
| `finished_at` | integer or null |
| `id` | string |
| `message` | string |
| `provider` | string |
| `rehearsed` | boolean |
| `report` | string |
| `seen` | list of object |
| `simulated` | boolean |
| `state` | one of `ready`, `question`, `answered`, `impossible`, `running`, `completed`, `failed`, `rejected`, `expired` |
| `steps` | list of [StepOut](#stepout) |
| `text` | string |

### ProviderOut

| Field | Type |  |
|---|---|---|
| `name` | one of `offline`, `claude`, `local` |  |
| `note` | string |  |
| `ready` | boolean |  |
| `sends` | string | What leaves this computer. |
| `title` | string |  |

### Quantity

| Field | Type |
|---|---|
| `frame` | string |
| `unit` | string |
| `value` | anything |

### ReportedAudit

| Field | Type |
|---|---|
| `action` | string |
| `actor` | string |
| `at` | integer |
| `details` | object |
| `id` | integer |
| `outcome` | string |
| `target` | string |

### ReportedEvent

| Field | Type |
|---|---|
| `at` | integer |
| `data` | object |
| `id` | integer |
| `severity` | string |
| `source` | string |
| `topic` | string |

### ReportedStatus

| Field | Type |
|---|---|
| `version` | string |

### Requires

What a machine must have for an application.

| Field | Type |
|---|---|
| `capabilities` | list of string |
| `interfaces` | list of string |

### Retention

Days.

| Field | Type |
|---|---|
| `audit` | integer |
| `events` | integer |
| `readings` | integer |
| `tasks` | integer |
| `telemetry` | integer |

### RunCode

| Field | Type |
|---|---|
| `args`? | object |
| `code` | string |
| `device`? | string |
| `permissions`? | list of string |

### RunDetails

| Field | Type |
|---|---|
| `device` | string or null |
| `exit` | [Exit](#exit) or null |
| `peak_memory_bytes` | integer or null |

### RunRecord

| Field | Type |
|---|---|
| `details` | [RunDetails](#rundetails) |
| `finished_at` | integer or null |
| `id` | string |
| `outcome` | string or null |
| `started_at` | integer |
| `version` | string |

### RunTask

| Field | Type |  |
|---|---|---|
| `args`? | object |  |
| `capability` | string |  |
| `device` | string |  |
| `on_busy`? | one of `queue`, `reject` |  |
| `simulation` | boolean | True for a simulated device, false for hardware. A mismatch is refused. |
| `timeout_s`? | number |  |

### RuntimeStatus

| Field | Type |
|---|---|
| `cpu_seconds` | number |
| `devices` | [Online](#online) |
| `memory_bytes` | integer |
| `pid` | integer |
| `safety` | [SafetyState](#safetystate) |
| `started_at` | integer |
| `tasks` | [Active](#active) |
| `uptime_s` | number |
| `version` | string |

### SafetyState

| Field | Type |  |
|---|---|---|
| `armed` | list of string | Machines that may move now. |
| `physical_motion_allowed` | boolean |  |

### Secret

| Field | Type |
|---|---|
| `secret` | string |

### SeenObject

| Field | Type |  |
|---|---|---|
| `box` | list of integer | x, y, width and height in the picture |
| `colour` | string |  |
| `confidence` | number | How well colour and outline fit, from 0 to 1. Not a probability. |
| `label` | string |  |
| `model_says` | string or null |  |
| `model_score` | number or null |  |
| `position` | [Quantity](#quantity) |  |
| `shape` | string |  |
| `size` | [Quantity](#quantity) |  |

### SeenOut

| Field | Type |  |
|---|---|---|
| `camera` | string |  |
| `classify_ms` | number or null |  |
| `depth` | boolean | Whether the camera measures distance. Without it nothing can be located, and no objects are looked for. |
| `detect_ms` | number |  |
| `device` | string |  |
| `height` | integer |  |
| `image` | string | JPEG, base64 |
| `objects` | list of [SeenObject](#seenobject) |  |
| `simulated` | boolean |  |
| `width` | integer |  |

### Series

| Field | Type |
|---|---|
| `name` | string |
| `points` | list of [Point](#point) |
| `quality` | string |
| `unit` | string |

### Setting

| Field | Type |
|---|---|
| `value` | anything |

### SettingOut

| Field | Type |
|---|---|
| `help` | string |
| `key` | string |
| `value` | anything |

### StartApp

| Field | Type |
|---|---|
| `args`? | object |
| `device`? | string |

### StartTask

| Field | Type |  |
|---|---|---|
| `basis`? | string | From the plan that was reviewed. The start is refused if the scene has changed since. |
| `issued_at`? | integer or null | When the person pressed start, in ms since 1970. Old requests are refused. |
| `simulation` | boolean | True for a simulated device, false for hardware. A mismatch is refused. |

### SteerTask

| Field | Type |  |
|---|---|---|
| `issued_at` | integer | When they were decided, in ms since 1970 by the clock of this computer. Set-points older than `steering.timeout_ms` are refused. |
| `set_points` | object | As the capability describes under `steering`, for example a speed and a turn rate. |

### Steering

What can be updated while the operation runs. The machine stops when no update has come for `timeout_ms`.

| Field | Type |
|---|---|
| `one_of` | list of list of string |
| `params` | object of [Param](#param) |
| `timeout_ms` | integer |

### StepOut

| Field | Type |  |
|---|---|---|
| `action` | string |  |
| `args` | object |  |
| `capability` | string |  |
| `confirmed` | boolean or null | Whether the camera sees the object at its place afterwards. Null when it cannot tell. |
| `duration_s` | number or null |  |
| `error` | [TaskError](#taskerror) or null |  |
| `object` | string |  |
| `place` | string |  |
| `plan` | object or null |  |
| `rehearsal` | object or null |  |
| `result` | anything or null |  |
| `state` | string |  |
| `task` | string or null |  |
| `text` | string |  |

### StorageOut

| Field | Type |
|---|---|
| `disk_free_bytes` | integer |
| `disk_total_bytes` | integer |
| `folder` | string |
| `parts` | list of [StoragePart](#storagepart) |
| `retention_days` | [Retention](#retention) |

### StoragePart

| Field | Type |
|---|---|
| `bytes` | integer |
| `name` | one of `history`, `logs`, `applications`, `models`, `backups`, `other` |

### Synced

| Field | Type |
|---|---|
| `audit_cursor` | integer |
| `event_cursor` | integer |
| `now` | integer |

### SystemOut

| Field | Type |  |
|---|---|---|
| `database` | [DatabaseState](#databasestate) |  |
| `host` | [HostLoad](#hostload) |  |
| `platform` | [Platform](#platform) |  |
| `runtime` | [RuntimeStatus](#runtimestatus) or null | None when the runtime is not running. |
| `studio` | boolean |  |
| `version` | string |  |

### TaskError

| Field | Type |
|---|---|
| `code` | string |
| `details` | object |
| `message` | string |

### TaskOut

| Field | Type |  |
|---|---|---|
| `args` | object |  |
| `capability` | string |  |
| `created_at` | integer |  |
| `device` | string |  |
| `error` | [TaskError](#taskerror) or null |  |
| `finished_at` | integer or null |  |
| `id` | string |  |
| `owner` | string |  |
| `plan` | object or null |  |
| `progress` | number |  |
| `result` | anything or null |  |
| `simulated` | boolean |  |
| `stage` | string |  |
| `started_at` | integer or null |  |
| `state` | one of `created`, `validating`, `queued`, `running`, `paused`, `completed`, `failed`, `cancelled`, `faulted` |  |
| `timeout_ms` | integer |  |
| `transitions` | list of [Transition](#transition) or null | The course of the task. Only when one task is requested. |

### TaskPage

| Field | Type |
|---|---|
| `items` | list of [TaskOut](#taskout) |
| `next` | string or null |

### TokenOut

| Field | Type |
|---|---|
| `created_at` | date-time |
| `current` | boolean |
| `expires_at` | date-time |
| `id` | string |
| `kind` | string |
| `label` | string |
| `last_used_at` | date-time or null |
| `role` | one of `viewer`, `operator`, `admin` |

### TrackOut

| Field | Type |  |
|---|---|---|
| `box` | list of integer | x, y, width and height in the picture |
| `colour` | string |  |
| `confidence` | number | How well colour and outline fit, from 0 to 1. Not a probability. |
| `hidden_s` | number | How long it has not been seen. Its position is then an expectation. |
| `id` | integer |  |
| `label` | string |  |
| `position` | [Quantity](#quantity) |  |
| `seen_for_s` | number |  |
| `shape` | string |  |
| `size` | [Quantity](#quantity) |  |
| `velocity` | [Quantity](#quantity) |  |

### TracksOut

| Field | Type |
|---|---|
| `camera` | string |
| `device` | string |
| `simulated` | boolean |
| `time_s` | number |
| `tracks` | list of [TrackOut](#trackout) |

### Transition

| Field | Type |
|---|---|
| `at` | integer |
| `from_state` | string |
| `reason` | string |
| `seq` | integer |
| `to_state` | string |

### UpdateStarted

| Field | Type |
|---|---|
| `previous` | string or null |
| `version` | string or null |
| `working` | boolean |

### UpdatesOut

| Field | Type |
|---|---|
| `current` | string or null |
| `last` | [LastUpdate](#lastupdate) or null |
| `managed` | boolean |
| `previous` | string or null |
| `source_checkout` | boolean |
| `version` | string |
| `working` | boolean |

### UserOut

| Field | Type |
|---|---|
| `created_at` | date-time |
| `disabled` | boolean |
| `has_password` | boolean |
| `last_login_at` | date-time or null |
| `name` | string |
| `role` | one of `viewer`, `operator`, `admin` |
