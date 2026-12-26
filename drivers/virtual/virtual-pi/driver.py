"""Keeps a folder that looks like the files of a Raspberry Pi 5, and lets the driver for real ones read it."""

import math
import os
import random
import shutil
import tempfile
import threading
import time
import zlib
from pathlib import Path

from yantrastack.driver import DriverError, Execution, capability, serve
from yantrastack.drivers.computer import ComputerDriver, Inputs, Linux, parse_inputs

G = 9.80665
ACCEL, GYRO = 2 * G / 32768, math.radians(2000) / 32768  # an MPU-6050 at 2 g and 2000 degrees a second
CORES, TICKS, MEMORY_KB = 4, 100, 8_245_000


class Board:
    """The model: a processor that warms up under load, a room, and what is soldered to the pins."""

    def __init__(self, seed: int, room: float) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="virtual-pi-"))
        self.dice, self.room = random.Random(seed), room  # noqa: S311 (noise of sensors, not a secret)
        self.fault, self.heat, self.load = "none", room + 24, 0.08
        self.busy, self.idle, self.at = 0.0, 1000.0, 0.0
        self.levels: dict[str, int] = {}
        self.done = threading.Event()
        for name, content in {
            "proc/device-tree/model": "Raspberry Pi 5 Model B Rev 1.0\0", "proc/sys/kernel/osrelease": "6.8.0-1013-raspi\n",
            "sys/class/thermal/thermal_zone0/type": "cpu-thermal", "sys/class/hwmon/hwmon0/name": "cpu_thermal", "sys/class/hwmon/hwmon1/name": "rpi_volt", "sys/class/hwmon/hwmon2/name": "pwmfan",
            "sys/bus/iio/devices/iio:device0/name": "bme280", "sys/bus/iio/devices/iio:device1/name": "mpu6050",
            "sys/bus/iio/devices/iio:device1/in_accel_scale": f"{ACCEL:.9f}", "sys/bus/iio/devices/iio:device1/in_anglvel_scale": f"{GYRO:.9f}",
            "sys/class/leds/ACT/trigger": "none [mmc0] timer heartbeat\n", "sys/class/leds/ACT/brightness": "0", "sys/class/leds/ACT/max_brightness": "255",
        }.items():
            self.write(name, content)
        self.step(0.1)
        threading.Thread(target=self.live, daemon=True).start()

    def write(self, name: str, content: object) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        new = path.with_name(f".{path.name}.new")
        new.write_text(str(content))
        os.replace(new, path)  # a reader never sees half a value

    def live(self) -> None:
        last = time.monotonic()
        while not self.done.wait(0.1):
            now = time.monotonic()
            self.step(now - last)
            last = now

    def step(self, dt: float) -> None:
        self.at += dt
        wanted = 1.0 if self.fault == "overheat" else 0.08 + 0.05 * math.sin(self.at / 7) + (0.4 if self.at % 60 > 48 else 0)
        self.load += (wanted + self.dice.gauss(0, 0.02) - self.load) * min(1.0, dt / 1.5)
        load = min(1.0, max(0.01, self.load))
        fan = 0 if self.heat < 50 else 3000 + 250 * min(20, self.heat - 50)
        end = self.room + 24 + 45 * load * (1.6 if self.fault == "overheat" else 0.7 if fan else 1.0)
        self.heat += (end - self.heat) * min(1.0, dt / (2 if self.fault == "overheat" else 20))
        self.busy += load * dt * CORES * TICKS
        self.idle += (1 - load) * dt * CORES * TICKS
        self.write("proc/stat", f"cpu  {self.busy * 0.8:.0f} 0 {self.busy * 0.2:.0f} {self.idle:.0f} 0 0 0 0 0 0\n")
        self.write("proc/meminfo", f"MemTotal:       {MEMORY_KB} kB\nMemFree:        5120000 kB\nMemAvailable:   {MEMORY_KB * (0.82 - 0.2 * load):.0f} kB\n")
        self.write("sys/class/thermal/thermal_zone0/temp", round(self.heat * 1000))
        self.write("sys/class/hwmon/hwmon0/temp1_input", round(self.heat * 1000))
        self.write("sys/class/hwmon/hwmon1/in0_lcrit_alarm", int(self.fault == "undervoltage"))
        self.write("sys/class/hwmon/hwmon2/fan1_input", round(fan))
        climate, inertial = "sys/bus/iio/devices/iio:device0/", "sys/bus/iio/devices/iio:device1/"
        if self.fault != "sensor":
            self.write(f"{climate}in_temp_input", round((self.room + 0.4 * math.sin(self.at / 90) + self.dice.gauss(0, 0.02)) * 1000))
            self.write(f"{climate}in_humidityrelative_input", round((45 + 2 * math.sin(self.at / 130)) * 1000))
            self.write(f"{climate}in_pressure_input", f"{101.32 + 0.02 * math.sin(self.at / 200) + self.dice.gauss(0, 0.001):.6f}")
        for axis, rest in zip("xyz", (0.0, 0.0, G), strict=True):
            self.write(f"{inertial}in_accel_{axis}_raw", round((rest + self.dice.gauss(0, 0.02)) / ACCEL))
            self.write(f"{inertial}in_anglvel_{axis}_raw", round(self.dice.gauss(0, 0.002) / GYRO))

    def break_sensor(self) -> None:
        for file in (self.root / "sys/bus/iio/devices/iio:device0").glob("in_*"):
            file.unlink()

    def close(self) -> None:
        self.done.set()
        shutil.rmtree(self.root, ignore_errors=True)


class SimulatedInputs(Inputs):
    """The pins of the model. Lines have the names that they have on a Raspberry Pi."""

    def __init__(self, board: Board, wanted: dict[str, tuple[str, str]]) -> None:
        self.board, self.wanted, self.open = board, wanted, {}
        for line, pull in wanted.values():
            if line not in {f"GPIO{n}" for n in range(2, 28)}:
                raise DriverError("UNKNOWN_LINE", f"A Raspberry Pi has no line called {line}. There are GPIO2 to GPIO27.")
            board.levels.setdefault(line, int(pull == "up"))

    def read(self) -> dict[str, int]:
        return {name: self.board.levels[line] for name, (line, _) in self.wanted.items()}


class VirtualPi(ComputerDriver):
    simulated = True
    board: Board | None = None

    def open_system(self) -> Linux:
        self.board = Board(zlib.crc32(self.device_id.encode()), self.config.get("room", {"value": 22})["value"])
        return Linux(self.board.root)

    def open_inputs(self) -> Inputs:
        assert self.board
        return SimulatedInputs(self.board, parse_inputs(str(self.config.get("inputs", "door=GPIO17:up, button=GPIO27:up"))))

    def disk(self) -> float:
        return 31.4  # of a simulated memory card

    def disconnect(self) -> None:
        super().disconnect()
        if self.board:
            self.board.close()
            self.board = None

    @capability("sim.set_input", motion=False, exclusive=["inputs"], params={"input": {"type": "string", "required": True, "help": "Its name, such as door"}, "high": {"type": "boolean", "required": True}}, description="Set a digital input of the simulated board.")
    def set_input(self, run: Execution, input: str, high: bool) -> dict:
        assert self.board and self.inputs
        if input not in self.inputs.wanted:
            raise DriverError("UNKNOWN_INPUT", f"There is no input called {input}. There are: {', '.join(self.inputs.wanted) or 'none'}.")
        self.board.levels[self.inputs.wanted[input][0]] = int(high)
        return {"input": input, "high": high}

    @capability("sim.inject_fault", motion=False, exclusive=["inputs"], params={"fault": {"type": "string", "required": True, "enum": ["none", "overheat", "undervoltage", "sensor", "disconnect"]}},
                description="Break the simulated board on purpose, to see how the system reacts.")
    def inject(self, run: Execution, fault: str) -> dict:
        assert self.board
        self.board.fault = fault
        if fault == "sensor":
            time.sleep(0.15)  # the model may be writing its last value
            self.board.break_sensor()
        if fault == "disconnect":
            self.report_lost("The simulated board lost its power.")
        return {"injected": fault}


if __name__ == "__main__":
    serve(VirtualPi())
