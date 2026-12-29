"""What each interface promises. Applications rely on these promises, and the conformance suite checks them.

A device that declares an interface reports the channels, answers the queries and offers the operations
listed here, in these units. It may always offer more. ``docs/reference/interfaces.md`` is made from this table.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Any

Json = dict[str, Any]
FLAG = "true or false"
ANY = "any"


@dataclass(frozen=True)
class Interface:
    about: str
    channels: dict[str, dict[str, str]] = field(default_factory=dict)  # channel -> value -> unit; "*" stands for names that the device chooses
    queries: tuple[str, ...] = ()
    operations: tuple[str, ...] = ()  # patterns; the device offers at least one operation for each


INTERFACES: dict[str, Interface] = {
    "Device": Interface("Everything. It says what it is, reports its health, and can be read at any time without changing it."),
    "SimulatedDevice": Interface("Not hardware. Whatever it reports is calculated, and whatever it does happens in a model."),
    "Sensor": Interface("Measures something. Each value has a unit, and says how far it can be trusted when that is known.", {"sensors": {"*": ANY}}),
    "Battery": Interface("Knows how full its battery is.", {"battery": {"charge": "%", "charging": FLAG}}),
    "IMU": Interface("Feels how it turns and accelerates. At rest the acceleration points up and is about 9.81 m/s^2.", {"imu": {"angular_velocity": "rad/s", "acceleration": "m/s^2"}}),
    "GPS": Interface("Knows its place on the earth, and how exactly.", {"gps": {"latitude": "deg", "longitude": "deg", "altitude": "m", "accuracy": "m"}}),
    "Encoder": Interface("Measures how far its axes have turned or moved.", {"encoders": {"*": "rad or m"}}),
    "Motor": Interface("Drives single motors. Each reports its speed.", {"motors": {"*": "rad/s or m/s"}}, operations=("motor.*",)),
    "LiDAR": Interface("Measures distances around it in one plane, counterclockwise. A direction without an echo is empty.",
                       {"lidar": {"ranges": "m", "first_angle": "rad", "step": "rad", "range_max": "m"}}),
    "Camera": Interface("Takes pictures. The query returns a PNG or JPEG with its size and the name of the camera; without a name it uses the main one. The picture may be smaller than wanted. Cameras that measure distance add a depth picture, and say where they are.", queries=("camera",)),
    "Gripper": Interface("Holds things.", {"tool": {"gripper": "m"}}, operations=("gripper.open", "gripper.close")),
    "RoboticArm": Interface("Moves a tool with several joints.", {"joints": {"*": "rad or m"}, "tool": {"position": "m", "orientation": "1"}},
                            ("frames", "locations"), ("arm.home", "arm.move_joints", "arm.move_to")),
    "MobileBase": Interface("Drives itself over the floor.", {"base": {"position": "m", "heading": "rad", "speed": "m/s", "turn_rate": "rad/s"}, "odometry": {"position": "m", "heading": "rad"}},
                            ("frames", "locations", "map"), ("base.*",)),
    "HumanoidRobot": Interface("Walks on two legs. Its own controller keeps the balance; YantraStack only gives it high-level tasks.",
                               {"joints": {"*": "rad"}, "body": {"position": "m", "orientation": "1", "balanced": FLAG}}, ("frames",), ("body.*",)),
}


def _wrong(found: Any, unit: str) -> str | None:
    if unit == FLAG:
        return None if isinstance(found, bool) else "is not true or false"
    if not isinstance(found, dict) or "value" not in found or not isinstance(found.get("unit"), str):
        return "has no value with a unit"
    return None if unit == ANY or found["unit"] in unit.split(" or ") else f"is in {found['unit']}, not in {unit}"


def problems(declared: Iterable[str], channels: Json, operations: Iterable[str], query: Callable[[str], Any]) -> list[str]:
    """Which promises of the declared interfaces are not kept."""
    out: list[str] = []
    offered = list(operations)
    for name in declared:
        promise = INTERFACES.get(name)
        if promise is None:
            out.append(f"there is no interface called {name}")
            continue
        for channel, values in promise.channels.items():
            if channel not in channels:
                out.append(f"{name}: the channel {channel} is missing")
                continue
            for key, unit in values.items():
                for k in list(channels[channel]) if key == "*" else [key]:
                    problem = _wrong(channels[channel].get(k), unit) if k in channels[channel] else "is missing"
                    out += [f"{name}: {channel}.{k} {problem}"] if problem else []
        out += [f"{name}: no operation matches {p}" for p in promise.operations if not any(fnmatchcase(o, p) for o in offered)]
        for q in promise.queries:
            try:
                query(q)
            except Exception as exc:
                out.append(f"{name}: the query {q} is not answered ({exc})")
    return out
