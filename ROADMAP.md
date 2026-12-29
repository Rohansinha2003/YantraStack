# Building YantraStack OS

## Product direction

Start with a robotics lab that owns different desktop manipulators. Ask a student to take a known pick-and-place job to a second machine. Record the time spent on drivers, coordinates, calibration and debugging. Your first product should tell them which machines can run the job, what needs to be set up and why a machine rejected it.

**The unit of portability is the task.** Device drivers, calibration and control remain specific to each machine. A board can be one component of a robot. A humanoid can contain many controllers and an onboard computer. A single Linux program can coordinate these different pieces through documented interfaces.

| Familiar OS feature | What to build for robotics | Test it by |
| --- | --- | --- |
| Device Manager | Registry of device IDs, firmware versions, capabilities, connection health and calibration | Unplug a test device and verify it becomes unavailable |
| Driver interface | Adapters that report capabilities, limits and faults to a common API | Add a second adapter without changing a task |
| Application API | Versioned task definitions, progress events, cancellation and results | Show a clear failure when the gripper or frame is missing |
| System services | Local scheduler, permissions, resource ownership and logs | Submit competing jobs for one arm and admit only one |
| Installer and updates | A reproducible Linux image, pinned packages, signed releases and rollback | Simulate an interrupted update and restore the previous working version with motion inhibited |
| Developer tools | Simulator, replay, compatibility tests and a CLI | Ask an outside developer to port one task unaided |

## Where this stands

Version 0.3.0, December 2026. All six features exist and were tested in simulation and in virtual machines. **No physical robot or board has been used yet**, so the parts of this plan that need one are open.

| OS feature | The test from the table above | Result |
| --- | --- | --- |
| Device Manager | Unplug a test device | Passed with a virtual board: it becomes unavailable, its task ends as faulted, and it comes back by itself |
| Driver interface | Add a second adapter without changing a task | Passed in simulation: the same applications run on three arms and on three robots that travel |
| Application API | Show a clear failure when the gripper or frame is missing | Passed |
| System services | Submit competing jobs for one arm | Passed: one runs, the others wait or are refused |
| Installer and updates | Interrupt an update and restore the version before | Passed in a virtual machine, with motion off afterwards |
| Developer tools | Ask an outside developer to port one task unaided | **Open.** Nobody from outside has tried it |

[PROGRESS.md](PROGRESS.md) describes each part, [known limitations](docs/known-limitations.md) what is missing, and [HARDWARE_SUPPORT.md](HARDWARE_SUPPORT.md) how far each machine was tested.

## What comes next

In this order, because each step can prove the one after it wrong:

1. **An Arduino Uno on the desk.** Upload the firmware, read the temperature of the chip, blink the LED, and pull the cable during a read. Nothing can move, so this is the safest first contact with hardware.
2. **A Raspberry Pi 5 with the image.** First setup, a week of running, a power cut, an update.
3. **An outside developer** follows [the first hour](docs/onboarding.md) without help. What they get stuck on is the most valuable list of work.
4. **One desktop arm in a laboratory, reading only.** Compare positions with the maker's display. Then supervised motion after the laboratory's safety review, step by step as in [safety.md](docs/safety.md).
5. **The same application on an arm of another maker**, with only driver and calibration changes. This is the milestone that the whole project is about.
6. **What the laboratory needs next**, probably a driver for a camera with depth and one for a gripper. Pictures of a real scene will need other vision models than the simulated ones.
7. **An examination of the security from outside**, before anybody uses it who does not know the authors.

A public registry for applications, traffic control for fleets and more manufacturers wait until steps 4 and 5 are done.

## Split the software by device

- **Arduino Uno R3.** Keep a small sketch on this 2 KB SRAM microcontroller. Start with the LED test. Add a sensor reading next. Implement hardware-specific sampling locally. Check the supported boards list before choosing micro-ROS for a larger microcontroller.
- **Raspberry Pi 5.** Start with 64-bit Ubuntu Server 24.04, ROS 2 Jazzy and a local YantraStack service. Start the service through systemd, log locally and expose a CLI. Keep development on a regular Ubuntu install until the application works. Use Gazebo Harmonic on a suitable development machine for the ROS simulation.
- **Robot arm or gantry.** A robot-specific adapter translates from a task to a plan, working with a calibrated robot description, the planning scene and a supported controller. Evaluate MoveIt 2 for manipulation and ros2_control for hardware interfaces. Reuse a vendor driver where one exists.
- **Humanoid.** Begin with a simulator and one high-level vendor action on a specific robot model, such as a stationary wave. Keep balance, gait and joint stabilization under the supported whole-body controller. A vendor gesture command does not imply the robot can grasp arbitrary objects. Require separate validation for each skill, model and firmware version.

## How a job should travel through the system

1. An application submits an operation and requirements in a named coordinate frame. The target ID is a separate argument. A later UI or AI assistant should use this same API.
2. The service verifies the API version, caller permissions, capability, units, calibration revision and live device health. A hardware task needs more metadata than this simulator, including tool, payload, orientation, tolerance and a current scene.
3. The robot adapter transforms the request into the calibrated base frame. At the ROS boundary convert mm to metres once, using explicit tests. Validate the trajectory, joint limits, tool clearance and collision scene. The simple reach check of the [starter](starter) cannot do those checks. The simulated arms of version 0.3.0 do them, against a simulated scene.
4. Reserve the required devices, refresh state and execute only an explicitly approved plan on the intended machine. Track completion, cancellation and faults. Reject stale plans after calibration, tool or scene changes.
5. Store a run ID, task version, target ID, driver version, checks, timestamps and outcome. After a disconnect or restart, reconcile with actual machine state. Never replay a motion request automatically.

For a physical machine, define fault behavior with the manufacturer and qualified safety personnel. Provide appropriate independent safeguards and emergency stopping based on a risk assessment. A network command, browser button or ROS cancellation is not a safety function. For AI features, let models propose tasks. Keep execution approval, validation and actuator access outside the model.

## Suggested first 90 days

| Period | Build | Evidence to collect |
| --- | --- | --- |
| Days 1–14 | Run this starter. Add a sensor capability with a simulated adapter, then one bare-board sensor reading. Learn C++ for firmware, USB serial and Linux services. | Use the same task file twice and capture an explicit unsupported-device failure. |
| Days 15–30 | Move the host to the Pi. Implement device identities, health reporting, disconnect detection and boot in an idle state. | Restart the host and unplug the board during a read. Show the error and a clean reconnect. |
| Days 31–60 | Learn ROS 2 topics, actions, URDF and tf2. Implement a simulated action server. Add the robot model and gripper, then validate one pick in a physics simulator. | Save a successful run, an unreachable request, an obstructed path and a cancelled job. Check actual simulated object movement. |
| Days 61–90 | Work with a lab on one supported desktop arm. Begin with read-only state. Gate supervised motion on the lab's safety review and commissioning. Repeat on a second model in simulation. | Track setup time, required code edits, failure reasons and whether another person can reproduce the run. Publish a tested compatibility matrix. |

Of this list, days 1 to 60 are done as far as they need no hardware. The reading from a bare board, the move to a Pi, and days 61 to 90 are open.

The dates are planning targets. Hardware access and commissioning can extend the schedule. A useful first commercial milestone is a second lab running the same app on a different supported arm with only driver and calibration changes.

## When to ship a bootable OS

Once a clean Pi can run your service reproducibly, package the same components into a versioned image. Include first-boot setup, unique device identity, restricted permissions, hardware diagnostics, service logs, signed updates and a recovery path. Evaluate Ubuntu Core or another maintained image builder after validating driver and packaging compatibility. Test a cold boot, power loss during update, offline use, recovery and a failed driver upgrade. Keep motion disabled on boot until appropriate checks and rearming are complete.

For distribution, publish the task API, reference adapters and a driver test suite. Track support separately for simulation, read-only communication and commissioned motion. Defer a marketplace and fleet billing until developers actually reuse the same tasks across multiple installations.

## Primary references

- [Arduino Uno R3 datasheet](https://docs.arduino.cc/resources/datasheets/A000066-datasheet.pdf) and [micro-ROS board list](https://github.com/micro-ROS/micro_ros_arduino#supported-boards)
- [Ubuntu 24.04 release notes](https://documentation.ubuntu.com/release-notes/24.04/) and [ROS and Gazebo pairings](https://gazebosim.org/docs/harmonic/ros_installation/)
- [ROS 2 actions](https://design.ros2.org/articles/actions.html) and [ROS units and frames](https://www.ros.org/reps/rep-0103.html)
- [ros2_control architecture](https://control.ros.org/jazzy/doc/getting_started/getting_started.html) and [MoveIt pick-and-place example](https://moveit.picknik.ai/main/doc/tutorials/pick_and_place_with_moveit_task_constructor/pick_and_place_with_moveit_task_constructor.html)
- [Unitree G1 high-level arm actions](https://github.com/unitreerobotics/unitree_sdk2_python/blob/master/example/g1/high_level/g1_arm_action_example.py)
- [Ubuntu Core for robotics](https://ubuntu.com/robotics/docs/explanations/ubuntu-core/) and [OSHA industrial robot risk assessment overview](https://www.osha.gov/otm/section-4-safety-hazards/chapter-4)
