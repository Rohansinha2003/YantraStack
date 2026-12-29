# Progress

One section for each phase, updated when it ends. Test results are copied from runs on the development computer: MacBook Air M2, 8 GB, macOS 27.2. That computer is also the only physical device that was ever connected. Nothing here was run on a physical robot or uploaded to a physical board.

| Phase | State |
|---|---|
| 1 Foundation | done |
| 2 Device Manager | done |
| 3 Developer platform | done |
| 4 Studio | done |
| 5 Simulation | done |
| 6 ROS 2 | done with ROS 2 Jazzy on macOS |
| 7 AI | done |
| 8 Operating system | done for virtual machines with ARM processors; the image for PCs was started in an emulated PC, the system of the one for Raspberry Pi in a container, and none on a real computer |
| 9 Production engineering | done, except for what needs GitHub, time or other people: the pipeline never ran there, and nothing ran for weeks |
| 10 Advanced robotics | fleet done; walking robots done in simulation; drivers for Universal Robots and Unitree tested with stand-ins only |

What is missing in all phases is the same: a physical robot, a physical board, a real camera. [ROADMAP.md](ROADMAP.md) puts them in an order.

## Phase 1: Foundation

**Features.** `yantrad`, a C++20 service with one event loop. It owns the devices, runs each driver as a separate process, schedules tasks, gives out exclusive resources, starts sandboxed applications, and writes every change to an SQLite journal before it takes effect. JSON-RPC over a Unix socket, permission grants, roles, audit log, crash reports, settings.

**Files.** `core/`, `CMakeLists.txt`, `scripts/build.sh`, `packages/schemas/`, `packages/protocols/`.

**Tests.** `core/tests/core_test.cpp` (27 cases) and `tests/integration/test_runtime.py`: crash and power loss, a full disk, a frozen or unplugged board, stale commands, exclusive use, arming. All pass.

**Limits.** This phase was finished on macOS. The Linux code paths (bubblewrap, discovery) came later and are part of phase 8.

## Phase 2: Device Manager

**Features.**
- Driver manifests and capability schemas, driver SDK, reconnecting, heartbeats, commissioning and arming.
- *Interfaces are a contract*: `interfaces.py` says which channels, units, queries and operations each of the 14 interfaces promises. The conformance suite checks every driver against it, and applications are tested on a device that offers nothing more than the promises.
- Yantra Micro firmware with its own serial protocol, signed firmware packages.
- A driver for computers: load, memory, disk and battery everywhere; on Linux also every sensor that has a kernel driver (I2C, SPI, analog inputs, power monitors), the status light and digital inputs. The virtual Raspberry Pi is this same code reading the files of a small model.

**Files.** `drivers/`, `firmware/`, `sdk/python/yantrastack/{driver,interfaces,conformance,compat,firmware,ymp}.py`, `sdk/python/yantrastack/drivers/`.

**Tests.** The firmware's own code runs behind a virtual serial port in `tests/integration/test_runtime.py` and `tests/unit/test_firmware.py`. `tests/integration/test_drivers.py` runs the conformance suite on every shipped driver and breaks the virtual Raspberry Pi in four ways; `tests/unit/test_computer.py` reads hand-made Linux files. All pass.

**On real hardware.** The `computer` driver reads this MacBook Air. Doing so found a fault: the Battery Monitor expected a voltage that macOS does not report.

**Memory of the compiled firmware** (PlatformIO, nothing uploaded):

| Board | RAM | Flash |
|---|---|---|
| Uno | 439 of 2,048 bytes | 7,608 of 32,256 bytes |
| Nano | 439 of 2,048 bytes | 7,608 of 30,720 bytes |
| Mega | 431 of 8,192 bytes | 8,336 of 253,952 bytes |
| ESP32 | 23,352 of 327,680 bytes | 294,289 of 1,310,720 bytes |
| STM32 F401RE | 1,404 of 98,304 bytes | 20,748 of 524,288 bytes |

**Limits.** No board was connected. The virtual board runs the same protocol and safety code, but not the same electronics. The Linux paths follow the kernel's documentation and were run on files made here, not on a Raspberry Pi; digital inputs through `gpiod` were never run.

## Phase 3: Developer platform

**Features.**
- SDKs for Python, C++ and TypeScript. The first two speak to the runtime directly, the third to the API; it runs in browsers and in Node.
- `yantra` command line, signed application packages with rollback, seven example applications, backups, signed system updates with rollback.
- FastAPI service with sessions, roles, API tokens, rate limits, WebSocket live data, gRPC, Prometheus metrics. 22 tables with migrations for SQLite and PostgreSQL; the history survives a database outage.
- Checking an operation is separate from creating a task (`tasks.check`). Planning leaves nothing behind, and a task that nobody starts ends by itself after ten minutes.

**Files.** `sdk/`, `services/api/`, `examples/`, `packages/protocols/`.

**Tests.** `test_apps.py`, `test_cli.py`, `test_api.py`, `test_database.py` (also on a private PostgreSQL 17), `test_grpc.py`, `test_cpp_sdk.py`, `test_updates.py`, and 14 tests of the TypeScript SDK against a running service. All pass.

## Phase 4: Yantra Studio

**Features.** Eight pages, each connected to the service: dashboard; devices with sensors, driver, firmware, history, diagnostics and safety; a 3D workspace with live machines, planned paths, two machines side by side, requests in words, cameras, environment and replay; tasks; a console with an editor, events, the log, every operation of the interface and examples; applications; the fleet (phase 10); settings with people, safety, storage, privacy, models, updates and backups. Light and dark, from 400 pixels wide upwards, usable by keyboard. Simulated machines have a dashed edge everywhere; orange is used only for physical hardware and motion.

**Files.** `apps/studio/`: Next.js 16 exported as plain files, which the service delivers itself. No cloud and no second server.

**Tests.** 64 unit tests, and 53 tests in a real browser against a real service, in Chrome and in WebKit. Seven of those open every page in three widths and both colour schemes and check it with axe-core. They found, among others, a page that crashed for machines that were never connected, a list of tasks that filled up by checking, and a tab bar that broke with the newest Chrome. All pass now.

**Limits.** Not tested in Firefox or on a phone. The browser tests use the simulated machines and a test device that pretends to be hardware; no physical robot was shown.

## Phase 5: Simulation

**Features.**
- *Arms*: six-axis arm, SCARA and gantry with friction grasping, inverse kinematics, collision checks and path planning.
- *Robots that travel*: a rover with two driven wheels, a four-legged robot and a humanoid, in one warehouse. All three plan paths, see with a laser scanner, go around what is not on their map, and run the same applications.
- *Legs*: twelve motors trot, twenty motors walk on two legs, wave and look around. The gait stands in for the balance controller of a manufacturer, so YantraStack only sends high-level tasks. Both robots catch themselves when shoved, notice when they have fallen, end the task as a fault, and move again only after a person has set them up.
- *Around them*: cameras with depth, LiDAR, IMU, battery, recordings and replay, URDF import, copies of the exact state for rehearsals, faults on purpose.

**Files.** `simulation/mujoco/yantra_sim/` (`arm`, `cell`, `planning`, `urdf`; `mobile`, `warehouse`; `legged`, `quadruped`, `humanoid`; `engine`, `base`), `drivers/virtual/`.

**Tests.** 98 tests in `test_simulation.py`, `test_urdf.py` and `test_walking.py`: physics against formulas, leg and arm kinematics against MuJoCo, walking, shoves from every side, falling, faults, and a copy that goes on bit for bit like the original. All pass. One of them found that the humanoid fell when its first step came within 0.05 s after it was set up; it now leans from its resting point.

**Measured in simulation.**

| What | Four legs | Two legs |
|---|---|---|
| Top speed | 0.7 m/s | 0.3 m/s |
| Distance from the target after a walk | 5.6 to 7.0 cm | 1.9 to 5.3 cm |
| Survived shoves of 10 N s, 8 directions at 2 moments | standing 16 of 16, walking 16 of 16 | standing 8 of 8, walking 15 of 16 |
| Survived shoves of 15 N s | standing 16 of 16, walking 16 of 16 | standing 7 of 8 |
| Processor time in real time | 2.0 % of one core | 3.4 % of one core |

**Limits.** Contacts, friction and motors are models, and nothing here was compared with a real robot. A plan that works in the simulation can still fail on a real machine. The robots walk on a flat floor only, and the humanoid cannot step sideways.

## Phase 6: ROS 2

**Features.**
- *Steering*: a capability can say that its target may be updated while it runs. Python, C++, TypeScript, REST, WebSocket and gRPC send such set-points with the time at which they were decided. Old ones are refused, and the machine stops when they stop coming. ROS controllers, Nav2 and the drive pad in Studio all use this one path.
- *Bridge*: any YantraStack device appears in ROS with standard messages: joint states, TF, laser scan, IMU, battery, odometry, map, cameras with depth, and actions for its tasks. Every unit and frame is converted in one file, and what does not fit is refused.
- *ros2_control*: a hardware interface in C++. The controllers of ROS own the arm while they are active, and nobody else can move it.
- *MoveIt 2* plans for the simulated arms with the real scene, and a pick-and-place program uses it. *Nav2* drives the rover with the map and the laser scan, with the robot's own position or with AMCL.
- *The other way round*: the driver `ros2-base` makes a mobile robot that already runs ROS 2 a YantraStack device. It is always treated as hardware.
- *Studio*: a pad for driving by hand. It stops the robot when the hand lets go, when the window loses the focus and when the connection breaks. On hardware a person has to take control first.

**Files.** `robotics/ros2/` (seven packages with launch files), `drivers/mobile-robots/ros2-base/`, `scripts/ros2.sh`, `simulation/mujoco/yantra_sim/urdf.py`, `apps/studio/src/{lib/steering.ts,components/workspace/drive.tsx}`.

**Tests.** 45 tests with running ROS nodes: 43 passed, 2 skipped because one arm is enough for them. They include a tour of three stations, a box that is not on the map, a goal inside a rack, a robot that falls silent on its way, and the conformance suite on `ros2-base`. 23 unit tests check conversions, 12 check steering through every SDK, 7 check the drive pad, and two tests drive in a real browser.

**Measured.**

| What | Result |
|---|---|
| Delay of a simulated arm behind the set-points at 50 Hz | 55 ms |
| Age of sensor data when it arrives in ROS | median 3 ms, 95 % below 4 ms, worst 134 ms |
| Distance from the station after a drive with Nav2 | below 12 cm, the limit in the test |

**Found on the way.** On macOS, Fast DDS leaves its shared memory locked when a program is killed, and every later ROS program hangs. `robotics/ros2/fastdds-macos.xml` uses the network of the computer itself instead. On Ubuntu nothing is changed.

**Limits.** Everything ran on macOS with the RoboStack build of ROS 2 Jazzy. Gazebo, micro-ROS and a physical robot were not used.

## Phase 7: AI

**Features.**
- *Seeing*: detection and measurement of coloured objects from a picture with depth; a tracker that keeps numbers and expects hidden objects; a small neural network as a second opinion on shapes; a registry for signed ONNX models with a measured benchmark on the processor and the graphics processor.
- *Requests in words*: offline rules, Claude, or a model server in the local network. A provider can only choose an action, a measured object and a known place. Ordinary code turns that into steps, the device checks them, a private copy of the simulation rehearses them, a named person approves, the runtime runs them, and the camera checks the outcome.

**Files.** `ai/`, `services/api/yantra_api/routes/ai.py`, `scripts/train-shapes.sh`.

**Tests.** 113 unit tests (firmware, language, providers, tracking, models), 14 integration tests of the assistant, 7 of its API and 2 of its commands. All pass.

**Measured.**

| What | Result |
|---|---|
| Position error of the detector, top camera | 0.3 to 0.7 mm |
| Shape network on new random pictures | 98.0 % of 3,369 objects |
| Shape network on the simulated work cell | 96.3 % of 600 objects; boxes 85 % |
| Tracker, 300 random runs at 30 pictures a second | error 63 % of a single measurement, no number lost |

**Limits.**
- All pictures come from the simulator or are painted. The driver for ordinary cameras exists since 29 December, and was never used with one.
- Claude and the local model server were tested against stand-ins only. There were no credentials here, so nothing is known about how well they interpret requests.
- The offline rules understand a small English vocabulary and ask when a word is unknown.
- There is no general object detector and no depth from a single ordinary picture.

## Phase 8: Operating system

**Features.**
- *Releases*: one archive for each of Ubuntu on ARM64, Ubuntu on x86-64 and macOS, with locked Python packages and no downloads during the installation. Building twice from the same commit gives the same file. The same content as one signed file is an update.
- *Installation* on Ubuntu 24.04: services that run without root, a user of their own, a firewall, a profile for the sandbox, access to serial ports and sensors, encrypted access to Studio under the name of the computer.
- *First setup* from a file on the card or a USB stick, or by answering questions on the screen or a serial line.
- *Updates* from Studio or the command line. The new release has to answer within two minutes, otherwise the one before comes back together with its data. A power cut at any moment leaves one complete release in use.
- *When something goes wrong*: a watchdog for the runtime and one for the whole computer, no repeated tasks, a repaired file system, and a recovery menu that opens by itself after three failed starts.
- *Images* for Raspberry Pi 5 and 4, for PCs, and for virtual machines with ARM processors, with a signed list of checksums.

**Files.** `os/`, `scripts/{package,image,vm,cross}.sh`, `scripts/release.py`, `sdk/python/yantrastack/{updates,machine}.py`, `tests/image/{boot.py,container.sh}`.

**Tests.** `tests/image/boot.py` starts two virtual machines from the finished ARM64 image and does what a person would do: both ways of the first setup, signing in from another computer, applications in their sandbox, a power cut while a robot drives, an update, an update that does not work, two power cuts during updates, going back, recovery and an orderly shutdown. `tests/image/container.sh` does the first setup with the system of the Raspberry Pi image, in a container and therefore without its kernel. The image for PCs was started in an emulated PC with UEFI and with BIOS, up to the login. The whole Python suite also runs on Ubuntu 24.04. [TEST_REPORT.md](TEST_REPORT.md) has the results.

**Found on the way.** Writing the test for power cuts showed three weak points: a new release was not forced onto the disk before the switch, Studio would have shown "installing" forever after an interrupted update, and an interrupted way back was not repeated completely. The image for the Raspberry Pi could not be built at first, because Ubuntu's image has no folder for its boot partition. The first start of the PC image showed that the password in the setup file could still be read on the stick after it had been erased.

**Limits.** No image was started on a real computer. Updates of Ubuntu packages cannot be undone.

## Phase 9: Production engineering

**Features.**
- *Pipeline* for GitHub: tests on Linux with both processors and on macOS, the browser, firmware, ROS 2 and containers; a second one that builds releases and images, starts the PC image in QEMU, and prepares a release page as a draft.
- *Containers*: one image without root rights, on a file system that it cannot change; monitoring with Prometheus, Grafana and Jaeger, a dashboard and ten alerts; a hub with TLS and PostgreSQL.
- *Traces* with OpenTelemetry, metrics for faults, a benchmark (`make benchmark`).
- *Documentation*: a reference that is written from the code, guides, architecture, security, safety, limitations, a checklist for production.

**Files.** `.github/`, `infrastructure/`, `scripts/{docs,version}.py`, `tests/containers/`, `tests/benchmark.py`, `docs/`, and the documents next to this one.

**Tests.** The container tests build the image and start it in six ways, with monitoring and with a hub; the alerts have tests of their own. `tests/unit/test_documents.py` checks that links lead somewhere, that the reference fits the code, and that every driver is in the hardware table.

**Found on the way.** The runtime reported the memory of its drivers as its own. Arguments of applications were not checked. The first dashboard had queries that gave no data. A file that is no key, once trusted, blocked every later check of a signature.

**Limits.** The pipeline never ran on GitHub. The load test has up to 45 people at one computer with two machines. No operation for weeks, no examination from outside.

## Phase 10: Advanced robotics

**Features.**
- *Fleet*: any computer can be the hub of others. It shows their machines, tasks and events, and can stop or operate them as far as their owners allow. A member works without its hub, and hands in what happened later. An old request is never carried out.
- *Universal Robots*: an arm with PolyScope 5 through RTDE and small programs that the robot ends by itself when it no longer hears from the computer.
- *Unitree*: walking with G1 and Go2 through the maker's library, waving with the G1. The robot's own controller keeps the balance.
- *Walking robots in simulation*: see phase 5.

**Files.** `services/api/yantra_api/{fleet.py,routes/fleet.py}`, `apps/studio/src/components/fleet/`, `drivers/robotic-arms/universal-robots/`, `drivers/humanoids/unitree/`, `tests/standins/`.

**Tests.** 17 tests of the fleet and 4 in the browser: a network that breaks, a wrong clock, a request that arrives too late, a member that was removed. 39 tests of the arm driver, 15 of the walking robots. The programs that imitate the machines were written after the makers' documentation; the one for Unitree uses the maker's own server classes over real DDS.

**Limits.** Neither driver has met a robot or the maker's simulator. The fleet was tested with two computers. There is no shared map and no distribution of work.

**Next.** The first board and the first robot: [ROADMAP.md](ROADMAP.md#what-comes-next).
