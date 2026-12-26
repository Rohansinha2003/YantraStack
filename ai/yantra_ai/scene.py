"""What the camera sees, and where that is in relation to the places the robot knows."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from yantrastack.errors import YantraError
from yantrastack.robot import Robot

from .vision import Detection, Frame, detect, grab

Json = dict[str, Any]
TABLE = "table"


@dataclass
class Place:
    id: str
    label: str
    position: tuple[float, float, float]
    size: tuple[float, float] | None = None
    free: int | None = None  # objects that still fit

    def holds(self, d: Detection) -> bool:
        if self.size is None:
            return False
        x, y, z = self.position
        bottom = d.position[2] - d.size[2] / 2
        return bool(abs(d.position[0] - x) <= self.size[0] / 2 and abs(d.position[1] - y) <= self.size[1] / 2 and abs(bottom - z) < 0.015)


@dataclass
class Item:
    number: int  # as shown to people and to language models
    seen: Detection
    place: str  # the ID of a place, or "table"

    @property
    def label(self) -> str:
        return self.seen.label

    def to_json(self) -> Json:
        return {"number": self.number, "place": self.place, **self.seen.to_json()}


@dataclass
class Scene:
    items: list[Item] = field(default_factory=list)
    places: dict[str, Place] = field(default_factory=dict)
    frame: Frame | None = None

    def where(self, item: Item) -> str:
        return "on the table" if item.place == TABLE else f"on: {self.places[item.place].label}"

    def text(self) -> str:
        if self.frame is None:
            return "This robot has no camera that looks at a work surface."
        if not self.items:
            return "The camera sees no coloured objects."
        lines = [f"{i.number}. {i.label} {self.where(i)} at x {i.seen.position[0]:.3f}, y {i.seen.position[1]:.3f} m" for i in self.items]
        return f"The camera sees {len(self.items)} object{'s' if len(self.items) > 1 else ''}:\n" + "\n".join(lines)


def places(robot: Robot) -> dict[str, Place]:
    try:
        known = robot.query("locations")
    except YantraError as exc:
        if exc.code == "UNKNOWN_QUERY":
            return {}
        raise
    out = {}
    for name, p in known.items():
        x, y, z = p["position"]["value"]
        out[name] = Place(name, p["label"], (x, y, z), (p["size"]["value"][0], p["size"]["value"][1]) if "size" in p else None, p.get("free"))
    return out


def look(robot: Robot, camera: str = "top") -> Scene:
    """Take a picture and work out what is where. Only the picture is used, never the simulator's own knowledge."""
    known = places(robot)
    if not {"Camera", "RoboticArm"} <= set(robot.interfaces):
        return Scene([], known, None)
    frame = grab(robot, camera)
    found = sorted(detect(frame), key=lambda d: (round(float(d.position[0]), 2), float(d.position[1])))
    return Scene([Item(i + 1, d, next((p.id for p in known.values() if p.holds(d)), TABLE)) for i, d in enumerate(found)], known, frame)
