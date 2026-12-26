"""Runs task files written for the first YantraStack prototype (``yantra/v1``, millimetres).

Each conversion is made here, once, and returned so it can be shown and stored. The runtime
itself never converts units or frames.
"""

from __future__ import annotations

from typing import Any

from .errors import InvalidArguments
from .robot import Robot, Task
from .units import Quantity, millimetres


def is_v1(document: Any) -> bool:
    return isinstance(document, dict) and document.get("api") == "yantra/v1"


def convert(point: list[float], frame: str, robot: Robot) -> Quantity:
    """Millimetres in a named frame to metres in the robot's world frame."""
    frames = robot.query("frames")
    if frame not in frames:
        raise InvalidArguments("FRAME_MISMATCH", f"{robot.id} has no frame called {frame}. It has: {', '.join(frames)}.")
    if frames[frame].get("moves"):
        raise InvalidArguments("FRAME_MISMATCH", f"The {frame} frame moves with the robot. A yantra/v1 file needs one that stands still.")
    if frames[frame]["orientation"]["value"] != [1, 0, 0, 0]:
        raise InvalidArguments("FRAME_MISMATCH", f"The {frame} frame is rotated, which yantra/v1 files cannot express.")
    origin = frames[frame]["position"]["value"]
    metres = millimetres(point, frame).to("m").value
    assert isinstance(metres, tuple)
    return Quantity(tuple(round(o + v, 9) for o, v in zip(origin, metres, strict=True)), "m", "world")


def task(document: dict[str, Any], robot: Robot) -> tuple[Task | None, list[str]]:
    """The equivalent task, and a description of what was converted. Sensor tasks return no task."""
    t = document.get("task", {})
    operation = t.get("operation")
    if operation == "identify":
        return robot.tasks.create("led.identify"), []
    if operation == "readSensor":
        return None, ["yantra/v1 calls this sensor chipTemperature; the device calls it temperature"]
    if operation != "pickAndPlace" or t.get("units") != "mm":
        raise InvalidArguments("INVALID_REQUEST", "This is not a yantra/v1 task that can be converted.")
    frame = document.get("frame", "table")
    pick, place = convert(t["pick"], frame, robot), convert(t["place"], frame, robot)
    notes = [f"{name}: {old} mm in {frame} is {list(new.value) if isinstance(new.value, tuple) else new.value} m in world"
             for name, old, new in (("pick", t["pick"], pick), ("place", t["place"], place))]
    return robot.tasks.create("arm.pick_and_place", pick=pick, place=place), notes
