# Yantra Micro: firmware for small boards

An Arduino Uno has 2 KB of memory, so it cannot run YantraStack. It runs Yantra Micro instead, a small program that says what the board is, reads its sensors and inputs, and answers a computer over USB. On the computer the board is a device like any other.

**No board has run this firmware yet.** It was compiled for five boards, and its core, which is the same code on all of them, was tested on a computer behind a virtual serial port. That is the simulated device `uno-1`.

| Board | Reads | Digital inputs |
|---|---|---|
| Arduino Uno R3 | temperature of the chip, supply voltage | 2 to 12 |
| Arduino Nano (ATmega328P) | the same | 2 to 12 |
| Arduino Mega 2560 | supply voltage | 2 to 12 |
| ESP32 DevKit | temperature of the chip | 4, 13, 14, 16 to 19, 21 to 23, 25 to 27, 32, 33 |
| ST Nucleo F401RE | temperature of the chip, supply voltage | 2 to 12 |

On an Uno it needs 439 of 2,048 bytes of memory and a quarter of the space for programs. [HARDWARE_SUPPORT.md](../HARDWARE_SUPPORT.md#boards) has the numbers of all boards.

The firmware drives no pin except the board's own LED. There is no command for it. You can connect a board without fear that something moves.

## Put it on a board

Nothing has to be wired. A USB cable that carries data is enough.

```bash
make firmware-tools                    # once: installs PlatformIO into the project
yantra firmware build uno              # compiles and signs it, and prints where the package is
yantra discover                        # plug the board in: which port is it?
yantra firmware upload PACKAGE.yfw --port /dev/cu.usbmodem1101
```

**The upload replaces the program on the board.** It says so and asks first. For the Uno, Nano and Mega it saves a copy of the old program in `firmware-backups`, checks what it has written, and waits until the new firmware answers. It refuses a package with an unknown signature, and one for another board.

ESP32 and STM32 boards are written with PlatformIO, without a copy of the old program:

```bash
.tools/pio-venv/bin/pio run -d firmware -e esp32 -t upload --upload-port /dev/ttyUSB0
```

Then add the board:

```bash
yantra devices add uno-real --driver yantra-micro --set port=/dev/cu.usbmodem1101
yantra devices read uno-real
yantra tasks run uno-real led.identify
yantra devices read uno-real --query digital --set pin=7
```

The first command that should succeed on a new board is `led.identify`: the LED blinks three times, and you know which board you are talking to.

### If it does not answer

| What you see | Reason |
|---|---|
| The port is busy | Another program uses it, for example the serial monitor of the Arduino IDE |
| The board does not answer | Another program is on it, or it is still starting. Most Arduinos restart when the port is opened; the driver waits 4 seconds |
| Permission denied, on Linux | `sudo usermod -aG dialout $USER`, then sign in again |
| Uploads to a Nano fail | Some Nanos have a newer bootloader. Build with PlatformIO's `nanoatmega328new` instead |

## What the readings are worth

The temperature is that of the chip, not of the room. Without a calibration it can be wrong by 30 °C on an Arduino, and it says so: every value carries `quality` and, where it is known, `uncertainty`. Only the STM32 has sensors that were calibrated by the maker. Digital inputs have their pull-up resistor switched on, so an open input reads high.

## When something fails

- **The computer goes away.** After 5 seconds without a command the firmware ends what it was doing and goes to rest.
- **The board goes away.** It sends a sign of life twice a second. If that stays away for 2.5 seconds, the device is lost.
- **The firmware hangs.** A watchdog in the processor restarts the board after 2 seconds, and the driver shows that as a warning.
- **The cable is bad.** Every line has a checksum. A damaged line is counted and thrown away, never carried out.

`yantra tasks run uno-1 sim.inject_fault fault=hang` (or `garbage`, `unplug`) shows this on the virtual board.

## The protocol, version 1

Lines of ASCII text, at most 72 characters with the line end, at 115,200 baud, 8N1.

```text
computer → board     >7 READ temp*AC30
board → computer     <7 OK temp 355 adc*7F61
board → computer     !HB 12000*A5FD
```

The number links an answer to its question: 1 to 65535. The four digits after `*` are a CRC-16/CCITT-FALSE (polynomial 0x1021, start 0xFFFF) over everything before the star, in capital letters.

| Command | Answer | Meaning |
|---|---|---|
| `PING` | | Are you there? |
| `HELLO` | `ymp=1 fw=0.3.0 board=atmega328p uid=none` | Who are you? |
| `CAPS` | `led,din,temp,vcc` | What do you have? |
| `READ channel` | `temp 355 adc` | A measurement. Units: `adc` (raw value), `mdegC`, `mV` |
| `DIN pin` | `7 1` | A digital input |
| `IDENT` | | Blink three times. `!DONE ident` follows |
| `STOP` | | LED off, end the blinking |
| `STAT` | `up=… free=… rx=… bad=… rst=…` | Time since the start, free memory, lines, damaged lines, reason of the last restart |
| `BEAT ms` | | Send a sign of life this often: 100 to 60000, 0 for never |
| `LINK ms` | | Go to rest when the computer is silent this long: 200 to 600000, 0 for never |
| `SETID name` | | Give the board a name of 4 to 16 characters (a to z, 0 to 9, -). It is kept without power. An ESP32 and an STM32 have a fixed one |

A refusal is `<7 ERR reason*CRC` with `UNKNOWN_COMMAND`, `UNKNOWN_CHANNEL`, `PIN_NOT_OFFERED`, `BAD_ARGUMENT`, `BUSY` or `ID_NOT_STORED`. Without being asked, the board sends `!HB ms`, `!DONE ident`, `!IDLE ms` (went to rest) and `!BAD n` (damaged lines so far).

To give a board a name:

```python
from yantrastack.ymp import Link

link = Link("/dev/cu.usbmodem1101")
link.hello()
link.request("SETID bench-2")
```

Disconnect the device in YantraStack first, because only one program can use a port.

## Another board, or your own sensor

The core in [firmware/shared](../firmware/shared) does the protocol. A board adds the functions that start with `hal_` in [ymp.h](../firmware/shared/ymp.h): the clock, the serial port, the LED, the watchdog, its name and its channels. [arduino/main.cpp](../firmware/arduino/main.cpp) is the shortest example.

To add a sensor, name it in `hal_channels` and measure it in `hal_sample`, which may take 30 ms at most. It then appears in `yantra devices read` under its own name, without a change on the computer.

The rules that the core keeps, and that an addition should keep too: no dynamic memory, nothing that blocks, at most 64 bytes read in one round of the main loop, and no output that can move or heat something. An actuator needs limits, a stop when the connection is lost, and a safe state after a restart. That is a new driver with its own commissioning, not a new channel.

`make firmware` compiles for all boards and prints how much memory each one uses.
