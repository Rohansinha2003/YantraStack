"""What robots on legs have in common: standing up, keeping the balance, falling over, and noticing it.

The gait classes stand in for the controller that a manufacturer ships with such a robot. It keeps the
balance by itself and takes only a walking speed, a height and gestures. YantraStack never sees single motors.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise
from typing import Any

import mujoco
import numpy as np
from yantrastack.driver import ControlLost, Execution, Json, capability, refuse, value

from .base import orientation
from .engine import rounded
from .mobile import FloorDriver
from .warehouse import STATIONS

G = 9.81


def turned(p: Any, angle: float) -> np.ndarray:
    """A direction on the floor, turned to the left."""
    c, s = math.cos(angle), math.sin(angle)
    return np.array([c * p[0] - s * p[1], s * p[0] + c * p[1]])


def rotation(axis: str, angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    return np.array({"x": ((1, 0, 0), (0, c, -s), (0, s, c)), "y": ((c, 0, s), (0, 1, 0), (-s, 0, c)), "z": ((c, -s, 0), (s, c, 0), (0, 0, 1))}[axis], dtype=float)


def plain(v: Any) -> Any:
    """The same data without NumPy, so that it can be sent as JSON."""
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    return [plain(x) for x in v] if isinstance(v, list | tuple) else v


def like(example: Any, v: Any) -> Any:
    """Undo ``plain``: the example shows which parts were arrays."""
    if isinstance(example, np.ndarray):
        return np.array(v, dtype=float)
    if isinstance(example, dict):
        return {k: like(example.get(k), x) for k, x in v.items()}
    return v


def crouching(low: float, tall: float) -> Json:
    return {"height": {"type": "number", "unit": "m", "min": low, "max": tall, "required": True, "help": "Height of the hips over the floor"}}


class Gait:
    """Moves the joints of one robot. ``begin`` takes over a robot that stands."""

    keep: tuple[str, ...] = ()  # what a copy of the simulation needs to go on in the same way
    height = tall = 0.0  # of the hips over the floor: now, and when standing upright
    low = 0.0  # the deepest crouch

    def __init__(self, model: mujoco.MjModel, data: mujoco.MjData, trunk: int) -> None:
        self.m, self.d, self.trunk = model, data, trunk
        self.command = [0.0, 0.0]  # speed ahead and turn rate
        self.wanted = self.height = self.tall

    def begin(self) -> None:
        raise NotImplementedError

    def control(self, dt: float) -> None:
        raise NotImplementedError

    def still(self) -> bool:
        raise NotImplementedError

    def resting(self) -> np.ndarray:
        """Where the robot will stand if it is told to stop now: x, y and heading."""
        raise NotImplementedError

    def lower(self, dt: float) -> None:
        """Come closer to the wanted height, at 0.15 m/s."""
        self.height += max(-0.15 * dt, min(0.15 * dt, self.wanted - self.height))

    def state(self) -> Json:
        return {k: plain(getattr(self, k)) for k in ("command", "wanted", "height", *self.keep)}

    def load(self, saved: Json) -> None:
        for k, v in saved.items():
            setattr(self, k, like(getattr(self, k), v))


class LeggedDriver(FloorDriver):
    trunk = imu_frame = "trunk"
    gait: Gait
    feet: tuple[str, ...] = ()  # bodies, in the order of their force sensors
    pass_by = 0.08
    settling = 2.5  # seconds it takes to start and to stop
    down = False

    def make_gait(self) -> Gait:
        raise NotImplementedError

    def stance(self) -> dict[str, float]:
        """The angle of every joint when standing upright, and the ``height`` of the trunk."""
        raise NotImplementedError

    def prepare(self) -> None:
        m = self.e.model
        self.joints = [(m.joint(j).name, int(m.joint(j).qposadr[0]), int(m.joint(j).dofadr[0])) for j in m.actuator_trnid[:, 0].tolist()]  # in the order of the motors
        self.ranges = {name: rounded(m.joint(name).range, 4) for name, _, _ in self.joints}
        self.dofs = np.array([dof for _, _, dof in self.joints])
        self.places = np.array([place for _, place, _ in self.joints])

    def after_reset(self) -> None:
        super().after_reset()
        self.gait = self.make_gait()
        self.gait.command = self.command
        self.down = False
        self.waited = 0.0
        self.shove = (0.0, 0.0, 0.0)  # force in x and y, and until when
        self.stood: dict[str, np.ndarray] = {}  # where each foot was under the trunk in the last step
        self.measured = np.zeros(3)  # speed ahead, sideways and turn rate, over the last quarter of a second

    def rest(self) -> None:
        d = self.e.data
        x, y, heading, _ = STATIONS["dock"]
        stance = self.stance()
        d.joint("robot").qpos[:] = (x, y, stance.pop("height"), math.cos(heading / 2), 0, 0, math.sin(heading / 2))
        for name, angle in stance.items():
            d.joint(name).qpos[0] = angle
        mujoco.mj_forward(self.e.model, d)
        self.gait.begin()

    def memory(self) -> Json:
        return super().memory() | {"gait": self.gait.state(), "down": self.down, "waited": self.waited, "measured": plain(self.measured), "stood": plain(self.stood)}

    def recall(self, saved: Json) -> None:
        super().recall(saved)
        self.gait.load(saved["gait"])
        self.command = self.gait.command
        self.down, self.waited, self.measured, self.stood = saved["down"], saved["waited"], np.array(saved["measured"]), {k: np.array(v) for k, v in saved["stood"].items()}

    # --- Control, on the physics thread ---

    def move(self, dt: float) -> None:
        assert self.engine
        d = self.engine.data
        up = float(d.xmat[self.trunk_id][8])
        fx, fy, until = self.shove
        d.xfrc_applied[self.trunk_id, :2] = (fx, fy) if d.time < until else (0, 0)
        if not self.down and (up < 0.7 or float(d.xpos[self.trunk_id][2]) < 0.5 * self.gait.height):
            self.down = True
            self.emit("fell", {"tilt_deg": round(math.degrees(math.acos(max(-1.0, min(1.0, up)))))}, "error")
        if self.down or self.charge <= 0:  # the motors only slow down the fall
            d.ctrl[:] = d.qpos[self.places]
            return
        self.waited += dt
        if self.waited > 1.5 * dt:  # 250 times a second are enough; the stiffness of the motors is part of the physics
            self.gait.control(self.waited)
            self.reckon(self.waited)
            self.waited = 0.0

    def reckon(self, dt: float) -> None:
        """Dead reckoning: a foot on the floor stands still, so the robot moves against it."""
        d = self.e.data
        body, at = d.xmat[self.trunk_id].reshape(3, 3), d.xpos[self.trunk_id]
        yaw = math.atan2(body[1, 0], body[0, 0])
        rate = float(body[2] @ d.sensor("gyro").data)
        under = {f: turned((d.xpos[self.foot_ids[f]] - at)[:2], -yaw) for f in self.feet}
        steps = [self.stood[f] - under[f] for f in self.feet if f in self.stood and self.force(f) > 15]
        self.stood = under
        if steps:
            self.odometry[:2] += turned(np.mean(steps, axis=0), float(self.odometry[2]))
        self.odometry[2] += rate * dt
        speed = np.array([*turned(d.qvel[:2], -yaw), rate])
        self.measured += (speed - self.measured) * min(1.0, dt / 0.25)

    @property
    def foot_ids(self) -> dict[str, int]:
        if not hasattr(self, "_foot_ids"):
            self._foot_ids = {f: int(self.e.model.body(f).id) for f in self.feet}
        return self._foot_ids

    def force(self, foot: str) -> float:
        """How hard a foot presses on the floor, in newtons."""
        return float(self.e.data.sensor(foot).data[0])

    def work(self) -> float:
        d = self.e.data
        torque = d.actuator_force
        return float(np.abs(torque * d.qvel[self.dofs]).sum()) / 0.75 + 0.02 * float((torque * torque).sum())  # friction and heat in the windings

    def still(self) -> bool:
        return self.down or self.gait.still()

    def speeds(self) -> tuple[float, float]:
        return (0.0, 0.0) if self.gait.still() else (float(self.measured[0]), float(self.measured[2]))

    def watch(self) -> None:
        if self.down:
            raise ControlLost("FELL_OVER", "The robot fell over. Look at it, and set it up again before going on.")

    def halt(self) -> None:
        self.command[:] = [0.0, 0.0]
        if not self.down:
            super().halt()

    # --- Reading ---

    def frames(self) -> dict[str, str]:
        return {"trunk": self.trunk}

    def get_status(self) -> Json:
        s = super().get_status()
        return s | {"health": "fault", "message": "The robot lies on the floor. Reset the simulation to set it up again."} if self.down and s["connection"] == "ok" else s

    def posture(self) -> str:
        if self.down:
            return "fallen"
        if not self.gait.still():
            return "walking"
        return "standing" if self.gait.height > self.gait.tall - 0.02 else "crouching"

    def channels(self) -> dict[str, Callable[[], Any]]:
        d = self.e.data
        return super().channels() | {
            "joints": lambda: {name: value(round(float(d.qpos[place]), 4), "rad", limits=self.ranges[name]) for name, place, _ in self.joints},
            "body": lambda: {"position": value(rounded(d.xpos[self.trunk_id], 4), "m", "world"), "orientation": orientation(d.xquat[self.trunk_id]), "balanced": not self.down, "posture": self.posture(), "height": value(round(self.gait.height, 3), "m")},
            "feet": lambda: {f: value(round(self.force(f), 1), "N", quality="simulated") for f in self.feet}}

    def sensors(self) -> Json:
        torque = self.e.data.actuator_force
        return {"tilt": value(round(math.acos(max(-1.0, min(1.0, float(self.e.data.xmat[self.trunk_id][8])))), 4), "rad", quality="simulated"), "hardest_motor": value(round(float(np.abs(torque).max()), 1), "N m", quality="simulated")}

    # --- Tasks ---

    def duration(self, path: np.ndarray, heading: float | None) -> float:
        legs = np.diff(path, axis=0)
        way = [self.pose()[2], *(math.atan2(y, x) for x, y in legs), *([] if heading is None else [heading])]
        turns = sum(max(0.0, abs(math.remainder(b - a, 2 * math.pi)) - 0.1) for a, b in pairwise(way))
        return float(np.linalg.norm(legs, axis=1).sum()) / (self.max_speed * 0.95) + turns / (self.max_turn * 0.9) + self.settling

    def validate_command(self, capability: str, args: Json) -> Json:
        if self.down and not capability.startswith("sim."):
            return refuse("FELL_OVER", "The robot lies on the floor. Set it up again first.")
        return super().validate_command(capability, args)

    def ready(self, run: Execution) -> None:
        """Every walk begins upright."""
        self.reach_height(run, self.gait.tall)

    def reach_height(self, run: Execution, height: float) -> None:
        self.gait.wanted = height
        while abs(self.gait.height - height) > 0.001:
            self.pace(run)

    @capability("body.stand", motion=True, exclusive=["motion"], description="Stand upright.")
    def stand(self, run: Execution) -> Json:
        return self.settle_at(run, self.gait.tall)

    def settle_at(self, run: Execution, height: float) -> Json:
        self.reach_height(run, height)
        self.e.sleep(run, 0.3)
        self.watch()
        return {"height": value(round(self.gait.height, 3), "m")}

    @capability("sim.push", motion=False, params={
        "impulse": {"type": "number", "unit": "N s", "min": 0, "max": 100, "required": True, "help": "A firm shove by a person is about 15"},
        "direction": {"type": "number", "unit": "rad", "min": -3.15, "max": 3.15, "help": "0 pushes it forwards, positive to its left"}}, description="Shove the robot, to see whether it keeps its balance.")
    def push(self, run: Execution, impulse: Json, direction: Json | None = None) -> Json:
        lasts = 0.1
        with self.e.lock:
            fx, fy = turned((impulse["value"] / lasts, 0), self.pose()[2] + (direction or {"value": 0})["value"])
            self.shove = (float(fx), float(fy), float(self.e.data.time) + lasts)
        self.e.sleep(run, 2.0)
        return {"balanced": not self.down}

    @capability("sim.inject_fault", motion=False, params={"fault": {"type": "string", "required": True, "enum": ["none", "lidar", "camera", "motor", "disconnect"], "help": "motor: one knee loses its strength"}}, description="Break something on purpose, to see how the system reacts.")
    def inject_fault(self, run: Execution, fault: str) -> Json:
        self.clear_fault()
        if fault == "motor":
            knee = next(i for i, (name, _, _) in enumerate(self.joints) if name.endswith("knee"))
            with self.e.lock:
                self.e.model.actuator_forcerange[knee] = (-1, 1)
        self.fault = None if fault == "none" else fault
        return {"injected": fault}
