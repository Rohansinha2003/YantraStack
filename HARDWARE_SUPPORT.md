# Supported hardware

**No physical robot and no physical board has been used with YantraStack yet.** The only real machine it ever read is a MacBook Air M2. Everything else below was tested in simulation, with stand-ins, or not at all, and each line says which.

This page says how far something was tested, not how good it is. If you have one of these machines, you can move a line up: see [Add a result](#add-a-result).

## The words

| Word | Means |
|---|---|
| **Moved** | A person has moved this model with this firmware, after commissioning it as in [safety.md](docs/safety.md), and has reported it here |
| **Read** | Its state was compared with the machine's own display. Nothing was moved |
| **Stand-in** | The driver was tested with a program that imitates the machine, written after the maker's documentation |
| **Simulated** | The machine exists only in the simulation |
| **Compiled** | The program for it can be built, and was never uploaded |
| **Not tried** | It should work according to its documentation. Nothing was run on it |
| **Missing** | There is nothing for it yet |

## Overview

| Target | What there is | State |
|---|---|---|
| Arduino Uno R3, Nano, Mega 2560 | Firmware, driver `yantra-micro` | Compiled. The same code runs in the tests behind a virtual serial line |
| ESP32 (DevKit), STM32 (Nucleo F401RE) | Firmware, driver `yantra-micro` | Compiled |
| Raspberry Pi 5 and 4 | Image and release for ARM64, driver `computer` | Not tried |
| NVIDIA Jetson | The release for Ubuntu 24.04 on ARM64. Nothing that uses its graphics processor | Not tried |
| PC with x86-64 | Release and image | Not tried, see [Computers](#computers) |
| Industrial arms | Driver `universal-robots` for PolyScope 5 | Stand-in |
| Mobile robots with ROS 2 and Nav2 | Driver `ros2-base` | Stand-in: the simulated rover through ROS |
| Four-legged robots | Driver `unitree` for the Go2; a simulated one | Stand-in, simulated |
| Humanoids | Driver `unitree` for the G1; a simulated one | Stand-in, simulated |
| Other hardware | [Template](drivers/template) and [guide](docs/driver-development.md) for a driver, with a test suite | – |
| Cameras in a computer or on USB | Driver `camera`, colour pictures without depth | Stand-in |
| Single motors, grippers, cameras with depth, GPS, laser scanners without ROS | – | Missing |

## Drivers for hardware

| Driver | Machine | Offers | State |
|---|---|---|---|
| `universal-robots` 1.0.0 | UR3e, UR5e, UR7e, UR8 Long, UR10e, UR12e, UR15, UR16e, UR18, UR20, UR30 with PolyScope 5.6 or a later 5.x | `arm.home`, `arm.move_joints`, `arm.move_to`; position, joints, tool. No gripper | Stand-in. Never on a robot, and never on the maker's simulator. [Details](drivers/robotic-arms/universal-robots/README.md) |
| `unitree` 1.0.0 | G1, Go2 (a version that allows the SDK) | `base.drive`, `base.turn`, `base.follow_velocity`; `body.wave` on the G1. It does not see obstacles | Stand-in that uses the maker's own library over real DDS. Never on a robot. [Details](drivers/humanoids/unitree/README.md) |
| `ros2-base` 1.0.0 | A mobile robot with ROS 2 Jazzy, `odom`, `cmd_vel` and, for navigation, Nav2 | `base.navigate_to`, `base.follow_velocity`; scan, IMU, battery, map | The simulated rover through ROS and Nav2, on macOS. Never on a robot, and not with ROS from Ubuntu's packages. [Details](drivers/mobile-robots/ros2-base/README.md) |
| `yantra-micro` 1.0.0 | Boards with the Yantra Micro firmware | `led.identify`; temperature and supply voltage of the chip where it can measure them, digital inputs | The firmware's own code on a computer, behind a virtual serial line. Never with a board. [Details](docs/yantra-micro.md) |
| `computer` 1.0.0 | The computer it runs on | Load, memory, disk, battery. On Linux also every sensor that has a kernel driver (thermal, hwmon, industrial I/O), the status light and digital inputs | **Read** on a MacBook Air M2. The Linux part with files made by hand and in a virtual machine. Digital inputs were never run |
| `camera` 1.0.0 | A camera that macOS or Video4Linux knows | Colour pictures without depth, no positions | Stand-in that paints pictures, on macOS. Never with a camera, and the part for Linux only with files made by hand. [Details](drivers/cameras/camera/README.md) |

A driver that passes the conformance suite keeps the contract of its interfaces. That says nothing about a real machine.

## Boards

| Board | Chip | RAM used | Flash used | State |
|---|---|---|---|---|
| Arduino Uno R3 | ATmega328P | 439 of 2,048 bytes | 7,608 of 32,256 bytes | Compiled |
| Arduino Nano | ATmega328P | 439 of 2,048 bytes | 7,608 of 30,720 bytes | Compiled |
| Arduino Mega 2560 | ATmega2560 | 431 of 8,192 bytes | 8,336 of 253,952 bytes | Compiled |
| ESP32 DevKit | ESP32 | 23,352 of 327,680 bytes | 294,289 of 1,310,720 bytes | Compiled |
| ST Nucleo F401RE | STM32F401RE | 1,404 of 98,304 bytes | 20,748 of 524,288 bytes | Compiled |

The firmware reads and identifies. It does not drive motors, servos or other outputs.

## Computers

| Computer | System | State |
|---|---|---|
| MacBook Air M2, 8 GB | macOS 27.2 | Everything was developed and tested on it |
| Virtual machine, ARM64 | Ubuntu 24.04 | All tests, containers, and the system image with setup, updates, recovery and power cuts |
| PC, x86-64 | Ubuntu 24.04 | The image was started in an emulated PC, with UEFI and with BIOS, including the first setup. Never on a real one |
| Raspberry Pi 5 and 4 | Ubuntu 24.04 | An image is built, and its system started in a container. Never on a Raspberry Pi |
| Mac with an Intel processor, Windows | – | Missing |

A robot's computer needs 2 GB of memory and 8 GB of disk.

## Simulated machines

For development, teaching and tests. They are marked as simulated wherever they appear, and nothing measured on them says how a real machine behaves.

| Driver | Machines | Registered as |
|---|---|---|
| `sim-arm` 1.0.0 | Six-axis arm, SCARA, gantry, and arms from your own URDF file | `sim-arm-01`, `sim-scara-01`, `sim-gantry-01` |
| `sim-mobile` 1.1.0 | Rover with two driven wheels, four-legged robot | `sim-rover-01`, `sim-quadruped-01` |
| `sim-humanoid` 1.0.0 | Humanoid, 1.3 m, 20 motors | `sim-humanoid-01` |
| `virtual-uno` 1.0.0 | Arduino Uno, running the real firmware's protocol code | `uno-1` |
| `virtual-pi` 1.0.0 | Raspberry Pi, read by the same code as a real one | `pi-1` |

## Software around it

| | Tested with | Not tested |
|---|---|---|
| ROS 2 | Jazzy from RoboStack on macOS, with MoveIt 2, Nav2 and ros2_control | Jazzy from Ubuntu's packages, other distributions |
| Browser for Studio | Chrome | Safari, Firefox, Edge, browsers on phones |
| Database | SQLite, PostgreSQL 17 | Other versions of PostgreSQL |
| Containers | Docker 29 on Ubuntu 24.04, ARM64 | Docker Desktop, Podman, x86-64 |

## Results from people

None yet.

## Add a result

Read [safety.md](docs/safety.md) first, and keep the order of its steps: reading comes before moving. Then open a pull request that adds a line here:

| Date | By | Machine, firmware | YantraStack, driver | What was done | Result |
|---|---|---|---|---|---|

For **Read**, say how many positions or values were compared, and how far they were apart. For **Moved**, also say what happened when the task was cancelled, when the network cable was pulled, and when the emergency stop was pressed. A result that failed is worth as much as one that worked.
