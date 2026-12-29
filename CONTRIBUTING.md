# Contributing

Corrections, drivers, tests on real machines and better explanations are all welcome. For a larger change, open an issue first, so that nobody works for nothing.

## Set up

Follow [installation.md](docs/installation.md), then:

```bash
make test       # everything that can run on this computer
make lint       # style and types only
```

[ARCHITECTURE.md](ARCHITECTURE.md) explains the parts and why they are like that. Its last section says where to start reading.

## Tests

`make test` runs the groups that are independent of each other at the same time, and the browser tests afterwards. A single group is `scripts/test.sh python`, a single test is `.venv/bin/python -m pytest tests/integration/test_apps.py -k rollback`.

| Group | What it runs | Needs |
|---|---|---|
| `native` | [core/tests](core/tests) and the C++ SDK | a compiler |
| `python` | [tests/unit](tests/unit), without a runtime; [tests/integration](tests/integration), with a real runtime, real drivers and the simulation | nothing else. Tests with PostgreSQL or Unitree's library are skipped if it is not installed |
| `starter` | The first prototype, which has to go on working | Node |
| `lint` | ruff, mypy, shellcheck | – |
| `typescript`, `studio` | Types and unit tests | Node |
| `e2e` | Studio in a browser against a real service, with checks for accessibility | Chrome. With `E2E_BROWSER=webkit` the engine of Safari, after `npx playwright install webkit` |
| `containers` | Image, monitoring, a hub with TLS and PostgreSQL. Only when asked for | Docker |

Not part of `make test`: `scripts/ros2.sh test` (5 GB of ROS), `make firmware` (compilers for the boards), and `make test-image` (an image, and virtual machines).

Results are kept in `build/test-results`. Tests leave nothing running. If one does, that is a fault worth reporting.

## What a change needs

- **A test that fails without it.** For a fault, the test shows the fault. For a new operation it also shows a refusal.
- **Documents that are still right.** If you changed a schema, a route, an interface, an option of the command line or the text of a public function, run `scripts/generate.sh`. It writes the reference, the clients and the robot descriptions again.
- **A line in [CHANGELOG.md](CHANGELOG.md)**, if somebody who uses YantraStack would notice the change.
- **Both systems.** macOS and Ubuntu behave differently with processes, sandboxes and serial ports. If you have only one of them, say so.

## Rules that stay

They are the reason for this project. A change that breaks one of them is not taken, however useful it is.

1. **Refuse, and say why.** Nothing is converted, shortened or approximated without being asked. Units and frames are written on every quantity.
2. **Hardware does not move by default.** No setting, no application and no test may shorten the way through commissioning and arming.
3. **Nothing is repeated** after a crash, a restart or a lost connection.
4. **A language model never reaches a machine.** It chooses from lists, and a person approves.
5. **Simulated is called simulated.** Nothing shows a simulated value as a measured one, and no page, table or button shows something that does not exist.
6. **No claim without a test.** Support for a machine means that somebody has tried it. [HARDWARE_SUPPORT.md](HARDWARE_SUPPORT.md) has the words for everything before that.
7. **A software stop is not an emergency stop**, and nothing here may say so.

## Style

- **Code** says what it does, and comments say why. Python is typed strictly, C++ is C++20 without locks, TypeScript is strict. `make lint` decides the rest.
- **Messages to people** say what happened and what to do next, in whole sentences, and have a code for programs: `DEVICE_OFFLINE`.
- **Dependencies** have to replace more than they bring. Versions are pinned where a release is built.
- **Studio** marks simulated machines with a dashed edge, and uses orange only for physical hardware and motion. Everything has to work with a keyboard, in both colour schemes, and at a width of 400 pixels.
- **Documents** are written for somebody who does not know the code. Say what is not known.

## A driver

[driver-development.md](docs/driver-development.md) leads through it. `yantra drivers test FOLDER` runs the conformance suite. Add a program that imitates the machine to [tests/standins](tests/standins), written after the maker's documentation, with links to it, and a line in [HARDWARE_SUPPORT.md](HARDWARE_SUPPORT.md).

If you have a machine that is listed there, trying an existing driver carefully helps more than a new one.

## A release

1. `scripts/version.py 0.4.0` writes the version in every place that needs it.
2. The heading in [CHANGELOG.md](CHANGELOG.md) gets the same version and the date.
3. `make test`, `make package TARGET=…`, `make image TARGET=…`, `make test-image TARGET=…`, and the results go into [TEST_REPORT.md](TEST_REPORT.md).
4. A tag `v0.4.0` starts the workflow [release.yml](.github/workflows/release.yml). It builds everything again and prepares a draft of the release page. A person publishes it.

Security problems, and machines that moved when they should not have, do not belong into an issue: see [SECURITY.md](SECURITY.md).
