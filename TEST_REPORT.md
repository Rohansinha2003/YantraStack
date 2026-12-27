# Test report

Version 0.3.0, state of 27 December 2026. All results are copied from runs on one computer: a MacBook Air M2 with 8 GB and macOS 27.2.1, and virtual machines with Ubuntu 24.04 on it. No robot and no board was connected, and nothing here says how the software behaves with them.

The runs on macOS were made on the final state of this version. The others were made earlier on the same day, and small things changed after them:

- after Ubuntu, ROS 2 and containers: an explanation when a database cannot be used, a setting of the driver for Universal Robots, how the command line ends when nobody reads its output, and a detail of a page in Studio. The runs on macOS and in the browser cover them;
- after the complete test of the ARM64 image and the start of the PC image: how the setup file with the password is erased. The first setup was repeated with new images for ARM64 and for the Raspberry Pi. The PC image was not built again;
- after all images: a program that follows events or states is told when the runtime stops. Before, it waited forever. The runs on macOS cover it.

## Results

| Part | How it is tested | Result | When |
|---|---|---|---|
| Runtime, single parts | `core/tests/core_test.cpp`, 26 cases | passed | 27 December |
| Everything in Python, macOS | `pytest`, against a real runtime, simulated machines and the firmware behind a virtual serial port | 562 passed, 10 skipped | 27 December |
| Everything in Python, Ubuntu 24.04 on ARM64 | the same, in a virtual machine, also with PostgreSQL 16 | 533 passed, 25 skipped. 15 of those are the tests for Unitree, which passed there in a run of their own | 27 December |
| Starter | `node --test` and `unittest` | passed | 27 December |
| SDK for TypeScript | against a running service | 14 passed | 27 December |
| Studio, single parts | `vitest` | 64 passed | 27 December |
| Studio, in the browser | in Chrome against a running service; every page in three widths, light and dark, examined with axe-core | 52 passed | 27 December |
| ROS 2 Jazzy | 45 tests with running nodes, MoveIt 2 and Nav2 | 43 passed, 2 skipped because one arm is enough for them | 27 December |
| Containers | built and started on Ubuntu 24.04 with Docker 29, ARM64 | 6 passed | 27 December |
| System image for ARM64 | two virtual machines, see below | every step passed | 27 December |
| System image for the Raspberry Pi | its system started in a container, without its kernel and hardware | passed | 27 December |
| System image for PCs | in a PC imitated by QEMU, with UEFI and with the older BIOS: start, both ways of the first setup, log in | passed after a correction, see below | 27 December |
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
| The runtime stops while somebody watches a machine | The program that watches ends with an error, and does not stay silent | `test_following_ends_with_an_error_…`, `test_watching_a_device_ends_…` |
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
| First setup by answering questions on the console | 12 s |
| Log in there and use the command line | 11 s |
| First setup from a file on a USB stick, until Studio answers | 32 s |
| Nothing failed, and the file with the password is gone. Start of the system 5.4 s, 334 MB of memory in use | 1 s |
| Another computer finds it by name, checks the certificate, signs in. Only the ports for SSH and Studio are open | 3 s |
| Applications run in their sandbox and cannot leave it | 15 s |
| The services may restart the runtime and nothing else | under 1 s |
| Power cut while a robot drives: the task is not repeated | 10 s |
| Update from the command line | 13 s |
| Update that does not work, from Studio: release and data from before are back | 22 s |
| Back to the release before | 2 s |
| Two power cuts during updates, one before the change and one after it | 31 s |
| Recovery menu, with every service that could move something stopped | 17 s |
| Shutdown | 1 s |

The step with the name failed at first: the Mac asked for it once and got no answer. The reason was not found. The test now asks for up to 30 seconds. It went on with the same disk, and the name was found at once, and so it was after two more first setups.

The image for the Raspberry Pi was not started in this way, because there is no Raspberry Pi here and no program that imitates one well enough. `tests/image/container.sh` looks at the files on its card and starts its system in a container: the first setup from a file, the runtime and Studio were ready after 4 s, no service failed, and the eight simulated machines were there. Its boot loader and its kernel have never run.

The image for PCs was started in a PC that QEMU imitates on the ARM processor: with UEFI and a setup file on a stick, and with the older BIOS and answers on the console. The setups took 95 and 67 s. One check failed at first: the password could still be read on the stick. The file had been emptied before it was overwritten, and the stick then had the zeros in another place. That was corrected, a test for it was added, and the check of the Raspberry Pi image now looks for the password, too. Updates, recovery and the other steps were not run with this image, and no real PC has started it.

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
