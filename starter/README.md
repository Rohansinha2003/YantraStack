# YantraStack starter

YantraStack explores one question. Can the same application ask two machines to do a job and learn why one cannot do it? This starter gives you a command line, a small task format, two simulated robot mechanisms, a simulated sensor and optional Arduino identification and sensor exercises. See [ROADMAP.md](../ROADMAP.md) for the path to a Linux image, ROS 2 and larger robots.

**Scope** — This is a local prototype. It has no OS image, ROS installation, physical motion driver, collision checking, load model, safety controller, network service or cloud dependency. The only physical operations it implements are blinking the built-in LED and reading the chip's own temperature sensor on a bare Arduino Uno R3 with the supplied sketch. No real robot or board is required for the main demo.

## 1. Run the demo

You need [Node.js](https://nodejs.org/en/download) 22 or newer. There are no npm packages to install. The demo has been run with Node 24 on Linux and Node 26 on macOS.

```sh
git clone https://github.com/Rohansinha2003/YantraStack.git
cd YantraStack/starter
node yantra.mjs demo
```

If you don't use Git, choose Code and then Download ZIP on the GitHub page, and open a terminal in the extracted folder. Run every command below from the project folder.

| Input | Simulated SCARA arm | Simulated gantry |
| --- | --- | --- |
| pick.json | Completes | Completes |
| far.json | Rejects the 616.1 mm radius, above its 490 mm limit | Completes |

Both are simulations. The displayed 7,200 ms comes from the model's fixed schedule. It is neither a measured cycle time nor a speed comparison. A rejection in the second row means the demo is working.

## 2. Change the target without editing the task

```sh
node yantra.mjs list
node yantra.mjs check sim-scara tasks/pick.json
node yantra.mjs run sim-scara tasks/pick.json --json
node yantra.mjs run sim-gantry tasks/pick.json --json
```

Compare the tool position (`tcp`) and the `joints` in the two traces. The arm uses joint angles in radians and a vertical position in mm. The gantry uses three linear positions in mm. The tool follows the same waypoints. The trace gives the start of each stage and the final state. It omits intermediate frames.

```sh
node yantra.mjs check sim-scara tasks/far.json
node yantra.mjs run sim-gantry tasks/far.json
```

The first command deliberately reports OUT_OF_REACH and exits with status 1. Use separate lines. The runtime never switches devices on its own. Exit 0 means success, 1 means the task failed or was rejected, and 2 means an input or invocation error.

**Try a boundary test.** Copy tasks/pick.json, then edit only the pick array. With [590, 300, 20] the simulated SCARA reaches its exact outer limit. With [591, 300, 20] it rejects the request. The gantry accepts both.

## 3. Move from a virtual LED to an Uno

First try both commands without connecting any electronics.

```sh
node yantra.mjs run sim-led tasks/identify.json
node yantra.mjs check uno-led tasks/identify.json
```

The first reports what a virtual LED would do. The second verifies the requested capability against the local registry. It does not probe a board. The registry is static. The hardware handshake happens only during run.

For the optional physical test, use a bare Arduino Uno R3, a USB data cable and a Mac or Linux host with Node and Python 3.9+. A Raspberry Pi running 64-bit Ubuntu can be that host. The Python helper uses POSIX serial functions and the standard library.

1. Disconnect shields, motors, external circuits and pin connections. The built-in LED shares pin D13. Use only a spare board you intend to reprogram. Uploading a sketch replaces its previous program.
2. In Arduino IDE open firmware/YantraIdentify/YantraIdentify.ino. Choose Arduino Uno and its USB port. Verify and upload. Close Serial Monitor to release the port.
3. Use the port from the IDE. On macOS it may look like /dev/cu.usbmodem1101. On Linux it may look like /dev/ttyACM0. The command below uses an example port. Substitute your actual port and run it only for the board you just flashed.

```sh
node yantra.mjs run uno-led tasks/identify.json /dev/ttyACM0
```

4. Watch for three short LED pulses after the board resets. A completion reply means that the firmware finished its sequence. The program has no optical sensor to verify the LED. Some boards also flash during reset.
5. Try the following with no port. The runner rejects the operation before any USB access.

```sh
node yantra.mjs run uno-led tasks/pick.json
```

If you see DEVICE_ERROR, confirm the port, firmware, data cable, user access and that no other program owns the port. The helper accepts only ttyACM and ttyUSB ports on Linux and cu.usbmodem or cu.usbserial ports on macOS. Its fixed text protocol at 9600 baud supports HELLO, IDENTIFY and TEMP only. The handshake identifies a compatible response and does not authenticate a device. Avoid unfamiliar ports. Never repurpose this LED protocol for moving machinery.

## 4. Read a sensor through the same interface

Run one task file on a simulated sensor, then on a device that has no sensor.

```sh
node yantra.mjs run sim-temp tasks/temperature.json
node yantra.mjs run sim-led tasks/temperature.json
```

The first returns a fixed simulated reading. The second deliberately reports UNSUPPORTED and exits with status 1. Append --json to the first to see the `reading` object with its value, units, raw ADC count and calibration flag.

On a bare Uno, upload the current sketch as in section 3, then run the unchanged file with your actual port.

```sh
node yantra.mjs run uno-temp tasks/temperature.json /dev/ttyACM0
```

This uses the temperature sensor inside the ATmega328P, so nothing needs wiring. Keep AREF disconnected. The sensor is uncalibrated and varies from chip to chip, so the value can be off by 30 degC or more. Use it to see a real reading arrive, not to measure temperature. To check that it is live, hold a fingertip on the chip for a minute and run the command again. The raw count should rise by a few. This command has been tested against a simulated board but not yet on a physical Uno.

If the helper says the sketch has no temperature command, the board still has an earlier version. Upload the sketch again.

## 5. Explore the implementation

| File | What to change or study |
| --- | --- |
| [yantra.mjs](yantra.mjs) | CLI commands, output and exit codes |
| [runtime.mjs](runtime.mjs) | Supported targets, version, units, frame and capability checks, dispatch |
| [tasks/](tasks/) | Versioned task files. Copy pick.json and edit its pick array to try other positions. |
| [src/sim/](src/sim/) | Motion model for the simulated arm and gantry, with its tests |
| [adapters/identify.py](adapters/identify.py) | Explicit USB port, bounded response, timeout, completion check |
| [firmware/YantraIdentify/](firmware/YantraIdentify/) | Uno sketch with fixed commands, temperature sampling and a bounded input buffer |
| [tests/](tests/) | CLI, runtime, pseudo-terminal tests and a desktop Arduino substitute |

Run these in the project root. The second suite requires Python 3.9+, a POSIX host and a C++11 compiler available as c++. Both suites run without hardware.

```sh
node --test
python3 -B -m unittest discover -s tests -v
```

The desktop test compiles the sketch against a small substitute for Arduino APIs. It verifies the serial exchange over a pseudo-terminal, LED toggles, final state, temperature sampling sequence, invalid input and timeouts. It does not test AVR compilation, actual timing, real USB connections or a Raspberry Pi host. For the board-specific build, use Verify in Arduino IDE.

## Further reading

- [Arduino Uno R3 setup](https://docs.arduino.cc/tutorials/uno-rev3/getting-started)
- [Arduino Blink example](https://docs.arduino.cc/built-in-examples/basics/Blink)
- [Node.js downloads](https://nodejs.org/en/download)

## License

MIT. See [LICENSE](../LICENSE).
