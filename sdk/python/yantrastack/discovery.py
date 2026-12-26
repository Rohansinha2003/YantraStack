"""Finds USB serial ports. Ports are listed, never opened: opening one can reset the board on it."""

from __future__ import annotations

import json
import sys
import threading
import time
from typing import Any


def ports() -> list[dict[str, Any]]:
    from serial.tools import list_ports

    found = []
    for p in list_ports.comports():
        if p.vid is None:  # not a USB device
            continue
        found.append({
            "path": p.device, "vid": f"{p.vid:04x}", "pid": f"{p.pid:04x}", "serial": p.serial_number,
            "manufacturer": p.manufacturer, "product": p.product, "location": p.location,
        })
    return sorted(found, key=lambda f: str(f["path"]))


def watch(interval: float = 2.0) -> None:
    """Print the port list whenever it changes, until standard input closes."""
    done = threading.Event()

    def wait_for_close() -> None:
        sys.stdin.read()
        done.set()

    threading.Thread(target=wait_for_close, daemon=True).start()
    last: list[dict[str, Any]] | None = None
    while not done.wait(0 if last is None else interval):
        try:
            now = ports()
        except Exception as exc:  # a driver being unloaded can make one scan fail
            print(json.dumps({"error": str(exc)}), file=sys.stderr, flush=True)
            time.sleep(interval)
            continue
        if now != last:
            print(json.dumps({"ports": now}), flush=True)
            last = now


if __name__ == "__main__":
    if "--watch" in sys.argv:
        watch()
    else:
        print(json.dumps({"ports": ports()}, indent=2))
