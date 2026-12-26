"""Robots that find their own way through the warehouse: mapping, path planning, driving and docking.

Everything here works with a wanted speed and turn rate, so it is the same for wheels and for legs.
"""

from __future__ import annotations

import copy
import itertools
import math
import threading
import time
from collections.abc import Callable
from typing import Any

import mujoco
import numpy as np
from yantrastack.driver import ConnectionLost, Execution, Json, TaskFailed, capability, refuse, value

from .base import SimDriver, orientation, yaw_of
from .engine import Engine, rounded
from .warehouse import BLUE, CELL, DARK, GREY, HALF, LIGHT, RUBBER, STATIONS, Grid, warehouse

CHARGER = 180.0  # watts at the dock
ROBOTS = (1, 1, 0, 1, 1, 1)  # groups of shapes that the laser scanner sees: not the robot itself


class FloorDriver(SimDriver):
    """Subclasses build a robot and turn ``command``, a speed and a turn rate, into motion."""

    trunk = "chassis"  # the body that carries everything
    imu_frame = "base"
    lidar_at = (0.10, 0.29)  # in front of the middle, and over the floor
    layers: tuple[float, ...] = (0.0,)  # downward slopes of the laser beams
    reach = (0.25, 0.25, 0.24)  # from the middle to the front, to the back, and to each side with some room
    radius = 0.33  # of the circle around the robot
    max_speed, max_turn = 0.8, 1.6
    steer, settle = 3.0, 2.6  # turn rate for each radian of error, on the way and on the spot
    arrival, facing = 0.02, 0.012  # how exactly it stops and turns
    pass_by = 0.0  # within this distance it does not turn around for a target it has just passed
    capacity, standby = 240.0, 18.0  # of the battery in Wh, and what the robot needs when it stands still in W
    power, done = 0.0, 0.0

    def descriptor(self) -> Json:
        return self.base_descriptor(["world", "map", "base", "lidar", *self.frames()], {
            "speed": value(self.max_speed, "m/s"), "turn_rate": value(self.max_turn, "rad/s"), "radius": value(self.radius, "m"),
            "workspace": {"min": value([-HALF[0], -HALF[1], 0], "m", "world"), "max": value([HALF[0], HALF[1], 1], "m", "world")}})

    def connect(self) -> Json | None:
        self.engine = e = Engine(self.build(), float(self.config.get("speed", 1.0)))
        e.always_on = True  # the battery drains even when the robot stands still
        self.trunk_id = e.model.body(self.trunk).id
        self.angles = np.linspace(-math.pi, math.pi, 181)[:-1]
        self.beams = np.concatenate([np.stack([np.cos(self.angles), np.sin(self.angles), np.full(180, -slope)], axis=1) for slope in self.layers])
        self.stretch = np.linalg.norm(self.beams, axis=1)  # the beams have a horizontal length of one
        self.prepare()
        self.after_reset()
        self.rest()
        e.controller = self.control
        self.begin()
        return None

    def prepare(self) -> None:
        """Look up whatever the control needs in the model."""

    def rest(self) -> None:
        assert self.engine
        mujoco.mj_forward(self.engine.model, self.engine.data)

    def after_reset(self) -> None:
        self.grid = Grid(self.radius)
        self.command = [0.0, 0.0]  # wanted speed and turn rate
        self.odometry = np.array(STATIONS["dock"][:3])
        self.charge = float(self.config.get("charge", 0.92))

    def memory(self) -> Json:
        return {"charge": self.charge, "odometry": [float(v) for v in self.odometry]}

    def recall(self, saved: Json) -> None:
        self.charge, self.odometry = saved["charge"], np.array(saved["odometry"])

    # --- What a robot does in its own way ---

    def move(self, dt: float) -> None:
        """One step of control, on the physics thread."""
        raise NotImplementedError

    def work(self) -> float:
        """What the motors take from the battery, in watts."""
        raise NotImplementedError

    def still(self) -> bool:
        """The robot stands and is not about to move."""
        raise NotImplementedError

    def speeds(self) -> tuple[float, float]:
        """How fast it moves ahead, and how fast it turns."""
        raise NotImplementedError

    def resting(self) -> tuple[float, float, float]:
        """Where the robot comes to rest if it is told to stop now."""
        return self.pose()

    def approach(self, rest: float) -> float:
        """How fast to go with ``rest`` metres to the target."""
        return math.sqrt(2 * 0.5 * rest) + 0.03

    def ready(self, run: Execution) -> None:
        """Get up, or whatever it takes before driving."""

    # --- Control, on the physics thread ---

    def control(self, dt: float) -> None:
        self.move(dt)
        self.power = self.standby + self.work()
        if self.docked() and self.still():
            self.power -= CHARGER
        self.charge = float(np.clip(self.charge - self.power * dt / 3600 / self.capacity, 0, 1))

    def docked(self) -> bool:
        x, y, _ = self.pose()
        return math.hypot(x - STATIONS["dock"][0], y - STATIONS["dock"][1]) < 0.15

    def pose(self) -> tuple[float, float, float]:
        d = self.e.data
        return float(d.xpos[self.trunk_id][0]), float(d.xpos[self.trunk_id][1]), yaw_of(d.xquat[self.trunk_id])

    def eye(self) -> tuple[float, float, float]:
        """Where the laser scanner is, and where it points."""
        x, y, yaw = self.pose()
        return x + self.lidar_at[0] * math.cos(yaw), y + self.lidar_at[0] * math.sin(yaw), yaw

    def scan(self) -> np.ndarray:
        """Distances around the robot, along the floor; infinity where nothing is within 8 m.

        A scan is level even when the robot is not, and one from several layers has the nearest thing that is
        not the floor. This is what the usual conversion of a tilted or layered scan delivers.
        """
        e = self.e
        if self.fault == "lidar":
            raise TaskFailed("SENSOR_FAILURE", "The LiDAR does not deliver measurements. The robot stopped because it cannot see.")
        n = len(self.beams)
        with e.lock:
            x, y, yaw = self.eye()
            c, s = math.cos(yaw), math.sin(yaw)
            rays = self.beams @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1.0]])
            geoms, far = np.zeros(n, np.int32), np.zeros(n)
            mujoco.mj_multiRay(e.model, e.data, np.array([x, y, self.lidar_at[1]]), rays.ravel(), np.array(ROBOTS, np.uint8), True, -1, geoms, far, None, n, 8.0 * float(self.stretch.max()))
        floor = self.lidar_at[1] + self.beams[:, 2] * far < 0.06
        far = np.where((far < 0) | (far > 8.0) | floor, np.inf, far)
        return far.reshape(-1, 180).min(axis=0)

    # --- Reading ---

    def get_status(self) -> Json:
        s = super().get_status()
        if s["connection"] == "ok" and s["health"] != "fault" and self.charge < 0.15:
            s |= {"health": "warning", "message": f"The battery is at {self.charge * 100:.0f} %."}
        return s

    def channels(self) -> dict[str, Callable[[], Any]]:
        d = self.e.data
        x, y, yaw = self.pose()
        speed, turn = self.speeds()

        def lidar() -> Json:
            if self.fault == "lidar":
                return {"available": False}
            return {"ranges": value([None if not np.isfinite(r) else round(float(r), 3) for r in self.scan()], "m", "lidar"), "first_angle": value(round(-math.pi, 5), "rad"), "step": value(round(math.pi / 90, 6), "rad"), "range_max": value(8.0, "m")}
        return {
            "base": lambda: {"position": value([round(x, 4), round(y, 4)], "m", "map", source="simulator"), "heading": value(round(yaw, 4), "rad", "map"), "speed": value(round(speed, 3), "m/s"), "turn_rate": value(round(turn, 3), "rad/s"), "docked": self.docked()},
            "odometry": lambda: {"position": value(rounded(self.odometry[:2], 4), "m", "odom"), "heading": value(round(math.remainder(float(self.odometry[2]), 2 * math.pi), 4), "rad", "odom")},
            "battery": lambda: {"charge": value(round(self.charge * 100, 2), "%", quality="modelled"), "voltage": value(round(22.4 + 6.0 * self.charge, 2), "V", quality="modelled"), "power": value(round(self.power, 1), "W", quality="modelled"), "charging": self.power < 0},
            "imu": lambda: {"angular_velocity": value(rounded(d.sensor("gyro").data, 4), "rad/s", self.imu_frame), "acceleration": value(rounded(d.sensor("accelerometer").data, 3), "m/s^2", self.imu_frame)},
            "lidar": lidar,
            "sensors": lambda: {"battery": value(round(self.charge * 100, 2), "%", quality="modelled"), "speed": value(round(float(np.linalg.norm(d.cvel[self.trunk_id][3:5])), 3), "m/s", quality="simulated"), **self.sensors()},
            "objects": self.objects, "poses": self.e.poses}

    def sensors(self) -> Json:
        return {}

    def read_state(self, channels: list[str] | None = None) -> Json:
        with self.e.lock:
            return {"channels": {k: fn() for k, fn in self.channels().items() if not channels or k in channels}}

    def scene(self) -> Json:
        return {**self.e.scene(), "bounds": {"min": [-HALF[0], -HALF[1], 0], "max": [HALF[0], HALF[1], 1]}, "joints": [], "locations": self.locations(), "follow": self.trunk}

    def locations(self) -> Json:
        return {n: {"label": label, "position": value([x, y, 0], "m", "world"), "heading": value(round(h, 4), "rad", "map")} for n, (x, y, h, label) in STATIONS.items()}

    def frames(self) -> dict[str, str]:
        """Frames besides the usual ones, and the bodies they are fixed to."""
        return {}

    def query(self, name: str, params: Json) -> Any:
        if name == "locations":
            return self.locations()
        if name == "frames":
            level = np.array([1, 0, 0, 0])
            floor = {"position": value([0, 0, 0], "m", "world"), "orientation": orientation(level)}
            with self.e.lock:
                x, y, yaw = self.pose()
                bodies = {n: (b, *self.e.pose(b)) for n, b in self.frames().items()}
            return {"world": floor, "map": floor,
                    "base": {"position": value(rounded([x, y, 0]), "m", "world"), "orientation": orientation(np.array([math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)])), "moves": True},  # on the floor below the robot
                    "lidar": {"position": value([self.lidar_at[0], 0, self.lidar_at[1]], "m", "base"), "orientation": orientation(level, "base"), "moves": True},
                    **{n: {"position": value(rounded(p), "m", "world"), "orientation": orientation(q), "moves": True, "body": b} for n, (b, p, q) in bodies.items()}}
        if name == "map":
            blocked = np.pad(self.grid.fixed | self.grid.seen, 1, constant_values=True).T  # the walls stand around the floor
            return {"resolution": value(CELL, "m"), "origin": value([-HALF[0] - CELL, -HALF[1] - CELL], "m", "map"), "width": blocked.shape[1], "height": blocked.shape[0], "layout": "rows from south to north, 1 is occupied, ? is unknown",
                    "rows": ["".join("1" if c else "0" for c in row) for row in blocked]}
        return super().query(name, params)

    # --- Driving ---

    def goal(self, args: Json) -> tuple[float, float, float | None, str]:
        heading = args["heading"]["value"] if "heading" in args else None
        if "destination" in args:
            if args["destination"] not in STATIONS:
                raise TaskFailed("UNKNOWN_LOCATION", f"There is no place called {args['destination']}. There are: {', '.join(STATIONS)}.")
            x, y, h, label = STATIONS[args["destination"]]
            return x, y, h if heading is None else heading, label
        x, y = args["position"]["value"]
        return x, y, heading, "The target"

    def duration(self, path: np.ndarray, heading: float | None) -> float:
        """About how long it takes to follow a path, in seconds."""
        legs = np.diff(path, axis=0)
        length = float(np.linalg.norm(legs, axis=1).sum())
        return length / (self.max_speed * 0.85) + 2.5 + 0.8 * (len(path) - 2)

    def validate_command(self, capability: str, args: Json) -> Json:
        with self.e.lock:
            x, y, _ = self.pose()
        if capability.startswith("base.") and self.charge < 0.10 and args.get("destination") != "dock":
            return refuse("LOW_BATTERY", f"The battery is at {self.charge * 100:.0f} %. The robot only goes to its dock now.")
        if capability != "base.navigate_to":
            return {"valid": True, "issues": [], "basis": ""}
        try:
            gx, gy, heading, label = self.goal(args)
        except TaskFailed as exc:
            return refuse(exc.code, exc.message)
        path = self.grid.path((x, y), (gx, gy))
        if path is None:
            return refuse("NO_PATH", f"{label} cannot be reached without touching an obstacle.")
        length = float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())
        return {"valid": True, "issues": [], "basis": "", "distance": value(round(length, 3), "m"), "duration_s": round(self.duration(path, heading), 1),
                "tool_path": value([[round(float(a), 3), round(float(b), 3), 0.02] for a, b in path], "m", "world")}

    def ahead(self, reach: float) -> tuple[float, np.ndarray]:
        """Free distance in front of the robot, and every point the LiDAR sees (map frame)."""
        ranges = self.scan()
        ok = np.isfinite(ranges)
        px, py = ranges[ok] * np.cos(self.angles[ok]), ranges[ok] * np.sin(self.angles[ok])
        nose = self.reach[0] - self.lidar_at[0]
        front = (px > -self.lidar_at[0]) & (np.abs(py) < self.reach[2]) & (px < reach + nose)
        x, y, yaw = self.eye()
        c, s = math.cos(yaw), math.sin(yaw)
        return float((px[front] - nose).min()) if front.any() else math.inf, np.stack([x + c * px - s * py, y + s * px + c * py], axis=1)

    def clearance(self, direction: float) -> float:
        """Free distance in front of the robot, or behind it if ``direction`` is negative."""
        ranges = self.scan()
        ok = np.isfinite(ranges)
        along = (self.lidar_at[0] + ranges[ok] * np.cos(self.angles[ok])) * math.copysign(1, direction)
        near = (along > 0) & (np.abs(ranges[ok] * np.sin(self.angles[ok])) < self.reach[2])
        return float(along[near].min()) - self.reach[0 if direction > 0 else 1] if near.any() else math.inf

    def halt(self) -> None:
        """Stop, and wait until the robot stands still. The runtime waits for this only a few seconds, so slow motion is left for the time being."""
        self.command[:] = [0.0, 0.0]
        e, waited = self.e, threading.Event()
        slow = e.speed if 0 < e.speed < 1 else None
        if slow:
            e.speed = 1.0
        for _ in range(500):
            if self.still():
                break
            waited.wait(0.005)
        if slow and e.speed == 1.0:
            e.speed = slow

    def turn_to(self, run: Execution, heading: float, base: float = 0.0, stage: str = "Turning") -> None:
        for _ in range(6000):
            self.pace(run)
            error = math.remainder(heading - self.resting()[2], 2 * math.pi)
            if abs(error) < self.facing and abs(self.speeds()[1]) < max(0.08, self.max_turn / 2 * (self.facing > 0.02)):
                break
            self.command[:] = [0.0, float(np.clip(self.settle * error, -self.max_turn, self.max_turn))]
            if base:
                run.progress(base, stage)
        self.halt()

    def pace(self, run: Execution) -> None:
        """One control step of 40 ms of simulated time. Stops the robot while paused, and when cancelled."""
        if self.fault == "disconnect":
            raise ConnectionLost("The simulated controller stopped answering.")
        if self.charge <= 0:
            raise TaskFailed("BATTERY_EMPTY", "The battery is empty.")
        self.watch()
        while not run.running.is_set() and not run.cancelled.is_set():
            self.command[:] = [0.0, 0.0]
            run.progress(self.done, "Paused")
            run.sleep(0.05)
        self.e.sleep(run, 0.04)
        run.check()

    def watch(self) -> None:
        """Raise if the robot does not move as it should."""

    @capability("base.navigate_to", motion=True, exclusive=["motion"], pausable=True, one_of=[["destination", "position"]], params={
        "destination": {"type": "string", "help": "Name of a station"}, "position": {"type": "numbers", "length": 2, "unit": "m", "frame": "map", "min": [-HALF[0], -HALF[1]], "max": [HALF[0], HALF[1]], "help": "Point on the map, instead of a station"},
        "heading": {"type": "number", "unit": "rad", "min": -3.15, "max": 3.15, "help": "Direction to face on arrival"}}, description="Go somewhere, planning a path around obstacles.")
    def navigate_to(self, run: Execution, **args: Any) -> Json:
        gx, gy, heading, label = self.goal(args)
        self.done = 0.0
        self.e.start_recording(run.task)
        travelled, replans, blocked = 0.0, 0, 0.0
        try:
            self.ready(run)
            x, y, _ = self.pose()
            last = np.array([x, y])
            path = self.grid.path((x, y), (gx, gy))
            if path is None:
                raise TaskFailed("NO_PATH", f"{label} cannot be reached without touching an obstacle.")
            total = float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum()) + 1e-6
            i = 1
            while i < len(path):
                self.pace(run)
                now = np.array(self.pose()[:2])
                travelled += float(np.linalg.norm(now - last))
                last = now
                x, y, yaw = self.resting()
                here = np.array([x, y])
                near = float(np.linalg.norm(path[i] - here))
                rest = near + float(np.linalg.norm(np.diff(path[i:], axis=0), axis=1).sum())
                final = i == len(path) - 1
                error = math.remainder(math.atan2(path[i][1] - y, path[i][0] - x) - yaw, 2 * math.pi)
                if near < (self.arrival if final else 0.18) or (final and near < self.pass_by and abs(error) > 1):
                    i += 1
                    continue
                free, points = self.ahead(1.2)
                speed = self.max_speed * max(0.0, 1 - abs(error) / 0.7)
                speed = min(speed, self.approach(near if final else near + 0.10))
                if free < near:
                    speed = min(speed, math.sqrt(max(0.0, 2 * 0.5 * (free - 0.18))))
                self.command[:] = [speed, float(np.clip(self.steer * error, -self.max_turn, self.max_turn))]
                self.done = float(np.clip(1 - rest / total, 0, 0.97))
                run.progress(self.done, "On the way" if speed > 0.02 or abs(error) > 0.1 else "Waiting for a clear path")
                blocked = blocked + 0.04 if speed < 0.02 and abs(error) < 0.1 else 0.0
                if self.grid.observe(points, float(self.e.data.time)):
                    solid = self.grid.near(self.radius - 0.05)
                    if not all(self.grid.clear(p, q, solid) for p, q in itertools.pairwise([(x, y), *path[i:]])):
                        blocked = 1.0
                if blocked > 0.8:  # something that is not on the map is in the way: go around it
                    replans += 1
                    path, i, blocked = self.grid.path((x, y), (gx, gy)), 1, 0.0
                    if path is None or replans > 12:
                        raise TaskFailed("BLOCKED", f"The way to {label.lower() if label == 'The target' else label} is blocked by something that is not on the map.")
                    self.emit("replanned", {"task": run.task, "reason": "an obstacle that is not on the map"}, "warning")
            self.halt()
            if heading is not None:
                self.turn_to(run, heading, 0.98)
            x, y, yaw = self.pose()
            return {"position": value([round(x, 4), round(y, 4)], "m", "map"), "heading": value(round(yaw, 4), "rad", "map"), "distance": value(round(travelled, 3), "m"), "replans": replans, "error": value(round(math.hypot(x - gx, y - gy), 4), "m")}
        finally:
            self.halt()
            self.e.stop_recording()

    @capability("base.drive", motion=True, exclusive=["motion"], pausable=True, params={"distance": {"type": "number", "unit": "m", "min": -3, "max": 3, "required": True, "help": "Negative goes backwards"}}, description="Go straight ahead. Stops in front of obstacles.")
    def drive(self, run: Execution, distance: Json) -> Json:
        length, direction = abs(distance["value"]), math.copysign(1, distance["value"])
        self.e.start_recording(run.task)
        try:
            self.ready(run)
            x0, y0, yaw0 = self.pose()

            def gone(p: tuple[float, float, float]) -> float:
                return ((p[0] - x0) * math.cos(yaw0) + (p[1] - y0) * math.sin(yaw0)) * direction
            while True:
                self.pace(run)
                rest = length - gone(self.resting())
                if rest < self.arrival * 0.3:
                    break
                facing = np.abs(np.where(direction > 0, self.angles, np.abs(self.angles) - math.pi)) < 0.35
                free = float(self.scan()[facing].min()) - (self.reach[0] - self.lidar_at[0] if direction > 0 else self.reach[1] + self.lidar_at[0])
                if free < 0.12 and rest > free:
                    raise TaskFailed("BLOCKED", f"An obstacle stopped the robot after {gone(self.pose()):.2f} m.")
                speed = min(self.max_speed * 0.7, self.approach(rest), math.sqrt(max(0.0, free - 0.10)) + 0.02)
                self.command[:] = [direction * speed, float(np.clip(self.steer * math.remainder(yaw0 - self.resting()[2], 2 * math.pi), -self.max_turn, self.max_turn))]
                self.done = float(np.clip(1 - rest / max(length, 1e-6), 0, 1))
                run.progress(self.done, "On the way")
            self.halt()
            x, y, _ = self.pose()
            return {"distance": value(round(math.hypot(x - x0, y - y0) * direction, 4), "m")}
        finally:
            self.halt()
            self.e.stop_recording()

    @capability("base.turn", motion=True, exclusive=["motion"], pausable=True, params={"angle": {"type": "number", "unit": "rad", "min": -3.14, "max": 3.14, "required": True, "help": "Positive turns left"}}, description="Turn on the spot.")
    def turn(self, run: Execution, angle: Json) -> Json:
        self.e.start_recording(run.task)
        try:
            self.ready(run)
            before = self.pose()[2]
            self.turn_to(run, before + angle["value"])
            return {"angle": value(round(math.remainder(self.pose()[2] - before, 2 * math.pi), 4), "rad")}
        finally:
            self.halt()
            self.e.stop_recording()

    @capability("base.follow_velocity", motion=True, exclusive=["motion"], params={"linger": {"type": "number", "unit": "s", "min": 0.5, "max": 60, "help": "How long to wait for more once the updates stop, 3 s unless given"}},
                steering={"speed": {"type": "number", "unit": "m/s", "required": True, "help": "Negative goes backwards"}, "turn_rate": {"type": "number", "unit": "rad/s", "required": True, "help": "Positive turns left"}},
                description="Drive at a speed and turn rate that the sender keeps updating, like a joystick or a navigation system. Stops when the updates stop, and in front of obstacles.")
    def follow_velocity(self, run: Execution, linger: Json | None = None) -> Json:
        patience = linger["value"] if linger else 3.0
        travelled, turned, heard = 0.0, 0.0, time.monotonic()
        self.e.start_recording(run.task)
        try:
            self.ready(run)
            x, y, yaw = self.pose()
            while True:
                self.pace(run)
                (x0, y0, yaw0), (x, y, yaw) = (x, y, yaw), self.pose()
                travelled += math.hypot(x - x0, y - y0)
                turned += math.remainder(yaw - yaw0, 2 * math.pi)
                wanted = run.wanted()
                if wanted is None:
                    self.command[:] = [0.0, 0.0]
                    if time.monotonic() - heard > patience:
                        break
                    run.progress(0.0, "Waiting for set-points")
                    continue
                heard = time.monotonic()
                speed, turn = wanted["speed"]["value"], wanted["turn_rate"]["value"]
                stop = self.resting()  # legs need another step or two
                room = self.clearance(speed) - math.hypot(stop[0] - x, stop[1] - y) - 0.08 if speed else 0.0
                fastest = self.approach(room) if room > 0 else 0.0
                self.command[:] = [float(np.clip(speed, -fastest, fastest)), turn]
                run.progress(0.0, "Held back by an obstacle" if abs(speed) > fastest + 0.02 else "Following")
            self.halt()
            x, y, yaw = self.pose()
            return {"position": value([round(x, 4), round(y, 4)], "m", "map"), "heading": value(round(yaw, 4), "rad", "map"), "distance": value(round(travelled, 3), "m"), "turned": value(round(turned, 3), "rad"), "updates": run.updates}
        finally:
            self.halt()
            self.e.stop_recording()

    def discover_capabilities(self) -> list[Json]:
        """Steering is described with the limits of this robot."""
        found = copy.deepcopy(super().discover_capabilities())
        params = next(c for c in found if c["name"] == "base.follow_velocity")["steering"]["params"]
        params["speed"] |= {"min": round(-0.7 * self.max_speed, 3), "max": self.max_speed}
        params["turn_rate"] |= {"min": -self.max_turn, "max": self.max_turn}
        return found

    @capability("sim.set_battery", motion=False, params={"charge": {"type": "number", "unit": "%", "min": 0, "max": 100, "required": True}}, description="Set the simulated battery charge.")
    def set_battery(self, run: Execution, charge: Json) -> Json:
        self.charge = charge["value"] / 100
        return {"charge": charge}


WHEEL_RADIUS, TRACK = 0.075, 0.40
ROLLING_RADIUS, ROLLING_TRACK = 0.0754, 0.402  # as measured by driving in the simulation, like calibrating a real robot
ACCELERATION = 0.7


def rover() -> str:
    x, y, heading, _ = STATIONS["dock"]
    wheels = "".join(f"""
      <body name="wheel_{side}" pos="0 {s * TRACK / 2} -0.055"><joint name="wheel_{side}" axis="0 1 0" damping="0.05"/>
        <geom name="tread_{side}" type="sphere" size="{WHEEL_RADIUS}" rgba="0 0 0 0" mass="0.8" friction="1.1 0.005 0.0001" condim="3" solref="0.008 1" solimp="0.95 0.99 0.0005" group="2"/>
        <geom name="wheel_{side}" type="cylinder" size="{WHEEL_RADIUS} 0.02" euler="1.5708 0 0" rgba="{RUBBER}" mass="0.05" contype="0" conaffinity="0" group="2"/>
        <geom name="hub_{side}" type="cylinder" size="0.035 0.022" euler="1.5708 0 0" rgba="{BLUE}" mass="0.1" contype="0" conaffinity="0" group="2"/></body>""" for side, s in (("left", 1), ("right", -1)))
    robot = f"""<body name="chassis" pos="{x} {y} 0.13" euler="0 0 {heading}">
      <freejoint name="robot"/>
      <geom name="chassis" type="box" size="0.25 0.17 0.055" rgba="{LIGHT}" mass="18" group="2"/>
      <geom name="deck" type="box" size="0.22 0.15 0.012" pos="0 0 0.067" rgba="{DARK}" mass="3" group="2"/>
      <geom name="nose" type="box" size="0.004 0.10 0.012" pos="0.252 0 0.01" rgba="{BLUE}" mass="0.05" group="2"/>
      <geom name="lidar_foot" type="cylinder" size="0.035 0.03" pos="0.10 0 0.107" rgba="{GREY}" mass="0.2" group="2"/>
      <geom name="lidar" type="cylinder" size="0.045 0.022" pos="0.10 0 0.157" rgba="{RUBBER}" mass="0.4" group="2"/>
      <geom name="caster_front" type="sphere" size="0.03" pos="0.20 0 -0.10" rgba="{GREY}" mass="0.1" friction="0.005 0 0" priority="1" group="2"/>
      <geom name="caster_back" type="sphere" size="0.03" pos="-0.20 0 -0.10" rgba="{GREY}" mass="0.1" friction="0.005 0 0" priority="1" group="2"/>
      <site name="imu" pos="0 0 0"/>
      <camera name="front" pos="0.24 0 0.10" xyaxes="0 -1 0 0 0 1" fovy="65"/>{wheels}
    </body>"""
    return warehouse("rover", robot, '<velocity name="left" joint="wheel_left" kv="6" forcerange="-12 12"/><velocity name="right" joint="wheel_right" kv="6" forcerange="-12 12"/>', "", 0.004)


class RoverDriver(FloorDriver):
    title = "Differential-drive rover, 0.8 m/s"
    note = "Rigid-body physics with rolling wheels. The battery is a simple energy model."

    def build(self) -> mujoco.MjModel:
        return mujoco.MjModel.from_xml_string(rover())

    def prepare(self) -> None:
        self.wheel_dofs = [int(self.e.model.joint(f"wheel_{s}").dofadr[0]) for s in ("left", "right")]

    def after_reset(self) -> None:
        super().after_reset()
        self.applied = [0.0, 0.0]  # the command, after limiting the acceleration
        self.wheels = (0.0, 0.0)
        self.lagging = 0.0

    def move(self, dt: float) -> None:
        assert self.engine
        d = self.engine.data
        for i, limit in ((0, ACCELERATION), (1, 4.0)):  # change speed gently
            self.applied[i] += float(np.clip(self.command[i] - self.applied[i], -limit * dt, limit * dt))
        v, w = self.applied if self.charge > 0 else (0.0, 0.0)
        d.ctrl[0], d.ctrl[1] = (v - w * ROLLING_TRACK / 2) / ROLLING_RADIUS, (v + w * ROLLING_TRACK / 2) / ROLLING_RADIUS
        left, right = float(d.joint("wheel_left").qpos[0]), float(d.joint("wheel_right").qpos[0])
        dl, dr = (left - self.wheels[0]) * ROLLING_RADIUS, (right - self.wheels[1]) * ROLLING_RADIUS
        self.wheels = (left, right)
        self.odometry[2] += (dr - dl) / ROLLING_TRACK
        self.odometry[:2] += (dl + dr) / 2 * np.array([math.cos(self.odometry[2]), math.sin(self.odometry[2])])
        slip = np.abs(d.ctrl - d.qvel[self.wheel_dofs]).max()
        self.lagging = self.lagging + dt if slip > 2.5 else 0.0

    def work(self) -> float:
        d = self.e.data
        return float(np.abs(d.actuator_force * d.qvel[self.wheel_dofs]).sum()) / 0.7

    def still(self) -> bool:
        return abs(self.applied[0]) < 0.005 and abs(self.applied[1]) < 0.01

    def speeds(self) -> tuple[float, float]:
        return self.applied[0], self.applied[1]

    def watch(self) -> None:
        if self.lagging > 0.6:
            raise TaskFailed("WHEEL_FAULT", "A wheel does not follow its command. The robot stopped.")

    def channels(self) -> dict[str, Callable[[], Any]]:
        return super().channels() | {"encoders": lambda: {"left": value(round(self.wheels[0], 4), "rad"), "right": value(round(self.wheels[1], 4), "rad")}}

    def sensors(self) -> Json:
        force = self.e.data.actuator_force
        return {"motor_left": value(round(float(force[0]), 3), "N m", quality="simulated"), "motor_right": value(round(float(force[1]), 3), "N m", quality="simulated")}

    @capability("sim.inject_fault", motion=False, params={"fault": {"type": "string", "required": True, "enum": ["none", "lidar", "camera", "wheel", "disconnect"]}}, description="Break something on purpose, to see how the system reacts.")
    def inject_fault(self, run: Execution, fault: str) -> Json:
        self.clear_fault()
        if fault == "wheel":
            with self.e.lock:
                self.e.model.actuator_forcerange[1] = (-0.01, 0.01)
        self.fault = None if fault == "none" else fault
        return {"injected": fault}
