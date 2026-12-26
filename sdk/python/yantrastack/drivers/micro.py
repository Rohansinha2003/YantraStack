"""Driver for any board running Yantra Micro firmware."""

from __future__ import annotations

import threading
import time
from typing import Any

from ..driver import ConnectionLost, Driver, DriverError, Execution, Json, capability, value
from ..ymp import Link, LinkError, Refused

HEADER = list(range(2, 13))  # 0 and 1 carry the serial link, 13 is the LED
# processor: maker, model, pins that can be read, and whether the chip maker calibrated its sensors
BOARDS: dict[str, tuple[str, str, list[int], bool]] = {
    "atmega328p": ("Arduino", "Uno R3 / Nano", HEADER, False), "mega2560": ("Arduino", "Mega 2560", HEADER, False),
    "esp32": ("Espressif", "ESP32", [4, 13, 14, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 32, 33], False),
    "stm32f401": ("STMicroelectronics", "Nucleo F401RE", HEADER, True), "virtual-uno": ("YantraStack", "Virtual Uno", HEADER, False),
}


def convert(board: str, channel: str, raw: int, unit: str) -> Json:
    """Turn raw converter counts into a quantity, keeping the count and stating how far to trust it."""
    if unit != "adc":  # these boards do the conversion themselves and report thousandths
        base = {"mdegC": "degC", "mV": "V"}.get(unit)
        trusted = board in BOARDS and BOARDS[board][3]
        return value(round(raw / 1000, 3), base, quality="factory-calibrated" if trusted else "uncalibrated") if base else value(raw, unit, quality="unknown")
    if channel == "temp":
        # Arduino's published fit. Readings of individual ATmega328P chips differ by 30 degC or more.
        return value(round((raw - 324.31) / 1.22), "degC", raw=raw, quality="uncalibrated", uncertainty=30)
    if channel == "vcc" and raw > 0:  # 1.1 V reference measured against the supply; the reference is within 10 %
        return value(round(1.1 * 1024 / raw, 2), "V", raw=raw, quality="uncalibrated", uncertainty=0.5)
    return value(raw, "adc", quality="raw")


class MicroDriver(Driver):
    simulated = False
    link: Link | None = None

    def port(self) -> str:
        return str(self.config["port"])

    def descriptor(self) -> Json:
        return {
            "manufacturer": "unknown", "model": "Yantra Micro board", "hardware_revision": "unknown", "firmware_version": "unknown",
            "serial": None, "protocol": "ymp/1 over USB serial", "simulated": self.simulated, "frames": [], "units": {"temperature": "degC", "supply": "V"},
            "limits": {}, "calibration": {"status": "uncalibrated", "revision": ""}}

    def connect(self) -> Json:
        self.done = threading.Event()
        self.beat = time.monotonic()
        self.lost: str | None = None
        try:
            self.link = Link(self.port(), int(self.config.get("baud", 115200)), self.heard)
            info = self.link.hello()
            caps = self.link.request("CAPS", tries=3)[0].split(",")
            self.channels = [c for c in caps if c not in ("led", "din")]
            self.link.request("LINK 5000", tries=3)
            self.link.request("BEAT 500", tries=3)
        except (LinkError, Refused) as exc:
            if self.link:
                self.link.close()
            raise DriverError("CONNECTION_LOST", str(exc)) from None
        self.board = info.get("board", "unknown")
        maker, model, pins, calibrated = BOARDS.get(self.board, ("unknown", self.board, [], False))
        return {"manufacturer": maker, "model": model, "hardware_revision": self.board, "firmware_version": info.get("fw", "unknown"), "serial": info.get("uid"),
                "limits": {"digital_input_pins": pins}, "calibration": {"status": "calibrated" if calibrated else "uncalibrated", "revision": "factory" if calibrated else ""}}

    def heard(self, kind: str, text: str) -> None:
        self.beat = time.monotonic()
        if kind == "DONE":
            self.done.set()
        elif kind == "LOST":
            self.lost = text
            self.report_lost(text)
        elif kind == "IDLE":
            self.emit("link_idle", {"after_ms": int(text)}, "warning")

    def ask(self, command: str, tries: int = 2) -> list[str]:
        if self.link is None or self.lost:
            raise ConnectionLost(self.lost or "The board is not connected.")
        try:
            return self.link.request(command, tries=tries)
        except LinkError as exc:
            raise ConnectionLost(str(exc)) from None
        except Refused as exc:
            raise DriverError(str(exc), f"The board refused {command.split()[0]}: {exc}.") from None

    def get_status(self) -> Json:
        silent = time.monotonic() - self.beat
        if self.lost or silent > 2.5:
            return {"health": "fault", "connection": "lost", "message": self.lost or f"The board has been silent for {silent:.1f} s."}
        try:
            words = dict(w.split("=", 1) for w in self.ask("STAT"))
        except ConnectionLost as exc:
            return {"health": "fault", "connection": "lost", "message": exc.message}
        assert self.link is not None
        damaged = int(words["bad"]) + self.link.damaged
        return {"health": "warning" if damaged > 20 or words["rst"] == "watchdog" else "ok", "connection": "ok", "uptime_ms": int(words["up"]),
                "free_memory_bytes": int(words["free"]) or None, "damaged_frames": damaged, "reset_reason": words["rst"]}

    def read_state(self, channels: list[str] | None = None) -> Json:
        names = {"temp": "temperature", "vcc": "supply"}
        sensors = {}
        for c in self.channels:
            channel, raw, unit = self.ask(f"READ {c}")
            sensors[names.get(channel, channel)] = convert(self.board, channel, int(raw), unit)
        return {"channels": {"sensors": sensors}}

    def query(self, name: str, params: Json) -> Any:
        if name == "digital":
            pin, level = self.ask(f"DIN {int(params['pin'])}")
            return {"pin": int(pin), "high": level == "1"}
        return super().query(name, params)

    @capability("led.identify", motion=False, exclusive=["led"], description="Blink the board's own LED three times.")
    def identify(self, run: Execution) -> Json:
        self.done.clear()
        self.ask("IDENT", tries=1)
        try:
            for i in range(30):
                if self.done.wait(0.1):
                    return {"pulses": 3}
                if self.lost:
                    raise ConnectionLost(self.lost)
                run.check()
                run.progress(min(0.95, i / 9), "Blinking")
        except BaseException:
            if not self.lost:
                self.ask("STOP")
            raise
        raise DriverError("NO_CONFIRMATION", "The board did not report that it finished blinking.")

    def disconnect(self) -> None:
        if self.link:
            self.link.close()
            self.link = None
