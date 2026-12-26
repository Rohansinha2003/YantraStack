"""Builds, signs, checks and uploads Yantra Micro firmware (.yfw packages)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Any

from . import __version__, packaging
from .client import home_dir
from .errors import YantraError
from .paths import root

# board -> (processor it reports in HELLO, avrdude part, avrdude programmer, baud rate)
BOARDS: dict[str, tuple[str, str | None, str | None, int]] = {
    "uno": ("atmega328p", "atmega328p", "arduino", 115200),
    "nano": ("atmega328p", "atmega328p", "arduino", 57600),
    "mega": ("mega2560", "atmega2560", "wiring", 115200),
    "esp32": ("esp32", None, None, 0),
    "stm32": ("stm32f401", None, None, 0),
}


class FirmwareError(YantraError):
    """Firmware could not be built, is not trustworthy, or does not fit the board."""


def platformio() -> list[str]:
    local = root() / ".tools/pio-venv/bin/pio"
    found = str(local) if local.exists() else shutil.which("pio")
    if not found:
        raise FirmwareError("NOT_INSTALLED", "PlatformIO is needed for this. Install it with: make firmware-tools")
    return [found]


def avrdude() -> list[str]:
    """The program that writes to Arduino boards: the one on this computer, or the one PlatformIO brings."""
    if found := os.environ.get("YANTRA_AVRDUDE") or shutil.which("avrdude"):
        return [found]
    return [*platformio(), "pkg", "exec", "-p", "tool-avrdude", "--", "avrdude"]


def _run(argv: list[str], cwd: Path | None = None) -> str:
    env = {**os.environ}
    if (root() / ".tools").is_dir():
        env.setdefault("PLATFORMIO_CORE_DIR", str(root() / ".tools/platformio"))
    done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True)
    if done.returncode:
        raise FirmwareError("COMMAND_FAILED", f"{Path(argv[0]).name} failed: {(done.stderr or done.stdout).strip()[-600:]}")
    return done.stdout + done.stderr


def build(board: str, key: str = "developer") -> Path:
    _run([*platformio(), "run", "-e", board], root() / "firmware")
    folder = root() / "build/firmware" / board
    image = folder / ("firmware.hex" if BOARDS[board][1] else "firmware.bin")
    return package(image, board, folder.parent / f"yantra-micro-{board}-{__version__}.yfw", key)


def package(image: Path, board: str, output: Path, key: str = "developer") -> Path:
    data = image.read_bytes()
    manifest = json.dumps({"schema": "yantra.firmware/v1", "board": board, "processor": BOARDS[board][0], "version": __version__, "file": image.name,
                           "sha256": hashlib.sha256(data).hexdigest()}, sort_keys=True).encode()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in ((image.name, data), ("MANIFEST.json", manifest), ("SIGNATURE.json", json.dumps(packaging.sign(manifest, packaging.load_key(key))).encode())):
            z.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), content)
    return output


def _open(path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        with zipfile.ZipFile(path) as z:
            raw, signature = z.read("MANIFEST.json"), json.loads(z.read("SIGNATURE.json"))
            packaging.verify_signature(raw, signature)
            info = json.loads(raw)
            image = z.read(info["file"])
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise FirmwareError("INVALID_FIRMWARE", f"{path} is not a Yantra firmware package: {exc}") from None
    if hashlib.sha256(image).hexdigest() != info["sha256"]:
        raise FirmwareError("INVALID_FIRMWARE", "The firmware image was changed after it was signed.")
    if info["board"] not in BOARDS or not re.fullmatch(r"\d+\.\d+\.\d+", info["version"]):
        raise FirmwareError("INVALID_FIRMWARE", f"The package names an unknown board or version: {info['board']} {info['version']}.")
    return info, image


def check(path: Path) -> dict[str, Any]:
    """Verify the signature and the image, and return the package's manifest."""
    return _open(path)[0]


def packages(home: Path) -> list[tuple[dict[str, Any], Path]]:
    """Packages on this computer: uploaded ones, those of a release, and those built here."""
    out = []
    for source, folder in (("registry", home / "firmware"), ("bundled", root() / "share/firmware"), ("built here", root() / "build/firmware")):
        for path in sorted(folder.glob("*.yfw")):
            try:
                info = check(path)
            except YantraError:
                continue  # damaged, or signed by a key that is not trusted
            out.append(({**{k: info[k] for k in ("board", "processor", "version", "sha256")}, "signed_by": signer(path), "source": source}, path))
    return out


def signer(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        return packaging.verify_signature(z.read("MANIFEST.json"), json.loads(z.read("SIGNATURE.json")))


def add(home: Path, upload: Path) -> dict[str, Any]:
    """Keep an uploaded package. Its signature must come from a trusted key."""
    info = check(upload)
    target = home / "firmware" / f"yantra-micro-{info['board']}-{info['version']}.yfw"
    if target.exists() and check(target)["sha256"] != info["sha256"]:
        raise FirmwareError("VERSION_EXISTS", f"Firmware {info['version']} for {info['board']} is already stored with other contents.")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    shutil.copyfile(upload, target)
    return next(about for about, path in packages(home) if path == target)


def identify(port: str) -> dict[str, str] | None:
    """What is on the board now, or None if it does not run Yantra Micro."""
    from .ymp import Link, LinkError, Refused

    try:
        link = Link(port, 115200, lambda kind, text: None)
    except LinkError as exc:
        raise FirmwareError("CONNECTION_LOST", str(exc)) from None
    try:
        return link.hello()
    except (LinkError, Refused):
        return None
    finally:
        link.close()


def upload(path: Path, port: str, *, force: bool = False, tool: list[str] | None = None) -> dict[str, Any]:
    """Check the package, check the board, keep a copy of the old program, write, and verify."""
    info, image = _open(path)
    processor, part, programmer, baud = BOARDS[info["board"]]
    if part is None or programmer is None:
        raise FirmwareError("NOT_SUPPORTED", f"Upload to {info['board']} with PlatformIO: cd firmware && pio run -e {info['board']} -t upload --upload-port {port}")
    before = identify(port)
    if before and before.get("board") != processor and not force:
        raise FirmwareError("WRONG_BOARD", f"The board at {port} is a {before.get('board')}, but this firmware is for {processor}.")
    backup = home_dir() / "firmware-backups" / time.strftime(f"{info['board']}-%Y%m%d-%H%M%S.hex")
    backup.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    new = backup.with_name(".new.hex")
    new.write_bytes(image)
    base = [*(tool or avrdude()), "-p", part, "-c", programmer, "-P", port, "-b", str(baud), "-D"]
    try:
        _run([*base, "-U", f"flash:r:{backup}:i"])
        _run([*base, "-U", f"flash:w:{new}:i"])  # avrdude reads the flash back and compares it
    finally:
        new.unlink(missing_ok=True)
    time.sleep(2)  # the bootloader hands over to the new program
    after = identify(port)
    if not after or after.get("fw") != info["version"]:
        raise FirmwareError("UPLOAD_UNCONFIRMED", f"The new firmware did not answer. The previous program was saved as {backup}.", {"backup": str(backup)})
    return {"board": after.get("board"), "version": after.get("fw"), "previous": before, "backup": str(backup)}
