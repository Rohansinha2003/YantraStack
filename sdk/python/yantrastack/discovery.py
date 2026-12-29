"""Finds what is plugged in: USB serial ports and cameras.

Both are listed, never opened: opening a port can reset the board on it, and opening a camera switches it on.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

MAC_CAMERAS_EVERY_S = 30.0  # asking macOS starts a program, so it is not asked at every look


def ports() -> list[dict[str, Any]]:
    from serial.tools import list_ports

    found = []
    for p in list_ports.comports():
        if p.vid is None:  # not a USB device
            continue
        found.append({
            "kind": "serial", "path": p.device, "vid": f"{p.vid:04x}", "pid": f"{p.pid:04x}", "serial": p.serial_number,
            "manufacturer": p.manufacturer, "product": p.product, "location": p.location,
        })
    return sorted(found, key=lambda f: str(f["path"]))


def cameras(root: Path = Path("/")) -> list[dict[str, Any]]:
    """Cameras in the order in which OpenCV counts them."""
    if sys.platform == "darwin" and root == Path("/"):
        return _mac_cameras()
    found = []
    for node in sorted((root / "sys/class/video4linux").glob("video*"), key=lambda n: int(n.name.removeprefix("video"))):
        def text(name: str, at: Path = node) -> str | None:
            try:
                return (at / name).read_text(errors="replace").strip() or None
            except OSError:
                return None
        if text("index") != "0":  # the others carry data about the pictures
            continue
        usb = next((p for p in (node / "device").resolve().parents if (p / "idVendor").exists()), None)
        if usb is None:  # boards list video codecs and other parts that are no cameras
            continue
        found.append({"kind": "camera", "path": f"/dev/{node.name}", "number": int(node.name.removeprefix("video")), "vid": text("idVendor", usb) or "", "pid": text("idProduct", usb) or "",
                      "manufacturer": text("manufacturer", usb), "product": text("name") or "Camera", "location": usb.name})
    return found


def _mac_cameras() -> list[dict[str, Any]]:
    """What macOS says about its cameras. OpenCV counts them in the order of their unique IDs."""
    try:
        said = subprocess.run(["/usr/sbin/system_profiler", "SPCameraDataType", "-json"], capture_output=True, text=True, timeout=20, check=True).stdout
        known = json.loads(said).get("SPCameraDataType", [])
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    known = sorted((c for c in known if c.get("spcamera_unique-id") and c.get("_name")), key=lambda c: str(c["spcamera_unique-id"]))
    names = [str(c["_name"]) for c in known]
    return [{"kind": "camera", "path": n if names.count(n) == 1 else str(c["spcamera_unique-id"]), "number": i, "manufacturer": None, "product": n, "location": None} for i, (n, c) in enumerate(zip(names, known, strict=True))]


def watch(interval: float = 2.0) -> None:
    """Print the list whenever it changes, until standard input closes."""
    done = threading.Event()

    def wait_for_close() -> None:
        sys.stdin.read()
        done.set()

    threading.Thread(target=wait_for_close, daemon=True).start()
    last: list[dict[str, Any]] | None = None
    seen, looked = [], None  # type: list[dict[str, Any]], float | None
    while not done.wait(0 if last is None else interval):
        try:
            if sys.platform != "darwin" or looked is None or time.monotonic() - looked > MAC_CAMERAS_EVERY_S:
                seen, looked = cameras(), time.monotonic()
            now = ports() + seen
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
        print(json.dumps({"ports": ports() + cameras()}, indent=2))
