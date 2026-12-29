# Changes

What somebody who uses YantraStack notices. Before version 1.0, a new middle number may change things that exist; such changes are listed under "Changed".

## 0.3.0, not released yet

The first version of YantraStack OS. It replaces the prototype with a runtime that runs in the background, drivers, a user interface, SDKs and a physics simulation. Nothing in it has moved a physical robot; [HARDWARE_SUPPORT.md](HARDWARE_SUPPORT.md) says how far each machine was tested.

### New

- **Runtime.** A background service that owns the devices, runs each driver as a process of its own, checks and runs tasks, gives out exclusive resources, and writes everything into a journal that survives a power cut. Physical motion is off by default and needs a commissioning record, a calibration, and arming for a limited time.
- **Devices.** Fourteen interfaces, from a sensor to a humanoid, as a contract that a test suite checks for every driver. A template for your own.
- **Simulation.** A six-axis arm, a SCARA, a gantry, a rover, a four-legged robot and a humanoid with real physics, plus arms from your own URDF files. A virtual Arduino Uno that runs the real firmware code, and a virtual Raspberry Pi.
- **Drivers for hardware.** Universal Robots with PolyScope 5, Unitree G1 and Go2, mobile robots with ROS 2, boards with the Yantra Micro firmware, ordinary cameras, and the computer itself. None was tried on a robot, a board or a camera.
- **Firmware** for Arduino Uno, Nano and Mega, ESP32 and STM32, with signed packages.
- **SDKs** for Python, C++ and TypeScript, and the command `yantra`.
- **Applications** as signed packages with permissions, in a sandbox, with a way back to the version before. Seven examples.
- **API** with accounts, three roles, live data and history, over REST, WebSocket and gRPC.
- **Yantra Studio** with a dashboard, devices, a 3D workspace, tasks, a console, applications, a fleet and settings.
- **Requests in words** and object detection. A person approves each plan. Works offline; Claude or a local model can be used instead of the built-in rules.
- **ROS 2 Jazzy**: a bridge, ros2_control, MoveIt 2 and Nav2.
- **Cameras**: the camera of a computer or on USB is found by itself, and is on only while somebody looks. Its pictures have no depth, so nothing is located in them.
- **Fleet**: several computers report to one, which can watch, stop and, if their owners allow it, operate them.
- **System**: images and releases for Ubuntu 24.04 with a first setup, signed updates that undo themselves, and a recovery menu. Containers, monitoring with Prometheus and Grafana, and a hub with TLS and PostgreSQL.

### Changed

- The prototype moved into the folder [starter](starter). Its commands work there as before: `cd starter && node yantra.mjs demo`.
- Its task files (`yantra/v1`, in millimetres) run with the new runtime, too: `yantra run starter/tasks/pick.json --device sim-scara-01`. Each conversion to metres is shown.

## Prototype, December 2026

A command line without a service: a small task format, two simulated arms with a reach check, and a sketch for the Arduino Uno that blinks an LED and reads the temperature of the chip. It is kept in [starter](starter), with its tests.
