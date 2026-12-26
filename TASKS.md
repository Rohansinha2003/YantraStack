# Tasks

What is done and what is next. [PROGRESS.md](PROGRESS.md) records each phase with its test results.

Status: `[x]` done and tested here, `[~]` written but not verifiable on the development Mac, `[ ]` to do.

## 1 Foundation
- [x] yantrad: event loop, storage, scheduler, resources, permissions, sandboxed applications
- [x] Local protocol (JSON-RPC over a Unix socket) and Python SDK
- [x] `yantra` command line
- [x] Shared JSON Schemas

## 2 Device Manager
- [x] Driver processes, manifests, reconnection, commissioning and arming
- [x] Yantra Micro firmware for Arduino, compiled for the Uno; virtual Uno running the same code
- [x] Driver conformance suite and template
- [~] Firmware for Nano, Mega, ESP32 and STM32 compiles; not run on a board
- [x] Signed firmware packages
- [x] Virtual Raspberry Pi, and a driver for the computer itself
- [x] Interfaces as a checked contract; every shipped driver runs through the conformance suite
- [~] Linux sensors and digital inputs of a real Raspberry Pi: written after the documentation, never run on one
- [ ] Hardware support matrix (with phase 9)

## 3 Developer platform
- [x] Signed application packages, rollback, seven example applications
- [x] REST, WebSocket and gRPC API with database (SQLite and PostgreSQL)
- [x] Backups
- [x] TypeScript SDK
- [x] C++ SDK
- [ ] API documentation (with phase 9)

## 4 Yantra Studio
- [x] Dashboard, devices, robot workspace, tasks, console, applications, settings
- [x] Unit tests, browser tests of every page, accessibility checks

## 5 Simulation
- [x] Six-axis arm, SCARA, gantry, rover; planning, collision checks, sensors, replay, URDF import
- [x] Four-legged robot and humanoid: walking, balance, falls, the same applications as the rover

## 6 ROS 2
- [ ] Bridge, interfaces, bringup, tests

## 7 AI
- [x] Vision, tracking, shape network, model registry
- [x] Requests in words: offline rules, rehearsal, approval, report
- [~] Claude and local model servers: tested against stand-ins only

## 8 Operating system
- [x] Signed updates with rollback
- [ ] Image build scripts, first boot, services, recovery

## 9 Production engineering
- [ ] CI, monitoring, containers, documentation, benchmarks, test report

## 10 Advanced robotics
- [x] Humanoid and quadruped simulation (see phase 5)
- [ ] Fleet, manufacturer adapters
