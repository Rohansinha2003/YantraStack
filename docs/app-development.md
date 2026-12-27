# Writing applications

An application is a folder with a program and a file `yantra.yaml`, which says what it needs. The runtime starts it in a sandbox, for one device, with the permissions from that file. How to make the first one step by step is in [the first hour](onboarding.md).

```bash
yantra new app shelf-helper                      # a folder with a small working application
yantra run shelf-helper --device sim-arm-01      # starts it in its sandbox and shows its output
```

Seven complete applications are in [examples/apps](../examples/apps). All of them run on every machine that offers what they need.

## Asking a robot for something

```python
from yantrastack import App, Quantity

app = App()
robot = app.robot()                                # the device it was started for

robot.capabilities()                               # what it can do
robot.read("sensors")                              # its state now, each value with its unit
robot.query("locations")                           # the objects and places it knows

task = robot.tasks.move_to(target=Quantity([0.2, 0.1, 0.25], "m", "world"))
plan = task.plan()                                 # the robot checks it, nothing moves
if plan.valid:
    result = task.run(simulation=robot.simulated)
    app.log(str(result))
```

- **Everything has a unit.** `Quantity(250, "mm")` where metres are expected is refused, not converted. `Quantity(...).to("m")` converts when you want it.
- **`plan()` before `run()`.** The answer has the reasons, the expected duration and, for most robots, the path. If the scene changes between the two, the start is refused as `STALE_PLAN`, and you plan again.
- **A refusal is an exception, a failure is a result.** What cannot start raises, for example `InvalidArguments`, `ResourceBusy` or `TaskRefused`, each with a `code`. What started and did not work comes back as `Result` with `state` and `error`. `result.raise_for_state()` turns it into an exception.
- **Hardware needs a clear yes.** `run()` assumes a simulation and refuses a physical machine. `run(simulation=False)` means: move the real one. `simulation=robot.simulated` accepts both, so use it only where that is what you want.

`robot.subscribe(function, hz=10)` calls a function with the state again and again, and `app.runtime.on("task.*", function)` with events. The whole list is in the [Python reference](reference/python.md).

## yantra.yaml

```yaml
schema: yantra.app/v1
name: shelf-helper
version: 0.1.0
title: Shelf helper
description: Puts an object on a shelf.
publisher: Your name
runtime: python            # or native, for a compiled program
entrypoint: main.py
min_runtime: 0.3.0
requires:
  capabilities: [arm.pick_and_place]     # the device must offer all of these
  interfaces: [RoboticArm]               # and be one of these, if any are named
dependencies: [numpy>=2]                 # Python packages that must be installed already
permissions: [devices.read, tasks.read, "tasks.run:arm.pick_and_place", tasks.cancel]
resources: {memory_mb: 128, cpu_seconds: 0, open_files: 128}
args:
  object: {type: string, default: orange_block, help: What to pick up}
  speed: {type: string, default: slow, enum: [slow, normal]}
```

Arguments are of type `string`, `number`, `integer` or `boolean`. The runtime checks them before the start and fills in the defaults, so `app.args["object"]` always exists when there is a default. A misspelt argument is an error, not a surprise.

### Permissions

| Permission | Allows |
|---|---|
| `devices.read` | See devices, their state, and their answers to queries |
| `tasks.read` | See tasks |
| `tasks.run`, `tasks.run:arm.*` | Check and start tasks, only these if a pattern is given, and only on the device the application was started for |
| `tasks.cancel` | Stop, pause and steer tasks |
| `events.read` | Follow events |
| `resources.lease` | Keep others off the device between two tasks |
| `network` | Open network connections |

Nothing else can be granted to an application. It can never arm a machine, commission it, or change a setting.

## The sandbox

An application sees the system's libraries, its own folder, and `app.data_dir`, the only place where it can write. It does not see your files, the programs of the system, the keys, or the data of other applications. Without the permission `network` it has no network. On macOS this is done with the system's sandbox, on Linux with [bubblewrap](https://github.com/containers/bubblewrap).

If it uses more memory than `memory_mb`, it is ended. The use is measured once a second. A sandbox limits the damage of a mistake; it is not a reason to run a program from somebody you do not trust.

When an application ends, for whatever reason, its running tasks are cancelled and its reservations end. If it crashes, a report with its last error messages is kept, and `yantra apps show NAME` tells about it. It is never started again by itself.

## Being stopped

`yantra apps stop` and Studio ask the application to end, and end it by force after 5 seconds.

```python
app.on_stop(task.cancel)          # called as soon as somebody wants it to end

while app.sleep(1):               # waits a second, and says False when it has to end
    app.log("still here")
```

## Working with others

Only one task at a time can use a part of a machine, for example the motion of an arm. Others wait in a queue, sorted by `priority`, or are refused if they were created with `on_busy="reject"`. To keep the robot between two tasks, use `robot.lease(60)` and `robot.release()`.

With `while_connected=True` a task is cancelled when your program loses its connection to the runtime.

## Steering

Some operations, such as `base.follow_velocity`, take new targets while they run:

```python
task = robot.tasks.create("base.follow_velocity", while_connected=True)
task.start(simulation=robot.simulated)
for _ in range(50):
    task.steer(speed=Quantity(0.3, "m/s"), turn_rate=Quantity(0.0, "rad/s"))
    if not app.sleep(0.05):
        break
task.cancel()
task.wait()
```

Repeat the values several times a second, also when they stay the same. If they stop coming, the machine stops.

## Testing

- **On simulated machines**, also as part of your own tests. `yantra devices add test-arm --driver sim-arm --set speed=0` makes one that runs as fast as the computer allows.
- **With faults.** `sim.inject_fault` lets things slip, jams the gripper or cuts the connection. An application should end with a clear message, and not with a traceback.
- **On a second machine.** `sim-arm-01`, `sim-scara-01` and `sim-gantry-01` have different joints and reach.
- **Small pieces** in Studio under **Console**. It runs a Python program in the same sandbox, with the permissions that you choose.

## Pack, sign, install, update

```bash
yantra package build shelf-helper                      # shelf-helper-0.1.0.yapp
yantra package verify shelf-helper-0.1.0.yapp
yantra apps install shelf-helper-0.1.0.yapp            # shows its permissions
yantra apps rollback shelf-helper                      # back to the version before
yantra apps uninstall shelf-helper --delete-data
```

A package holds the hash of every file and a signature. Yours is made with the key `developer` that `yantra init` has created. Another computer refuses the package until somebody trusts your public key there:

```bash
yantra package trust asha asha.pub                     # from ~/.yantra/keys/trusted/developer.pub on your computer
```

Send the public key in another way than the package, and compare it. Whoever has the private key (`keys/developer.pem`) can sign in your name. `yantra package trusted` lists the keys that a computer trusts, and `yantra package distrust asha` takes the trust back.

To update, raise the version, build and install again. The versions before stay on the computer for a rollback, and so does the data in `app.data_dir`. Python packages in `dependencies` are only checked: nothing is ever downloaded when an application is installed.

Applications in Studio come from a registry on the computer itself. Upload a `.yapp` there, and an operator can install and start it. There is no public store.

## Other languages

| Language | How |
|---|---|
| C++ | `runtime: native` and `yantra::App`, see [sdk/cpp](../sdk/cpp/README.md). Build a program for each kind of processor |
| TypeScript | A program outside the sandbox that talks to the API, see [sdk/typescript](../sdk/typescript/README.md) |
| Any other | A native application gets the environment variables `YANTRA_SOCKET`, `YANTRA_TOKEN`, `YANTRA_DEVICE`, `YANTRA_DATA_DIR` and `YANTRA_ARGS`, and speaks the [runtime protocol](reference/runtime.md): one JSON object per line |
