# The first hour

You will move a simulated arm, see why a machine says no, write an application, run it on two different robots, and pack it for others. Every command here was run as it is written. You need an installation from the source: [installation.md](installation.md).

```bash
cd YantraStack
export PATH="$PWD/.venv/bin:$PATH" YANTRA_HOME="$PWD/.yantra"
yantra start
```

## 1. Look around

```bash
yantra devices list
yantra connect sim-arm-01
```

Eight simulated machines are registered. The second command starts the driver of the six-axis arm and lists what the arm can do. This list comes from the machine itself. It is the only thing an application may rely on.

`yantra studio` opens the same in the browser. Leave it open while you go on: under **Workspace** you see the arm move.

## 2. Move something

```bash
yantra tasks run sim-arm-01 arm.move_to target=0.2,0.1,0.25m
```

```text
completed (simulation) in 1.3 s
```

Now ask for things that cannot work:

```bash
yantra tasks run sim-arm-01 arm.move_to target=9,0,0.2m
yantra tasks run sim-arm-01 arm.move_to target=0.2,0.1,0.25
yantra tasks run uno-1 arm.home
```

```text
Error: The target is outside the workspace of this robot. [OUTSIDE_WORKSPACE]
Error: '0.2,0.1,0.25' needs a unit, for example 0.2,0.1,0.25m. [UNIT_REQUIRED]
Error: uno-1 cannot do arm.home. [UNSUPPORTED_CAPABILITY]
```

This is the core of YantraStack. A request is checked before anything moves, a refusal has a reason and a code, and nothing is guessed or converted silently.

## 3. Break something

```bash
yantra tasks run sim-arm-01 sim.inject_fault fault=slippery
yantra tasks run sim-arm-01 arm.pick_and_place object_id=orange_block destination=shelf_2
yantra tasks run sim-arm-01 sim.inject_fault fault=none
yantra tasks run sim-arm-01 sim.reset
```

The object really slips out of the fingers in the physics simulation, and the task ends with `Orange block slipped out of the gripper. [DROPPED]`. `yantra tasks list` shows what happened, and `yantra tasks show TASK` the course of one task.

A task ends in one of four ways: `completed`, `failed` (it did not work, and the machine is under control), `cancelled`, or `faulted` (nobody is sure what the machine did). A faulted task is never started again by itself.

## 4. Write an application

```bash
yantra new app shelf-helper
```

This makes a folder with two files. Replace `shelf-helper/main.py`:

```python
"""Puts an object on a shelf, with whatever arm it is started for."""

from yantrastack import App

app = App()
robot = app.robot()
task = robot.tasks.pick_and_place(object_id=app.args["object"], destination=app.args["destination"])
app.on_stop(task.cancel)

plan = task.plan()  # the robot checks reach, limits and collisions; nothing moves
if not plan.valid:
    app.log(f"{robot.id} cannot do this: {plan.reason}")
    raise SystemExit(1)

result = task.run(simulation=robot.simulated)
app.log(str(result))
raise SystemExit(0 if result.ok else 1)
```

and `shelf-helper/yantra.yaml`:

```yaml
schema: yantra.app/v1
name: shelf-helper
version: 0.1.0
title: Shelf helper
description: Puts an object on a shelf.
publisher: Your name
runtime: python
entrypoint: main.py
min_runtime: 0.3.0
requires:
  capabilities: [arm.pick_and_place]
permissions: [devices.read, tasks.read, "tasks.run:arm.pick_and_place", tasks.cancel]
resources: {memory_mb: 128}
args:
  object: {type: string, default: orange_block, help: What to pick up}
  destination: {type: string, default: shelf_2, help: Where to put it}
```

Run it on two arms that have nothing in common, not even the number of joints:

```bash
yantra run shelf-helper --device sim-arm-01
yantra run shelf-helper --device sim-scara-01 object=red_box destination=shelf_1
yantra run shelf-helper --device uno-1
```

```text
uno-1 cannot run shelf-helper: it is missing ["arm.pick_and_place"]. [INCOMPATIBLE_DEVICE]
```

The application does not know which arm it runs on, and it cannot run where it does not fit.

Remove `"tasks.run:arm.pick_and_place"` from the permissions and run it again. It is stopped with `PermissionDenied`: an application may do only what its manifest names, and only with the device it was started for.

## 5. Pack it and install it

```bash
yantra package build shelf-helper
yantra apps install shelf-helper-0.1.0.yapp
yantra apps start shelf-helper --device sim-arm-01
yantra apps logs shelf-helper
```

The package is signed with your own key, which `yantra init` has made. Another computer accepts it after its owner has trusted that key. In Studio you find the application under **Applications**.

## 6. Ask in words

```bash
yantra ask "put the red box on the second shelf"
```

A picture is taken, the objects in it are measured, the sentence is turned into a step, the arm checks it, and a copy of the simulation tries it out. Then you are asked. Only your yes makes the arm move, and afterwards the camera checks the result. The words are interpreted by rules on your computer. How to use a language model instead is in [ai.md](ai.md).

## Where to go next

- Write applications: [app-development.md](app-development.md), and seven complete ones in [examples/apps](../examples/apps)
- Connect a machine of your own: [driver-development.md](driver-development.md)
- Flash a board: [yantra-micro.md](yantra-micro.md)
- Import your robot from a URDF file: [simulation.md](simulation.md)
- **Before you connect anything that can move: [safety.md](safety.md)**

`yantra stop` ends everything.
