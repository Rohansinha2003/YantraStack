<!-- Written by scripts/docs.py. Change the source instead. -->

# Command line

Every command knows `--help`, and with `--json` it prints JSON for programs. Exit codes: 0 done, 1 refused or failed, 2 wrong use, 3 the runtime does not run, 4 the task did not succeed. `yantra completion zsh` (or `bash`, `fish`) prints completion for your shell.

On a computer that was set up with the system image or the installer there are two more: `sudo yantra setup` gives it a name, an account and a network, and `yantra system health` checks the services. See [operating system](../operating-system.md).

| Command |  |
|---|---|
| [`yantra init`](#yantra-init) | create the YantraStack folder |
| [`yantra start`](#yantra-start) | start the runtime |
| [`yantra stop`](#yantra-stop) | stop the runtime and Studio |
| [`yantra status`](#yantra-status) | show what is running |
| [`yantra doctor`](#yantra-doctor) | check the installation |
| [`yantra studio`](#yantra-studio) | open Yantra Studio in the browser |
| [`yantra devices`](#yantra-devices) | list and manage devices |
| [`yantra discover`](#yantra-discover) | find boards and cameras |
| [`yantra connect`](#yantra-connect) | connect a device |
| [`yantra drivers`](#yantra-drivers) | list, check and install drivers |
| [`yantra apps`](#yantra-apps) | install and run applications |
| [`yantra run`](#yantra-run) | run a script, an application, or a yantra/v1 task file |
| [`yantra tasks`](#yantra-tasks) | list, run and stop tasks |
| [`yantra simulate`](#yantra-simulate) | open a simulated robot |
| [`yantra ask`](#yantra-ask) | describe a task in words and review the plan |
| [`yantra see`](#yantra-see) | find objects in a robot's camera picture |
| [`yantra models`](#yantra-models) | manage AI models on this computer |
| [`yantra logs`](#yantra-logs) | show the runtime's log |
| [`yantra monitor`](#yantra-monitor) | watch devices, tasks and events live |
| [`yantra config`](#yantra-config) | read and change settings |
| [`yantra package`](#yantra-package) | build and check application packages |
| [`yantra firmware`](#yantra-firmware) | build and upload Yantra Micro firmware |
| [`yantra new`](#yantra-new) | create an application or driver from a template |
| [`yantra backup`](#yantra-backup) | save and restore settings, history and applications |
| [`yantra users`](#yantra-users) | manage who may sign in to Studio |
| [`yantra fleet`](#yantra-fleet) | watch several computers from one of them |
| [`yantra update`](#yantra-update) | show the version or install a signed update |
| [`yantra completion`](#yantra-completion) | print shell completion code |
| [`yantra version`](#yantra-version) | show versions |

## yantra init

Create the YantraStack folder.

```text
yantra init [--no-virtual]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--no-virtual` | do not register the virtual devices |  |

## yantra start

Start the runtime.

```text
yantra start [--foreground]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--foreground` | stay attached and log to the terminal |  |

## yantra stop

Stop the runtime and Studio.

```text
yantra stop
```

## yantra status

Show what is running.

```text
yantra status
```

## yantra doctor

Check the installation.

```text
yantra doctor [--report FILE.zip]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--report` | also write a diagnostic report |  |

## yantra studio

Open Yantra Studio in the browser.

```text
yantra studio [--port PORT] [--no-browser]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--port` | default: 8787, or a free one if that is taken |  |
| `--no-browser` | only print the address |  |

## yantra devices

List and manage devices.

**devices list**: list registered devices

```text
yantra devices list
```

**devices show**: show one device

```text
yantra devices show DEVICE
```

**devices remove**: forget a device

```text
yantra devices remove DEVICE
```

**devices connect**: connect a device

```text
yantra devices connect DEVICE
```

**devices disconnect**: disconnect a device

```text
yantra devices disconnect DEVICE
```

**devices disarm**: stop allowing motion

```text
yantra devices disarm DEVICE
```

**devices add**: register a device

```text
yantra devices add --driver DRIVER [--set NAME=VALUE] [--no-auto-connect] DEVICE
```

| Argument | Meaning | Choices |
|---|---|---|
| `DEVICE` |  |  |
| `--driver` | see: yantra drivers list |  |
| `--set` | driver setting, such as port=/dev/ttyACM0 or max_speed=0.4m/s |  |
| `--no-auto-connect` | do not connect it when the runtime starts |  |

**devices read**: read its current state

```text
yantra devices read [--query QUERY] [--set NAME=VALUE] DEVICE
```

| Argument | Meaning | Choices |
|---|---|---|
| `DEVICE` |  |  |
| `--query` | ask for something specific, such as digital |  |
| `--set` | parameter of the query, such as pin=7 |  |

**devices watch**: print its state as it changes

```text
yantra devices watch [--hz HZ] DEVICE
```

| Argument | Meaning | Choices |
|---|---|---|
| `DEVICE` |  |  |
| `--hz` | how often a second, 0.1 to 60 (2) |  |

**devices commission**: record that a person has checked a physical machine

```text
yantra devices commission [--yes] [--approved-by NAME] [--notes NOTES] [--emergency-stop-tested] [--limits-reviewed] [--risk-assessment-done] DEVICE
```

| Argument | Meaning | Choices |
|---|---|---|
| `--yes` | confirm without asking |  |
| `DEVICE` |  |  |
| `--approved-by` | who has checked it |  |
| `--notes` | anything the next person should know |  |
| `--emergency-stop-tested` | the independent emergency stop was pressed and it worked |  |
| `--limits-reviewed` | speeds, workspace and payload suit this place |  |
| `--risk-assessment-done` | somebody qualified has assessed the risks |  |

**devices arm**: allow a commissioned machine to move for a short time

```text
yantra devices arm [--yes] [--ttl TTL] DEVICE
```

| Argument | Meaning | Choices |
|---|---|---|
| `--yes` | confirm without asking |  |
| `DEVICE` |  |  |
| `--ttl` | for how many seconds (60) |  |

## yantra discover

Find boards and cameras.

```text
yantra discover
```

## yantra connect

Connect a device.

```text
yantra connect DEVICE
```

## yantra drivers

List, check and install drivers.

**drivers list**: list installed drivers

```text
yantra drivers list
```

**drivers install**: install a driver folder

```text
yantra drivers install [--no-test] PATH
```

| Argument | Meaning | Choices |
|---|---|---|
| `PATH` |  |  |
| `--no-test` | skip the checks |  |

**drivers test**: run the driver checks

```text
yantra drivers test [--set NAME=VALUE] PATH
```

| Argument | Meaning | Choices |
|---|---|---|
| `PATH` |  |  |
| `--set` | driver setting that the checks shall use |  |

## yantra apps

Install and run applications.

**apps list**: list installed applications

```text
yantra apps list
```

**apps install**: install a .yapp package or an application folder

```text
yantra apps install [--allow-unsigned] PATH
```

| Argument | Meaning | Choices |
|---|---|---|
| `PATH` |  |  |
| `--allow-unsigned` | accept it without knowing who made it |  |

**apps show**: show one application

```text
yantra apps show APP
```

**apps stop**: stop an application

```text
yantra apps stop APP
```

**apps rollback**: go back to the previous version

```text
yantra apps rollback APP
```

**apps start**: start an application in the background

```text
yantra apps start [--device DEVICE] APP [NAME=VALUE ...]
```

| Argument | Meaning | Choices |
|---|---|---|
| `APP` |  |  |
| `--device` | the robot or board it shall use |  |
| `NAME=VALUE` | see: yantra apps show APP |  |

**apps logs**: show what an application printed

```text
yantra apps logs [-n LINES] [-f] APP
```

| Argument | Meaning | Choices |
|---|---|---|
| `APP` |  |  |
| `-n, --lines` | how many (50) |  |
| `-f, --follow` | keep printing new lines |  |

**apps uninstall**: remove an application

```text
yantra apps uninstall [--delete-data] APP
```

| Argument | Meaning | Choices |
|---|---|---|
| `APP` |  |  |
| `--delete-data` | also delete what it has stored |  |

## yantra run

Run a script, an application, or a yantra/v1 task file.

```text
yantra run [--yes] [--plan-only] [--device DEVICE] TARGET [NAME=VALUE ...]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--yes` | confirm without asking |  |
| `--plan-only` | check without running |  |
| `TARGET` | file.py, file.yaml, or the name or folder of an application |  |
| `--device` | the robot or board it shall use |  |
| `NAME=VALUE` | arguments of the program |  |

## yantra tasks

List, run and stop tasks.

**tasks list**: list recent tasks

```text
yantra tasks list [--active] [--limit LIMIT]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--active` | only those that wait or run |  |
| `--limit` | how many (20) |  |

**tasks show**: show one task and its history

```text
yantra tasks show TASK
```

**tasks cancel**: stop a task

```text
yantra tasks cancel TASK
```

**tasks pause**: pause a task

```text
yantra tasks pause TASK
```

**tasks resume**: resume a paused task

```text
yantra tasks resume TASK
```

**tasks run**: run one operation

```text
yantra tasks run [--yes] [--plan-only] [--timeout TIMEOUT] DEVICE CAPABILITY [NAME=VALUE ...]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--yes` | confirm without asking |  |
| `--plan-only` | check without running |  |
| `DEVICE` |  |  |
| `CAPABILITY` | such as arm.move_to |  |
| `NAME=VALUE` | such as target=0.1,0,0.2m or yaw=90deg |  |
| `--timeout` | stop it after so many seconds (120) |  |

## yantra simulate

Open a simulated robot.

```text
yantra simulate [--yes] [--plan-only] [--app APP] [--headless] [--port PORT] [--no-browser] [DEVICE] [NAME=VALUE ...]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--yes` | confirm without asking |  |
| `--plan-only` | check without running |  |
| `DEVICE` |  |  |
| `--app` | application folder or name to run on it |  |
| `--headless` | do not open Studio |  |
| `--port` | default: 8787, or a free one if that is taken |  |
| `--no-browser` | only print the address |  |
| `NAME=VALUE` | arguments of the application |  |

## yantra ask

Describe a task in words and review the plan.

```text
yantra ask [--yes] [--device DEVICE] [--provider {offline,claude,local}] [--share-picture] [--hardware] TEXT
```

| Argument | Meaning | Choices |
|---|---|---|
| `--yes` | confirm without asking |  |
| `TEXT` | for example: put the red box on the second shelf |  |
| `--device` | which robot shall do it (sim-arm-01) |  |
| `--provider` | who interprets the words: rules on this computer (default), Claude, or a model server on this computer | offline, claude, local |
| `--share-picture` | also send the camera picture to the provider |  |
| `--hardware` | confirm that a physical machine may move |  |

## yantra see

Find objects in a robot's camera picture.

```text
yantra see [--camera CAMERA] [--model MODEL] [--save FILE.png] [DEVICE]
```

| Argument | Meaning | Choices |
|---|---|---|
| `DEVICE` |  |  |
| `--camera` | which of its cameras (the one above the scene, or the only one) |  |
| `--model` | also ask a model for the shapes, such as shapes |  |
| `--save` | keep the picture with the results drawn into it |  |

## yantra models

Manage AI models on this computer.

**models list**: list models

```text
yantra models list
```

**models show**: what a model is, and how it was trained and measured

```text
yantra models show MODEL
```

**models benchmark**: measure its speed on this computer

```text
yantra models benchmark [--runs RUNS] [--processor {cpu,gpu}] MODEL
```

| Argument | Meaning | Choices |
|---|---|---|
| `MODEL` |  |  |
| `--runs` | how many pictures (200) |  |
| `--processor` | where it shall run (cpu) | cpu, gpu |

**models package**: make a signed .ymodel package from a folder with model.json

```text
yantra models package [-o FILE] [--key KEY] PATH
```

| Argument | Meaning | Choices |
|---|---|---|
| `PATH` |  |  |
| `-o, --output` | where to write it (this folder) |  |
| `--key` | signing key, see: yantra package key (developer) |  |

**models add**: add a .ymodel package

```text
yantra models add [--allow-unsigned] PATH
```

| Argument | Meaning | Choices |
|---|---|---|
| `PATH` |  |  |
| `--allow-unsigned` | accept it without knowing who made it |  |

**models remove**: remove a model that was added

```text
yantra models remove MODEL VERSION
```

## yantra logs

Show the runtime's log.

```text
yantra logs [-n LINES] [-f] [--level {debug,info,warning,error}] [--component COMPONENT]
```

| Argument | Meaning | Choices |
|---|---|---|
| `-n, --lines` | how many (50) |  |
| `-f, --follow` | keep printing new lines |  |
| `--level` | smallest severity (info) | debug, info, warning, error |
| `--component` | only one part, such as scheduler |  |

## yantra monitor

Watch devices, tasks and events live.

```text
yantra monitor [--topic TOPIC] [--once]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--topic` | with --json: which events to print |  |
| `--once` | print the present state and end |  |

## yantra config

Read and change settings.

```text
yantra config [--yes] [{get,set}] [KEY] [VALUE]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--yes` | confirm without asking |  |
| `action` |  | get, set |
| `KEY` | such as runtime.log_level; without it all are shown |  |
| `VALUE` | for set |  |

## yantra package

Build and check application packages.

**package build**: build a signed .yapp package

```text
yantra package build [-o FILE] [--key KEY] [--unsigned] PATH
```

| Argument | Meaning | Choices |
|---|---|---|
| `PATH` |  |  |
| `-o, --output` | where to write it (this folder) |  |
| `--key` | signing key, see: yantra package key (developer) |  |
| `--unsigned` | for your own tests; others have to allow it |  |

**package verify**: check a package

```text
yantra package verify PATH
```

**package key**: create a signing key

```text
yantra package key NAME
```

**package trust**: trust another publisher's public key

```text
yantra package trust NAME FILE
```

**package trusted**: list the keys that this computer trusts

```text
yantra package trusted
```

**package distrust**: refuse packages signed with a key from now on

```text
yantra package distrust NAME
```

## yantra firmware

Build and upload Yantra Micro firmware.

**firmware build**: compile and sign firmware

```text
yantra firmware build {uno,nano,mega,esp32,stm32}
```

| Argument | Meaning | Choices |
|---|---|---|
| `board` |  | uno, nano, mega, esp32, stm32 |

**firmware upload**: write firmware to a board

```text
yantra firmware upload [--yes] --port PORT [--force] FILE
```

| Argument | Meaning | Choices |
|---|---|---|
| `--yes` | confirm without asking |  |
| `FILE` |  |  |
| `--port` | see: yantra discover |  |
| `--force` | upload even if the board identifies as another type |  |

## yantra new

Create an application or driver from a template.

```text
yantra new [--path PATH] [--publisher PUBLISHER] {app,driver} NAME
```

| Argument | Meaning | Choices |
|---|---|---|
| `kind` |  | app, driver |
| `NAME` |  |  |
| `--path` | folder to create (its name, here) |  |
| `--publisher` | who makes it |  |

## yantra backup

Save and restore settings, history and applications.

**backup list**: list backups

```text
yantra backup list
```

**backup create**: make a backup now

```text
yantra backup create [--reason REASON]
```

| Argument | Meaning | Choices |
|---|---|---|
| `--reason` | a few words that become part of its name |  |

**backup restore**: put a backup back

```text
yantra backup restore [--yes] FILE
```

| Argument | Meaning | Choices |
|---|---|---|
| `--yes` | confirm without asking |  |
| `FILE` | name from the list, or a file |  |

## yantra users

Manage who may sign in to Studio.

**users list**: list users

```text
yantra users list
```

**users add**: add a user

```text
yantra users add [--role {admin,operator,viewer}] NAME
```

| Argument | Meaning | Choices |
|---|---|---|
| `NAME` |  |  |
| `--role` | what they may do (operator) | admin, operator, viewer |

**users remove**: remove a user

```text
yantra users remove NAME
```

**users token**: create an API token for a script or a monitoring system

```text
yantra users token [--role {admin,operator,viewer}] [--days DAYS] LABEL
```

| Argument | Meaning | Choices |
|---|---|---|
| `LABEL` | what it is for, such as prometheus |  |
| `--role` | what it may do (viewer) | admin, operator, viewer |
| `--days` | how long it is valid, at most 365 |  |

## yantra fleet

Watch several computers from one of them.

**fleet list**: list the computers that report to this one

```text
yantra fleet list
```

**fleet code**: let another computer report to this one

```text
yantra fleet code
```

**fleet join**: report to another computer

```text
yantra fleet join --code CODE [--certificate SHA256] [--name NAME] [--allow {watch,stop,operate}] HUB
```

| Argument | Meaning | Choices |
|---|---|---|
| `HUB` | its address, such as https://robot-1.local |  |
| `--code` | from Studio on that computer, under Fleet, or from: yantra fleet code |  |
| `--certificate` | of that computer; without it you are asked to compare it |  |
| `--name` | how this computer is called in the fleet |  |
| `--allow` | what may be done here from there (stop) | watch, stop, operate |

**fleet allow**: change what may be done here from there

```text
yantra fleet allow {watch,stop,operate}
```

| Argument | Meaning | Choices |
|---|---|---|
| `level` |  | watch, stop, operate |

**fleet leave**: no longer report to the other computer

```text
yantra fleet leave
```

**fleet stop**: stop all tasks and applications of a computer in the fleet

```text
yantra fleet stop NAME
```

## yantra update

Show the version or install a signed update.

```text
yantra update [FILE]
```

| Argument | Meaning | Choices |
|---|---|---|
| `FILE` | signed update (.yup), or the word rollback |  |

## yantra completion

Print shell completion code.

```text
yantra completion {bash,zsh,fish}
```

| Argument | Meaning | Choices |
|---|---|---|
| `shell` |  | bash, zsh, fish |

## yantra version

Show versions.

```text
yantra version
```
