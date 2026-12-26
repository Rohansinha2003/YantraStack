# YantraStack OS

YantraStack runs the same robot application on different machines. An application asks for what it needs, such as "pick up this object" or "drive to this place". A driver for each machine says what it can do, and the runtime checks every request against that before anything moves.

This is version 0.3.0, in development. **Everything here was developed and tested in simulation. Nothing has been run on a physical robot or uploaded to a physical board yet.** What works, how it was tested and what is missing is written down in [PROGRESS.md](PROGRESS.md).

## Try it

You need a Mac with Apple silicon or a computer with Ubuntu 24.04, a C++20 compiler (`xcode-select --install`, or `sudo scripts/linux-setup.sh`), Python 3.12 or newer, and Node 22 or newer. A robot, a graphics card or a cloud account is not needed.

```sh
git clone -b yantrastack-os https://github.com/Rohansinha2003/YantraStack.git
cd YantraStack
make setup    # downloads the dependencies and compiles; a few minutes
make dev      # starts the runtime and opens Yantra Studio in the browser
```

Eight simulated machines are registered: a six-axis arm, a SCARA arm, a gantry, a wheeled robot, a four-legged and a two-legged robot, an Arduino Uno and a Raspberry Pi. Open one in Studio, or use the command line:

```sh
export PATH="$PWD/.venv/bin:$PATH" YANTRA_HOME="$PWD/.yantra"
yantra devices connect sim-arm-01
yantra run examples/apps/pick-and-place --device sim-arm-01
yantra status
```

In Python:

```python
from yantrastack import Robot

robot = Robot.connect("sim-arm-01")
task = robot.tasks.pick_and_place(object_id="orange_block", destination="shelf_2")
if task.plan().valid:
    print(task.run(simulation=True).state)
```

The same program works with `sim-scara-01`. A machine that cannot do what is asked says so; nothing is translated silently.

## What is in it

| Part | Where |
|---|---|
| Runtime: devices, drivers, tasks, permissions, sandboxed applications, journal | [core/](core/) (C++20) |
| Drivers, and a template for your own | [drivers/](drivers/) |
| SDKs for Python, C++ and TypeScript, and the command `yantra` | [sdk/](sdk/) |
| API with sign-in, roles, live data and history | [services/api/](services/api/) |
| Yantra Studio: dashboard, devices, 3D workspace, tasks, console, applications, settings | [apps/studio/](apps/studio/) |
| Physics simulation with MuJoCo, and URDF import | [simulation/mujoco/](simulation/mujoco/) |
| ROS 2 Jazzy: bridge, ros2_control, MoveIt 2, Nav2 | [robotics/ros2/](robotics/ros2/) |
| Vision and language: find things, turn a sentence into a checked plan that a person approves | [ai/](ai/) |
| Firmware for Arduino, ESP32 and STM32 boards, with its serial protocol | [firmware/](firmware/) |
| System services, installation and recovery for Ubuntu | [os/](os/) (in progress) |
| The first version of this project, still working | [starter/](starter/) |

## Safety

- Physical motion is off. Turning it on takes an administrator, a commissioning record for that robot, a calibration, and arming it for a limited time.
- A language model never controls a motor. It may only propose a task, which is checked, simulated and approved by a person before the runtime carries it out.
- After a crash or a restart nothing is repeated.
- The stop buttons here are software. They do not replace an emergency stop in hardware, the manufacturer's controller or a risk assessment.

## State of the work

| | |
|---|---|
| Works, tested on macOS and Ubuntu 24.04 | runtime, drivers, SDKs for Python and C++, API, simulation, vision and language |
| Works, tested on macOS | Studio, the SDK for TypeScript, ROS 2 |
| Being built, not usable yet | operation as a system: services, first setup, updates that undo themselves, recovery, images for Raspberry Pi 5 and PCs |
| Not started | fleet management, manufacturers' robots, continuous integration, containers, reference documentation |
| Compiled, never run on the real thing | firmware for Uno, Nano, Mega, ESP32 and STM32; driver for a physical ROS 2 base |
| Tested only with stand-ins | external language models |

## Development

```sh
make test     # every test that this computer can run
make lint     # style and types
make          # the other targets
```

ROS 2 has its own environment: `scripts/ros2.sh setup`, `scripts/ros2.sh build`, `scripts/ros2.sh test`.

[MIT License](LICENSE)
