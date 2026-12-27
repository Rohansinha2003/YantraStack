# Test report

Version 0.3.0, state of 27 December 2026. All results are copied from runs on one computer: a MacBook Air M2 with 8 GB and macOS 27.2.1, and virtual machines with Ubuntu 24.04 on it. No robot and no board was connected, and nothing here says how the software behaves with them.

Two numbers matter for each row: when it ran, and whether the code changed since. Rows marked "earlier" were complete runs of an earlier state; what changed afterwards was tested by itself, and the complete run on the final state is still to come.

## Results

| Part | How it is tested | Result | When |
|---|---|---|---|
| Runtime, single parts | `core/tests/core_test.cpp`, 26 cases | passed | 27 December |
| Everything in Python, macOS | `pytest`, against a real runtime, simulated machines and the firmware behind a virtual serial port | 554 passed, 10 skipped, 1 failed. The test that failed did not declare an argument that applications have to declare since this version. It was corrected and passed afterwards | 27 December |
| Everything in Python, Ubuntu 24.04 on ARM64 | the same, in a virtual machine | 397 passed, 13 skipped, 3 failed. The three were repaired and passed afterwards | 26 December, earlier |
| Starter | `node --test` and `unittest` | passed | 27 December |
| SDK for TypeScript | against a running service | 14 passed | 27 December |
| Studio, single parts | `vitest` | 64 passed | 27 December |
| Studio, in the browser | 52 tests in Chrome against a running service; every page in three widths, light and dark, examined with axe-core | the 6 for the fleet passed after the latest changes; the others passed before them | 26 December, earlier |
| ROS 2 Jazzy | 45 tests with running nodes, MoveIt 2 and Nav2 | 43 passed, 2 skipped because one arm is enough for them | earlier |
| Containers | built and started on Ubuntu 24.04 with Docker 29, ARM64 | 6 passed | 27 December |
| System image for ARM64 | two virtual machines, see below | every step passed | 27 December |
| Firmware | compiled for five boards, its code run behind a virtual serial port | passed | 26 December |
| Code checks | ruff, mypy (strict), shellcheck, actionlint, TypeScript | no findings | 27 December |

Of the 10 skipped tests on macOS, 6 are the ones for containers, which have a row of their own, and 4 need a board on a port.

## What was made to go wrong

| What happens | What the software does | Tests |
|---|---|---|
| The power fails or the runtime is killed during a movement | The task ends as `faulted`. It is never repeated | `test_power_loss_never_replays_motion`, image test |
| A board is unplugged, or freezes | Noticed by the missing heartbeat, the task ends, the board connects again by itself | `test_unplugging_a_board_…`, `test_a_frozen_board_…` |
| The network cable of an arm is cut | The robot stops by itself, the task is a fault | `test_a_cut_network_cable`, `test_the_robot_stops_by_itself_when_the_driver_dies` |
| Firmware that is altered, unsigned, or for another board | Refused before anything is written | `test_a_package_is_checked_before_use` |
| Hardware or a controller that is not supported | Refused with the reason, the device stays offline | `test_a_bad_driver_cannot_come_online`, `test_controllers_it_does_not_know` |
| Damaged or hostile messages | Refused, and nobody else notices | `test_hostile_input_does_not_disturb_the_runtime`, `test_wrong_lines_are_refused_with_a_reason` |
| A sensor fails | A warning, no invented value, and the rest goes on | `test_a_sensor_that_fails_…`, `test_the_scanner_fails_and_gps_heights` |
| An application crashes or uses too much memory | It ends, and so does what it started | `test_a_crashing_application_stops_what_it_started`, `test_crashes_and_memory_limits_are_reported` |
| The network between computers of a fleet breaks | Each computer goes on alone. Reports arrive later, late commands are never carried out | `test_a_hub_that_was_away_…`, `test_a_command_that_comes_too_late_…` |
| The database is away | Control goes on, the history is filled in afterwards | `test_live_control_survives_a_database_outage_…` |
| The disk is full | No new task starts, because it could not be recorded | `test_no_task_starts_while_the_journal_cannot_be_written` |
| Coordinates that are no numbers, in the wrong unit, or out of reach | Refused before anything moves, with the reason | `test_impossible_requests_are_refused_with_a_reason`, `test_unsupported_and_malformed_commands_are_refused` |
| Two applications want the same arm | One waits, or is refused | `test_competing_applications_share_one_arm_in_turn` |
| A robot is pushed, falls, or loses its battery | Shoves are caught, a fall is a fault and needs a person | `test_walking.py`, `test_unitree.py` |
| An update does not work, or the power fails during one | The release before comes back together with its data | image test, `test_updates.py` |

## The system image

`tests/image/boot.py` starts two virtual machines from the finished file and does what a person would do.

| Step | Time |
|---|---|
| First setup by answering questions on the console | 11 s |
| Log in there and use the command line | 11 s |
| First setup from a file on a USB stick, until Studio answers | 32 s |
| Nothing failed, and the file with the password is gone. Start of the system 5.6 s, 319 MB of memory in use | 1 s |
| Another computer finds it by name, checks the certificate, signs in. Only the ports for SSH and Studio are open | 3 s |
| Applications run in their sandbox and cannot leave it | 15 s |
| The services may restart the runtime and nothing else | under 1 s |
| Power cut while a robot drives: the task is not repeated | 10 s |
| Update from the command line | 12 s |
| Update that does not work, from Studio: release and data from before are back | 22 s |
| Back to the release before | 2 s |
| Two power cuts during updates, one before the change and one after it | 30 s |
| Recovery menu, with every service that could move something stopped | 16 s |
| Shutdown | 1 s |

The step with the two power cuts failed at first, because the test started the machine again while macOS still held its disk. The test was corrected, and the last three steps were run again on the same disk.

The image for PCs is built, and was never started. The image for the Raspberry Pi has not been built yet.

## Measurements

`make benchmark` on the MacBook Air, release build, on battery, with 12 % of the processor in use before it began, 26 December 2026. "Worst" is the slowest of all runs and shows what a busy desktop system does.

| What | Median | Slower ones |
|---|---|---|
| Start of the runtime | 27 ms | worst of 10: 672 ms |
| Ask the runtime for its state | 0.05 ms | 99 % below 0.06 ms |
| Check a task, with the answer of the driver | 0.06 ms | 99 % below 0.10 ms |
| Steering command | 0.04 ms | 99 % below 0.06 ms |
| Cancel, until the driver has ended the task (a test device without mass) | 0.34 ms | 99 % below 0.79 ms |
| A whole, almost empty task, recorded on disk | 9.8 ms | 99 % below 14.9 ms |
| Plan a pick and place: six axes, SCARA, gantry | 404, 181, 195 ms | |
| Simulation, compared with real time: six axes, SCARA, gantry | 10.7, 14.2, 14.3 times as fast | |
| List of devices over HTTP | 0.87 ms | |
| Camera picture with depth, simulated | 14.4 ms | worst 174 ms |
| Find four objects in it | 12.7 ms | |

Memory: the runtime 3 MB with two devices, and 6.8 MB in a container after 13 hours without growth; the API 130 MB; a simulated arm 135 MB; a virtual board 21 MB. On disk, an installed release takes 499 MB.

These are single measurements on one computer. They are no promise, and nothing was measured on a Raspberry Pi.

## Never tested

- Any physical robot or board, and any real camera.
- An image on a real computer.
- The drivers for Universal Robots and Unitree with a robot or the maker's simulator. They passed against programs written here that imitate the documented protocols.
- Claude and local language models. Stand-ins answered in the tests.
- The workflows on GitHub.
- ROS 2 from Ubuntu's packages, Gazebo, and digital inputs with real lines.
- Browsers other than Chrome.
- Many users at once, fleets with more than two computers, and operation for more than 13 hours.

## Run it yourself

```bash
make test          # everything that this computer can run
make benchmark     # the measurements
make test-image TARGET=arm64
```

[CONTRIBUTING.md](CONTRIBUTING.md) explains the groups, and what each one needs.
