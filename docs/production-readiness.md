# Production readiness

**YantraStack 0.3.0 is not ready for production, and not ready for physical robots without a person at the emergency stop.** It can be used for development, teaching, and work in the simulation.

This list says what would have to be true, and what is. *Yes* means that there is evidence, and the last column says where.

## Safety of machines

| | | Evidence, or what is missing |
|---|---|---|
| Physical motion is off until several conditions are met | yes | `test_runtime.py`, [safety.md](safety.md) |
| Nothing is repeated after a crash, a restart or a power cut | yes | Tests that end the runtime and cut the power of a virtual machine during a movement |
| Lost contact ends a task as faulted, and the machine is disarmed | yes, with stand-ins | Never seen on a robot |
| A physical robot was moved under supervision, and every way of stopping was tested | **no** | Nobody has done it |
| Risk assessment, conformity with standards for machines | **no** | Belongs to each place and each machine. The software was not examined |

## Hardware

| | | |
|---|---|---|
| At least two arms of different makers run the same application | **no** | Only simulated ones do |
| Firmware runs on every listed board for a week | **no** | Only compiled |
| Each driver was tested by somebody with the machine | **no** | [HARDWARE_SUPPORT.md](../HARDWARE_SUPPORT.md) |

## Reliability

| | | |
|---|---|---|
| Automated tests for each part, on macOS and Ubuntu | yes | [TEST_REPORT.md](../TEST_REPORT.md) |
| Failures are tried on purpose: crash, full disk, frozen driver, lost database, broken update | yes | The same report |
| The pipeline runs these tests for every change | prepared | The workflows never ran |
| Weeks of operation without a restart | **no** | The longest run took 13 hours, without growth of memory |
| Many machines and people at the same time | partly | `make load`: 45 people at one computer with two machines. No fleet with more than two computers |

## Operation

| | | |
|---|---|---|
| Signed updates that undo themselves | yes, in virtual machines | `tests/image/boot.py` |
| Backups that were restored | yes | `test_api.py`, `test_containers.py` |
| Recovery without a network | yes, in virtual machines | `tests/image/boot.py` |
| Started on the computers it is meant for: Raspberry Pi 5, a PC | **no** | |
| Monitoring and alerts | yes | The rules have tests. Somebody has to receive the alerts |
| Changes of the database's form work forwards and backwards | yes, with small amounts of data | `test_database.py`. Going back to an older release does not use this. It puts back the backup from before |

## Security

| | | |
|---|---|---|
| Sign-in, roles, encryption, signed packages, sandbox, records | yes | [SECURITY.md](../SECURITY.md) |
| Examined by somebody from outside | **no** | |
| A place to report weaknesses | prepared | The owner of the repository has to turn on private reports on GitHub |
| Known weaknesses of dependencies are watched | partly | Dependabot watches npm, containers and workflows. The Python packages are locked, and have to be renewed with `scripts/package.sh --lock` |

## Before the first use with a physical robot

1. One arm in a laboratory, with its own safety functions, a tested emergency stop, and a qualified person.
2. The steps in [safety.md](safety.md#bringing-a-machine-into-operation), beginning with reading only.
3. The result written into [HARDWARE_SUPPORT.md](../HARDWARE_SUPPORT.md), whether it worked or not.

[ROADMAP.md](../ROADMAP.md) puts this first.
