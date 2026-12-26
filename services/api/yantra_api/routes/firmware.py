"""Firmware packages, and the deliberate step of writing one to a board."""

from __future__ import annotations

import contextlib
from typing import Any

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from yantrastack import firmware
from yantrastack.errors import YantraError

from ..schemas import DeviceOut, FirmwareOut, InstallFirmware
from ..store import firmware_version
from ..web import Admin, Who
from .common import Shared
from .system import note, save

router = APIRouter(prefix="/api/v1", tags=["firmware"])


@router.get("/firmware", response_model=list[FirmwareOut])
def list_firmware(who: Who, shared: Shared) -> Any:
    """Signed packages on this computer. Nothing is downloaded."""
    return [about for about, _ in firmware.packages(shared.settings.home)]


@router.post("/firmware/packages", response_model=FirmwareOut, status_code=201)
async def upload_firmware(request: Request, who: Admin, shared: Shared) -> Any:
    """Keep a signed .yfw file. Send the file as the body of the request. This does not touch any board."""
    path = await save(request, shared.settings.home / "tmp", ".yfw")
    try:
        about = await run_in_threadpool(firmware.add, shared.settings.home, path)
    finally:
        path.unlink(missing_ok=True)
    with shared.db.session() as s:
        firmware_version(s, about["processor"], about["version"], about["sha256"], about["signed_by"])
    note(shared, who, "firmware.add", f"{about['board']} {about['version']}")
    return about


@router.post("/devices/{device}/firmware", response_model=DeviceOut)
def install_firmware(device: str, body: InstallFirmware, who: Admin, shared: Shared) -> Any:
    """Write a package to an Arduino board. The old program is saved first, and the new one has to answer."""
    path = next((p for about, p in firmware.packages(shared.settings.home) if (about["board"], about["version"]) == (body.board, body.version)), None)
    if path is None:
        raise YantraError("UNKNOWN_PACKAGE", f"There is no trusted firmware {body.version} for {body.board} on this computer.")
    with shared.edge.open(who) as runtime:
        d = runtime.call("devices.get", device=device)
        if d["simulated"]:
            raise YantraError("SIMULATED_DEVICE", f"{device} is simulated. It runs the firmware that was built together with this version.")
        if d["driver"] != "yantra-micro":
            raise YantraError("NOT_SUPPORTED", f"{device} does not run Yantra Micro firmware.")
        runtime.call("devices.disconnect", device=device)
        try:
            done = firmware.upload(path, str(d["config"]["port"]))
            note(shared, who, "firmware.install", device, {"version": done["version"], "previous_program": done["backup"]})
        finally:
            with contextlib.suppress(YantraError):
                runtime.call("devices.connect", device=device)
        return runtime.call("devices.get", device=device)
