# Installation

| You want to | Use |
|---|---|
| Try YantraStack, or develop with it | The source, on a Mac or on Ubuntu: this page |
| Turn a Raspberry Pi or a PC into the computer of a robot | A system image, or a release on Ubuntu 24.04: [operating-system.md](operating-system.md) |
| Run it on a server, or next to other services | A container: [containers.md](containers.md) |

There is no published release to download yet. Images and archives are built from the source.

## From the source

You need:

- a Mac with Apple silicon, or a computer with Ubuntu 24.04 (ARM64 or x86-64)
- a compiler for C++20: `xcode-select --install` on a Mac; on Ubuntu, `sudo scripts/linux-setup.sh` installs everything the system has to provide
- Python 3.12 or newer, and Node 22.12 or newer
- about 1.5 GB of disk and 8 GB of memory

A robot, a graphics card and an account anywhere are not needed.

```bash
git clone -b yantrastack-os https://github.com/Rohansinha2003/YantraStack.git
cd YantraStack
make setup
make dev
```

`make setup` creates `.venv`, downloads the packages and compiles the runtime, the SDKs and Studio. It took about a minute on a MacBook Air M2 with a fast connection. `make dev` starts the runtime and opens Studio. After the setup, everything works without a network.

For the command line, add it to the path of your terminal:

```bash
export PATH="$PWD/.venv/bin:$PATH" YANTRA_HOME="$PWD/.yantra"
yantra doctor
```

`yantra doctor` checks the installation and says what to do about each problem.

On Ubuntu, `sudo scripts/linux-setup.sh` also adds one AppArmor profile. Ubuntu 24.04 forbids programs to build a sandbox unless a profile allows it, and YantraStack starts applications only in a sandbox. `scripts/linux-setup.sh --check` says what is missing without changing anything.

## Optional parts

| Part | Install with | Disk |
|---|---|---|
| Compilers for Arduino, ESP32 and STM32 boards | `make firmware-tools`. Each board's tools are downloaded when you first build for it | 0.3 GB for an Uno, 7 GB for all |
| ROS 2 Jazzy, on computers without `/opt/ros/jazzy` | `scripts/ros2.sh setup` | 5 GB |
| Claude as interpreter of requests in words | `uv pip install -e '.[claude]'`, see [ai.md](ai.md) | small |
| PostgreSQL instead of SQLite for the history | `uv pip install -e '.[postgres]'`, then set `YANTRA_DATABASE_URL=postgresql+psycopg://user:password@host/name` | small |
| Traces with OpenTelemetry | `uv pip install -e '.[tracing]'`, then set `OTEL_EXPORTER_OTLP_ENDPOINT` | small |

If you do not use `uv`, write `.venv/bin/pip` instead of `uv pip`.

## Where things are

| | |
|---|---|
| `~/.yantra`, or the folder in `YANTRA_HOME` | Everything that is yours: settings, devices, history, applications, keys. Only you can read it |
| `.yantra` in the project | The same for the `make` targets, so that they do not touch your own |
| `.venv`, `node_modules`, `build` | Can be deleted and made again with `make setup` |
| `.tools` | Compilers for boards, ROS 2 and the virtual machine for Linux |

`yantra stop` ends the runtime and Studio. To remove YantraStack, stop it and delete the project folder and `~/.yantra`. Nothing is installed outside of them, except by `scripts/linux-setup.sh` on Ubuntu: some packages, and the file `/etc/apparmor.d/yantrad-checkout`.

## Memory

Measured on Ubuntu 24.04: the runtime uses 7 MB, the service with Studio about 130 MB, each simulated robot about 135 MB, and a virtual board about 20 MB. A machine that you do not connect uses nothing, and models for vision are loaded when they are needed.

## If something does not work

| What you see | What to do |
|---|---|
| `The runtime is not running` | `yantra start`. If it ends at once, `yantra logs` says why |
| `[NO_SANDBOX]` when an application starts, on Ubuntu | `sudo scripts/linux-setup.sh`, then `yantra stop` and `yantra start` |
| Studio asks you to sign in | `yantra studio` opens it with a link that signs you in once. Give other people an account with `yantra users add NAME` |
| Port 8787 is taken | Studio then uses another free port and prints the address. Choose one with `yantra studio --port 9000` |
| A board is not found on Linux | Your account needs access to serial ports: `sudo usermod -aG dialout $USER`, then sign in again |
| A camera picture of a simulated robot fails on a server | It needs EGL or OSMesa: `sudo apt install libegl1 libosmesa6` |
| `make setup` cannot find `node` | Install Node 24 from [nodejs.org](https://nodejs.org) |

When you report a problem, add the output of `yantra doctor` and `yantra version`.
