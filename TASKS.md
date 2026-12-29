# Tasks

What is done and what is next. [PROGRESS.md](PROGRESS.md) records each phase with its test results, [ROADMAP.md](ROADMAP.md) has the order of what comes next.

`[x]` done and tested here · `[~]` written, but not verifiable on the development computer · `[ ]` open

## 1 Foundation
- [x] yantrad: event loop, storage, scheduler, resources, permissions, sandboxed applications
- [x] Local protocol (JSON-RPC over a Unix socket) and Python SDK
- [x] `yantra` command line
- [x] Shared JSON Schemas

## 2 Device Manager
- [x] Driver processes, manifests, reconnection, commissioning and arming
- [x] Yantra Micro firmware for Arduino, compiled for the Uno; virtual Uno running the same code
- [x] Driver conformance suite and template
- [x] Signed firmware packages
- [x] Virtual Raspberry Pi, and a driver for the computer itself
- [x] Interfaces as a checked contract; every shipped driver runs through the conformance suite
- [x] Hardware support matrix
- [~] Firmware for Uno, Nano, Mega, ESP32 and STM32 on a board
- [~] Sensors and digital inputs of a real Raspberry Pi

## 3 Developer platform
- [x] Signed application packages, rollback, seven example applications
- [x] REST, WebSocket and gRPC API with database (SQLite and PostgreSQL)
- [x] Backups
- [x] SDKs for Python, TypeScript and C++
- [x] Reference documentation, generated from the code

## 4 Yantra Studio
- [x] Dashboard, devices, robot workspace, tasks, console, applications, fleet, settings
- [x] Unit tests, browser tests of every page, accessibility checks
- [x] Chrome, and WebKit as the engine of Safari
- [ ] Firefox and phones

## 5 Simulation
- [x] Six-axis arm, SCARA, gantry, rover; planning, collision checks, sensors, replay, URDF import
- [x] Four-legged robot and humanoid: walking, balance, falls, the same applications as the rover
- [ ] Comparison with a real machine

## 6 ROS 2
- [x] Bridge with standard messages, TF, actions; ros2_control, MoveIt 2, Nav2; driver for robots that run ROS
- [~] Ubuntu with ROS from its packages
- [ ] micro-ROS

## 7 AI
- [x] Vision, tracking, shape network, model registry
- [x] Requests in words: offline rules, rehearsal, approval, report
- [~] Claude and local model servers: tested against stand-ins only
- [~] Driver for ordinary cameras: tested with painted pictures, never with a camera
- [ ] A detector for objects in general, trained with real pictures

## 8 Operating system
- [x] Signed updates with rollback
- [x] Services, first setup, recovery menu, protection against starts that fail
- [x] Image for virtual machines with ARM processors, started and tested automatically
- [~] Image for PCs: started in an emulated PC with UEFI and BIOS, never on a real one
- [~] Image for Raspberry Pi 5 and 4: built, its system tested in a container, never started on a Raspberry Pi

## 9 Production engineering
- [x] Containers, monitoring with alerts, a hub with TLS and PostgreSQL
- [x] Benchmarks, test report, guides, security and safety documents
- [~] Pipeline on GitHub: checked with a tool, never run
- [x] Load test: many people at one computer
- [ ] Weeks of operation, fleets with many computers, an examination from outside

## 10 Advanced robotics
- [x] Fleet: watch, stop and operate several computers from one of them
- [x] Humanoid and quadruped simulation (see phase 5)
- [~] Universal Robots, Unitree G1 and Go2: tested against stand-ins only
- [ ] The first movement of a physical robot
