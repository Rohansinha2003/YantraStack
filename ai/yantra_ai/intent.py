"""The only thing a language model or interpreter may produce: a choice from closed lists.

There are no coordinates, joint values or free commands in an intent. It names an action from
``ACTIONS``, the number of an object the camera has seen, and the ID of a place the robot knows.
``check`` applies to every provider alike, so a wrong or manipulated answer goes no further.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from yantrastack.robot import Robot

from .scene import Scene

Json = dict[str, Any]
MAX_STEPS = 8


@dataclass(frozen=True)
class Action:
    capability: str
    meaning: str
    needs_object: bool = False
    needs_place: bool = False


ACTIONS: dict[str, Action] = {
    "pick_and_place": Action("arm.pick_and_place", "pick up one object and put it at a place", True, True),
    "go_home": Action("arm.home", "return the arm to its rest position"),
    "navigate": Action("base.navigate_to", "go to a place", False, True),
    "stand": Action("body.stand", "stand upright"),
    "wave": Action("body.wave", "wave a hand"),
    "open_gripper": Action("gripper.open", "open the gripper"),
    "close_gripper": Action("gripper.close", "close the gripper"),
    "identify": Action("led.identify", "blink the light of the board"),
}


class NotUnderstood(Exception):
    """The request cannot be turned into steps. The message is meant for the person who asked."""


@dataclass
class Choice:
    action: str
    object: int | None = None
    place: str | None = None


@dataclass
class Intent:
    steps: list[Choice] = field(default_factory=list)
    question: str = ""  # something is unclear, and the person has to decide
    answer: str = ""  # the request needs no movement


@dataclass
class Context:
    """Everything a provider is told."""

    robot: Json
    actions: dict[str, Action]
    scene: Scene
    sensors: Json

    @classmethod
    def of(cls, robot: Robot, scene: Scene) -> Context:
        offered = set(robot.capabilities())
        try:
            sensors = robot.read("sensors").get("sensors", {})
        except Exception:  # a robot without sensors
            sensors = {}
        return cls({"id": robot.id, "model": robot.info["model"], "simulated": robot.simulated}, {n: a for n, a in ACTIONS.items() if a.capability in offered}, scene, sensors)


def check(raw: Any, context: Context) -> Intent:
    """Turn a provider's answer into an Intent, or refuse it."""
    if not isinstance(raw, dict) or not isinstance(raw.get("steps", []), list):
        raise NotUnderstood("The interpreter gave an answer in an unknown form.")
    question, answer = (str(raw.get(k) or "").strip()[:1000] for k in ("question", "answer"))
    if question:
        return Intent([], question, answer)
    steps = raw.get("steps", [])
    if len(steps) > MAX_STEPS:
        raise NotUnderstood(f"This needs {len(steps)} steps. At most {MAX_STEPS} are planned at once; please split it.")
    numbers = {i.number for i in context.scene.items}
    out = []
    for s in steps:
        if not isinstance(s, dict) or s.get("action") not in context.actions:
            raise NotUnderstood(f"{context.robot['id']} cannot do this. It can: {can_do(context)}.")
        action, item, place = context.actions[s["action"]], s.get("object"), s.get("place")
        if action.needs_object and (isinstance(item, bool) or not isinstance(item, int) or item not in numbers):
            raise NotUnderstood("The interpreter chose an object that the camera does not see.")
        if action.needs_place and place not in context.scene.places:
            raise NotUnderstood("The interpreter chose a place that this robot does not know.")
        out.append(Choice(s["action"], item if action.needs_object else None, place if action.needs_place else None))
    if not out and not answer:
        raise NotUnderstood("I did not find anything to do in this request.")
    return Intent(out, "", answer)


def can_do(context: Context) -> str:
    return "; ".join(a.meaning for a in context.actions.values()) or "nothing that can be asked for in words"
