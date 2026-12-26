"""Driver for a computer and for everything its operating system can already read.

Linux shows its hardware as files with documented units, so a sensor that has a kernel driver needs
no driver of its own here:

    thermal zones, hwmon    temperatures, fans, power monitors, the supply of a Raspberry Pi
    industrial I/O          sensors on I2C and SPI, analog inputs, inertial units
    power supplies          batteries
    leds                    the light that identifies a board
    GPIO lines              digital inputs (through libgpiod)

A virtual Raspberry Pi is this same code reading a folder that a small model keeps up to date.
On macOS only load, memory, disk and battery can be read.

Units: Documentation/ABI/testing/sysfs-bus-iio, sysfs-class-hwmon and sysfs-class-power of the Linux kernel.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..driver import Driver, DriverError, Execution, Json, capability, value

# Industrial I/O: kind -> unit, and the factor from the unit that the kernel documents
IIO = {"temp": ("degC", 1e-3), "pressure": ("Pa", 1e3), "humidityrelative": ("%", 1e-3), "voltage": ("V", 1e-3),
       "current": ("A", 1e-3), "illuminance": ("lx", 1.0), "distance": ("m", 1.0)}
IIO_NAMES = {"temp": "temperature", "humidityrelative": "humidity"}
AXES = {"accel": ("acceleration", "m/s^2", 1.0), "anglvel": ("angular_velocity", "rad/s", 1.0), "magn": ("magnetic_field", "T", 1e-4)}
HWMON = {"temp": ("temperature", "degC", 1e-3), "fan": ("fan", "1/min", 1.0), "in": ("voltage", "V", 1e-3), "curr": ("current", "A", 1e-3), "power": ("power", "W", 1e-6)}
LIGHTS = ("ACT", "led0", "act", "status", "user-led")
HOT = 80.0  # a Raspberry Pi slows down from here on


def text(path: Path) -> str:
    """The content of a small file, or nothing when it does not exist or its device does not answer."""
    try:
        return path.read_bytes().decode(errors="replace").strip("\0\n ")
    except OSError:
        return ""


def number(path: Path) -> float | None:
    try:
        return float(text(path))
    except ValueError:
        return None


@dataclass
class Source:
    """One value that a file provides: (raw + offset) x factor."""

    name: str
    unit: str
    path: Path
    factor: float = 1.0
    offset: float = 0.0

    def read(self) -> float | None:
        raw = number(self.path)
        return None if raw is None else (raw + self.offset) * self.factor


class Load:
    """How busy the processor was between two readings that are at least half a second apart."""

    def __init__(self, times: Callable[[], tuple[float, float] | None]) -> None:
        self._times, self._lock = times, threading.Lock()
        self._last, self._at = times(), time.monotonic()
        self._percent: float | None = None

    def percent(self) -> float | None:
        with self._lock:
            now = time.monotonic()
            if now - self._at < 0.5:
                return self._percent
            old, new = self._last, self._times()
            self._last, self._at = new, now
            if old and new and new[1] > old[1]:
                self._percent = round(100 * min(1.0, max(0.0, (new[0] - old[0]) / (new[1] - old[1]))), 1)
            return self._percent


class Linux:
    """Reads the files of a Linux system below ``root``."""

    def __init__(self, root: Path = Path("/")) -> None:
        self.root = root
        self.proc, self.sys = root / "proc", root / "sys"
        self.load = Load(self._times)
        self.sources: list[Source] = []
        self.motion: list[tuple[str, str, float, list[Path], float]] = []

    def _times(self) -> tuple[float, float] | None:
        """Time in use and time in total, in ticks. Guest time is already part of user time."""
        words = text(self.proc / "stat").split("\n")[0].split()
        if len(words) < 8 or words[0] != "cpu":
            return None
        ticks = [float(w) for w in words[1:9]]
        return sum(ticks) - ticks[3] - ticks[4], sum(ticks)

    def identity(self) -> Json:
        kernel = text(self.proc / "sys/kernel/osrelease")
        about = {"firmware_version": f"Linux {kernel}".strip(), "manufacturer": "unknown", "model": "Linux computer", "hardware_revision": "unknown"}
        if tree := text(self.proc / "device-tree/model"):  # boards: "Raspberry Pi 5 Model B Rev 1.0"
            model, _, revision = tree.partition(" Rev ")
            about |= {"model": model, "manufacturer": "Raspberry Pi" if model.startswith("Raspberry Pi") else model.split()[0], "hardware_revision": revision or "unknown"}
        elif product := text(self.sys / "class/dmi/id/product_name"):
            about |= {"model": product, "manufacturer": text(self.sys / "class/dmi/id/sys_vendor") or "unknown", "hardware_revision": text(self.sys / "class/dmi/id/product_version") or "unknown"}
        return about

    def find(self) -> None:
        """Look for sensors. Names stay the same as long as the same sensors are attached."""
        found: list[Source] = []
        self.motion = []
        zones = {}
        for zone in sorted((self.sys / "class/thermal").glob("thermal_zone*")):
            kind = text(zone / "type")
            zones[kind.replace("-", "_")] = zone
            processor = re.search(r"cpu|pkg|soc", kind, re.I) and not any(s.name == "processor_temperature" for s in found)
            found.append(Source("processor_temperature" if processor else f"{kind}_temperature", "degC", zone / "temp", 1e-3))
        for chip in sorted((self.sys / "class/hwmon").glob("hwmon*"), key=lambda p: int(re.sub(r"\D", "", p.name) or 0)):
            name = text(chip / "name")
            if name.replace("-", "_") in zones:  # the kernel lists thermal zones a second time here
                continue
            for file in sorted(chip.glob("*_input")):
                match = re.fullmatch(r"(temp|fan|in|curr|power)(\d+)_input", file.name)
                if not match or (match[1] not in ("temp", "fan") and not name.startswith("ina")):  # voltages of a mainboard have no known scale
                    continue
                what, unit, factor = HWMON[match[1]]
                label = text(chip / f"{match[1]}{match[2]}_label") or (match[2] if len(list(chip.glob(f"{match[1]}*_input"))) > 1 else "")
                found.append(Source(f"{name}_{label}_{what}" if label else f"{name}_{what}", unit, file, factor))
        for device in sorted((self.sys / "bus/iio/devices").glob("iio:device*")):
            found += self._attached(device)
        seen: Counter[str] = Counter()
        for s in found:  # two chips of the same kind are told apart by a number
            name = re.sub(r"[^a-z0-9]+", "_", s.name.lower()).strip("_")
            seen[name] += 1
            s.name = name if seen[name] == 1 else f"{name}_{seen[name]}"
        self.sources = found

    def _attached(self, device: Path) -> list[Source]:
        out, chip = [], text(device / "name") or device.name

        def setting(kind: str, channel: str, what: str, other: float) -> float:
            for name in (f"in_{kind}{channel}_{what}", f"in_{kind}_{what}"):  # of this channel, or shared by all of its kind
                if (v := number(device / name)) is not None:
                    return v
            return other
        for file in sorted(device.glob("in_*")):
            match = re.fullmatch(r"in_([a-z]+)(\d*)_(input|raw)", file.name)
            if not match or match[1] not in IIO or (match[3] == "raw" and file.with_name(f"in_{match[1]}{match[2]}_input").exists()):
                continue
            unit, factor = IIO[match[1]]
            name = text(device / f"in_{match[1]}{match[2]}_label") or f"{IIO_NAMES.get(match[1], match[1])}{match[2]}"
            raw = match[3] == "raw"
            out.append(Source(f"{chip}_{name}", unit, file, factor * (setting(match[1], match[2], "scale", 1.0) if raw else 1.0), setting(match[1], match[2], "offset", 0.0) if raw else 0.0))
        for kind, (name, unit, factor) in AXES.items():
            files = [device / f"in_{kind}_{axis}_raw" for axis in "xyz"]
            if all(f.exists() for f in files) and not any(m[0] == name for m in self.motion):
                self.motion.append((name, unit, factor * setting(kind, "", "scale", 1.0), files, setting(kind, "", "offset", 0.0)))
        return out

    def memory(self) -> float | None:
        words = dict(re.findall(r"^(\w+):\s+(\d+)", text(self.proc / "meminfo"), re.M))
        total, free = float(words.get("MemTotal", 0)), float(words.get("MemAvailable", 0))
        return round(100 * (1 - free / total), 1) if total else None

    def imu(self) -> Json:
        out = {}
        for name, unit, factor, files, offset in self.motion:
            values = [number(f) for f in files]
            if None not in values:
                out[name] = value([round((v + offset) * factor, 5) for v in values if v is not None], unit, "imu")
        return out

    def battery(self) -> Json | None:
        for supply in sorted((self.sys / "class/power_supply").glob("*")):
            if text(supply / "type") == "Battery" and text(supply / "scope") != "Device" and (charge := number(supply / "capacity")) is not None:  # not that of a mouse
                out: Json = {"charge": value(charge, "%"), "charging": text(supply / "status") in ("Charging", "Full")}
                volts = number(supply / "voltage_now")
                return out | ({"voltage": value(round(volts / 1e6, 2), "V")} if volts else {})
        return None

    def low_supply(self) -> bool:
        """A Raspberry Pi reports when its supply voltage has been too low."""
        return any(text(c / "name") == "rpi_volt" and text(c / "in0_lcrit_alarm") == "1" for c in (self.sys / "class/hwmon").glob("hwmon*"))

    def light(self) -> Path | None:
        """The status light, if this program may switch it."""
        return next((p for n in LIGHTS if os.access((p := self.sys / "class/leds" / n) / "trigger", os.W_OK)), None)


class Portable:
    """The same through psutil, on systems that do not show their hardware as files."""

    def __init__(self) -> None:
        import psutil

        self.psutil = psutil
        self.sources: list[Source] = []

        def times() -> tuple[float, float]:
            t = psutil.cpu_times()
            return sum(t) - t.idle, sum(t)
        self.load = Load(times)

    def identity(self) -> Json:
        if platform.system() != "Darwin":
            return {"manufacturer": "unknown", "model": f"{platform.system()} computer", "hardware_revision": "unknown", "firmware_version": platform.platform()}
        import subprocess

        def ask(name: str) -> str:
            return subprocess.run(["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True, timeout=5).stdout.strip()
        return {"manufacturer": "Apple", "model": f"{'MacBook' if self.battery() else 'Mac'} with {ask('machdep.cpu.brand_string') or platform.machine()}", "hardware_revision": ask("hw.model") or "unknown", "firmware_version": f"macOS {platform.mac_ver()[0]}"}

    def find(self) -> None:
        pass

    def memory(self) -> float | None:
        m = self.psutil.virtual_memory()
        return float(round(100 * (1 - m.available / m.total), 1))

    def imu(self) -> Json:
        return {}

    def battery(self) -> Json | None:
        b = self.psutil.sensors_battery()
        return {"charge": value(float(round(b.percent, 1)), "%"), "charging": bool(b.power_plugged)} if b else None

    def low_supply(self) -> bool:
        return False

    def light(self) -> Path | None:
        return None


class Inputs:
    """Digital inputs of a board. A line is only ever read, never driven."""

    def __init__(self, wanted: dict[str, tuple[str, str]]) -> None:
        self.wanted, self.open = wanted, {}  # type: dict[str, tuple[str, str]], dict[str, Any]
        if not wanted:
            return
        try:
            import gpiod  # type: ignore[import-not-found, unused-ignore]
            from gpiod.line import Bias, Direction, Value  # type: ignore[import-not-found, unused-ignore]
        except ImportError:
            raise DriverError("NOT_INSTALLED", "Digital inputs need the package gpiod, which exists for Linux only. Install it with: pip install 'yantrastack[pi]'") from None
        self.high = Value.ACTIVE
        chips = [str(p) for p in sorted(Path("/dev").glob("gpiochip*")) if gpiod.is_gpiochip_device(str(p))]
        for name, (line, pull) in wanted.items():
            for path in chips:
                with gpiod.Chip(path) as chip:
                    try:
                        chip.line_offset_from_id(line)
                    except (OSError, ValueError):
                        continue
                bias = {"up": Bias.PULL_UP, "down": Bias.PULL_DOWN}.get(pull, Bias.AS_IS)
                try:
                    self.open[name] = gpiod.request_lines(path, consumer="yantrastack", config={line: gpiod.LineSettings(direction=Direction.INPUT, bias=bias)})
                except OSError as exc:
                    raise DriverError("RESOURCE_BUSY", f"The line {line} cannot be read: {exc}.") from None
                break
            else:
                raise DriverError("UNKNOWN_LINE", f"No GPIO chip of this computer has a line called {line}.")

    def read(self) -> dict[str, int]:
        return {name: int(self.open[name].get_value(self.wanted[name][0]) == self.high) for name in self.wanted}

    def close(self) -> None:
        for request in self.open.values():
            request.release()
        self.open = {}


def parse_inputs(told: str) -> dict[str, tuple[str, str]]:
    """``door=GPIO17:up, button=GPIO27`` -> name: (line, pull)"""
    out: dict[str, tuple[str, str]] = {}
    for part in filter(None, (p.strip() for p in told.split(","))):
        match = re.fullmatch(r"([a-z][a-z0-9_]{0,30})\s*=\s*([\w.]+)(?::(up|down))?", part)
        if not match or match[1] in out:
            raise DriverError("INVALID_CONFIG", f"Cannot read the digital input {part!r}. Write for example: door=GPIO17:up, button=GPIO27")
        out[match[1]] = (match[2], match[3] or "")
    return out


class ComputerDriver(Driver):
    """The computer that this program runs on."""

    simulated = False
    system: Linux | Portable
    inputs: Inputs | None = None
    battery: Json | None = None

    def open_system(self) -> Linux | Portable:
        return Linux() if platform.system() == "Linux" else Portable()

    def open_inputs(self) -> Inputs:
        return Inputs(parse_inputs(str(self.config.get("inputs", ""))))

    def disk(self) -> float | None:
        used = shutil.disk_usage("/")
        return round(100 * (1 - used.free / used.total), 1)

    def descriptor(self) -> Json:
        return {"manufacturer": "unknown", "model": "Computer", "hardware_revision": "unknown", "firmware_version": "unknown", "serial": None,  # a serial number would identify its owner
                "protocol": "operating system", "simulated": self.simulated, "frames": ["imu"], "units": {"temperature": "degC", "load": "%"},
                "limits": {"processor_temperature": {"value": HOT, "unit": "degC"}}, "calibration": {"status": "not-applicable", "revision": ""}}

    def connect(self) -> Json:
        self.system = self.open_system()
        self.system.find()
        self.inputs = self.open_inputs()
        self.expected = {s.name for s in self.system.sources if s.read() is not None}
        self.missing: set[str] = set()
        has = ["Device", "Sensor"] + (["Battery"] if self.system.battery() else []) + (["IMU"] if self.system.imu() else [])
        return self.system.identity() | {"interfaces": (["SimulatedDevice"] if self.simulated else []) + has}

    def disconnect(self) -> None:
        if self.inputs:
            self.inputs.close()
            self.inputs = None

    def sensors(self) -> Json:
        s, out = self.system, {}
        for name, percent in (("processor", s.load.percent()), ("memory", s.memory()), ("disk", self.disk())):
            if percent is not None:
                out[name] = value(percent, "%")
        gone = set()
        for source in s.sources:
            v = source.read()
            if v is None:
                gone.add(source.name)
            else:
                out[source.name] = value(round(v, 4), source.unit)
        gone &= self.expected
        for name in sorted(gone - self.missing):
            self.emit("sensor_lost", {"sensor": name}, "warning")
        for name in sorted(self.missing - gone):
            self.emit("sensor_back", {"sensor": name})
        self.missing = gone
        if self.inputs:
            out |= {name: value(level, "1") for name, level in self.inputs.read().items()}
        return out

    def read_state(self, channels: list[str] | None = None) -> Json:
        made: dict[str, Callable[[], Any]] = {"sensors": self.sensors}
        if self.system.battery():
            made["battery"] = self.system.battery
        if self.system.imu():
            made["imu"] = self.system.imu
        return {"channels": {k: read() for k, read in made.items() if not channels or k in channels}}

    def get_status(self) -> Json:
        problems = [f"{name} stopped answering" for name in sorted(self.missing)]
        hot = next((s.read() for s in self.system.sources if s.name == "processor_temperature"), None)
        if hot is not None and hot >= HOT:
            problems.append(f"the processor is {hot:.0f} degC hot and slows down")
        if self.system.low_supply():
            problems.append("the supply voltage was too low; use a stronger power supply")
        said = "; ".join(problems)
        return {"health": "warning" if problems else "ok", "connection": "ok", "message": said[:1].upper() + said[1:]}

    def discover_capabilities(self) -> list[Json]:
        return [c for c in super().discover_capabilities() if c["name"] != "led.identify" or self.system.light()]

    @capability("led.identify", motion=False, exclusive=["led"], description="Blink the status light three times.")
    def identify(self, run: Execution) -> Json:
        light = self.system.light()
        if light is None:
            raise DriverError("UNSUPPORTED_CAPABILITY", "This computer has no light that this program may switch.")
        before = re.search(r"\[(.+?)\]", text(light / "trigger"))  # "none [mmc0] timer": what drives it now
        full = str(int(number(light / "max_brightness") or 1))
        try:
            self.switch(light / "trigger", "none")
            for i in range(3):
                run.progress(i / 3, "Blinking")
                self.switch(light / "brightness", full)
                run.sleep(0.25)
                self.switch(light / "brightness", "0")
                run.sleep(0.25)
        finally:
            self.switch(light / "trigger", before[1] if before else "none")
        return {"pulses": 3}

    @staticmethod
    def switch(path: Path, to: str) -> None:
        try:
            path.write_text(to)
        except OSError as exc:
            raise DriverError("PERMISSION_DENIED", f"The light cannot be switched: {exc.strerror}.") from None
