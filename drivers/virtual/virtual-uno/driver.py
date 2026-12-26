"""Runs the board firmware as a local process and connects to it like any other board."""

import os
import shutil
import subprocess
import zlib
from pathlib import Path

from yantrastack.driver import DriverError, Execution, capability, serve
from yantrastack.drivers.micro import MicroDriver


def find_firmware(configured: str | None) -> str:
    root = Path(__file__).resolve().parents[3]
    places = [configured, os.environ.get("YANTRA_MICRO_HOST"), root / "build/release/firmware/host/yantra-micro-host",
              root / "build/debug/firmware/host/yantra-micro-host", root / "bin/yantra-micro-host", shutil.which("yantra-micro-host")]
    for place in places:
        if place and os.access(place, os.X_OK):
            return str(place)
    raise DriverError("FIRMWARE_MISSING", "yantra-micro-host has not been built. Run: make build")


class VirtualUno(MicroDriver):
    simulated = True
    process: subprocess.Popen[str] | None = None

    def port(self) -> str:
        uid = f"sim-{zlib.crc32(self.device_id.encode()) % 10**6:06d}"
        self.process = subprocess.Popen([find_firmware(self.config.get("firmware")), uid], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        assert self.process.stdout is not None
        return self.process.stdout.readline().strip()

    @capability("sim.inject_fault", motion=False, exclusive=["led"], params={"fault": {"type": "string", "required": True, "enum": ["hang", "garbage", "unplug"]}},
                description="Break the virtual board on purpose, to see how the system reacts.")
    def inject(self, run: Execution, fault: str) -> dict:
        assert self.process is not None and self.process.stdin is not None
        self.process.stdin.write(fault + "\n")
        self.process.stdin.flush()
        return {"injected": fault}

    def disconnect(self) -> None:
        super().disconnect()
        if self.process:
            self.process.kill()
            self.process.wait()
            self.process = None


if __name__ == "__main__":
    serve(VirtualUno())
