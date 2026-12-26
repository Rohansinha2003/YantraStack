"""Driver for the simulated arms. The same operations work on all of them."""

from __future__ import annotations

import math
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import mujoco
import numpy as np
from yantrastack.driver import (
    ConnectionLost,
    DriverError,
    Execution,
    Json,
    TaskFailed,
    capability,
    refuse,
    value,
)

from . import cell, urdf
from .base import WORLD, SimDriver, orientation, yaw_of
from .engine import Engine, rounded
from .planning import Held, Motion, Path, Planner, Scene, Tracker, Unreachable, describe, tool_rotation

OPEN = 0.036  # distance from the tool centre to each open finger
ABOVE = 0.09  # height of the approach over an object


class Guard:
    """What the physics thread reports about a motion while it carries it out."""

    def __init__(self) -> None:
        self.problem = ""  # why it was stopped
        self.ending = False  # it may end wherever it comes to rest
        self.late = 0.0
        self.done = threading.Event()


class ArmDriver(SimDriver):
    note = "Rigid-body physics with friction grasping."

    # --- Setting up ---

    def initialize(self, device_id: str, config: Json) -> Json:
        model = config.get("model", "six-axis")
        if model == "urdf":
            if not config.get("urdf"):
                raise DriverError("INVALID_CONFIG", "model=urdf needs the path of a URDF file in urdf.")
            options: Json = {k: config[k] for k in ("tool", "tool_axis", "gripper", "home") if k in config}
            if "position" in config:
                options["position"] = config["position"]["value"]
            self.arm = urdf.load(config["urdf"], packages=[p for p in config.get("packages", "").split(":") if p], **options)
        elif model in cell.ARMS:
            self.arm = cell.ARMS[model]
        else:
            raise DriverError("INVALID_CONFIG", f"There is no model called {model}. There are: {', '.join(cell.ARMS)}, and urdf.")
        return super().initialize(device_id, config)

    def build(self) -> mujoco.MjModel:
        assert self.arm
        return mujoco.MjModel.from_xml_string(cell.workcell(self.arm))

    def descriptor(self) -> Json:
        assert self.arm
        low, high = self.arm.bounds
        self.title = self.arm.title
        return self.base_descriptor(["world", "table", "tool"], {
            "reach": self.arm.reach, "workspace": {"min": value(list(low), "m", "world"), "max": value(list(high), "m", "world")}, "payload": value(0.5, "kg"), "tool_speed": value(0.25, "m/s")})

    @property
    def gripper(self) -> bool:
        return self.arm is not None and self.arm.gripper

    def connect(self) -> Json | None:
        assert self.arm
        self.joints = list(self.arm.joints)
        self.home = np.array(self.arm.home)
        self._start(self.build(), np.array(self.arm.speeds))
        return None

    def _start(self, model: mujoco.MjModel, speeds: np.ndarray) -> None:
        self.engine = e = Engine(model, float(self.config.get("speed", 1.0)))
        self.planning = threading.RLock()
        self.planner = Planner(model, self.joints, speeds)
        self.actuators = np.array([model.actuator(j).id for j in self.joints])
        self.grip = model.actuator("grip").id if self.gripper else -1
        # Servos trail a moving target by damping/stiffness seconds. Aiming that far ahead cancels it.
        self.lead = -model.actuator_biasprm[self.actuators, 2] / model.actuator_gainprm[self.actuators, 0]
        self.fault: str | None = None
        self.holding: str | None = None
        self.seen: tuple[np.ndarray, tuple[str | None, str | None]] | None = None
        self.scene_id = ""
        self.plans: dict[tuple[str, str], tuple[list[Path], Json]] = {}
        self.rest()
        self.planner.learn_neighbours(e.data.qpos, self.home)
        self.begin()

    def rest(self) -> None:
        assert self.engine
        d = self.engine.data
        d.qpos[self.planner.qadr] = self.home
        d.ctrl[self.actuators] = self.home
        if self.gripper:
            d.ctrl[self.grip] = 0
        mujoco.mj_forward(self.engine.model, d)

    # --- Reading ---

    def after_reset(self) -> None:
        self.holding = None

    def memory(self) -> Json:
        return {"holding": self.holding}

    def recall(self, saved: Json) -> None:
        self.holding = saved["holding"]

    def joint_unit(self, name: str) -> str:
        return "m" if self.e.model.jnt_type[self.e.model.joint(name).id] == mujoco.mjtJoint.mjJNT_SLIDE else "rad"

    def read_state(self, channels: list[str] | None = None) -> Json:
        e = self.e
        with e.lock:
            d, m = e.data, e.model
            site = d.site("tcp")
            quat = np.zeros(4)
            mujoco.mju_mat2Quat(quat, site.xmat)
            width = 2 * (OPEN - float(d.joint("finger_left").qpos[0])) if self.gripper else 0.0
            hand = {"gripper": value(round(width, 4), "m"), "holding": self.holding} if self.gripper else {}
            force = {"gripper_width": value(round(width, 4), "m", quality="simulated"), "gripper_force": value(round(abs(float(d.actuator_force[self.grip])), 2), "N", quality="simulated")} if self.gripper else {}
            made: dict[str, Callable[[], Any]] = {
                "joints": lambda: {j: value(round(float(d.joint(j).qpos[0]), 5), self.joint_unit(j), limits=rounded(m.joint(j).range, 4)) for j in self.joints},
                "joint_speeds": lambda: {j: value(round(float(d.joint(j).qvel[0]), 4), self.joint_unit(j) + "/s") for j in self.joints},
                "tool": lambda: {"position": value(rounded(site.xpos), "m", "world"), "orientation": orientation(quat), **hand},
                "sensors": lambda: {**force, **{f"load_{j}": value(round(float(d.actuator_force[a]), 2), "N" if self.joint_unit(j) == "m" else "N m", quality="simulated") for j, a in zip(self.joints, self.actuators, strict=True)}},
                "objects": lambda: self.objects(),
                "poses": e.poses,
            }
            return {"channels": {k: fn() for k, fn in made.items() if not channels or k in channels}}

    def objects(self) -> Json:
        return {name: {**o, "at": self.location_of(np.array(o["position"]["value"]))} for name, o in super().objects().items()}

    def location_of(self, p: np.ndarray) -> str | None:
        if self.holding and np.linalg.norm(p - self.e.data.site("tcp").xpos) < 0.05:
            return "gripper"
        for name, at in cell.LOCATIONS.items():
            if abs(p[0] - at.position[0]) <= at.size[0] / 2 and abs(p[1] - at.position[1]) <= at.size[1] / 2 + 0.005 and 0 < p[2] - at.position[2] < 0.05:
                return name
        return "table" if -0.02 < p[2] < 0.06 and abs(p[0]) < 0.45 and abs(p[1]) < 0.30 else "floor" if p[2] < -0.3 else None

    def scene(self) -> Json:
        low, high = self.bounds()
        return {**self.e.scene(), "bounds": {"min": list(low), "max": list(high)}, "joints": self.joints, "locations": self.locations()}

    def query(self, name: str, params: Json) -> Any:
        if name == "locations":
            return self.locations()
        if name == "frames":
            quat = np.zeros(4)
            site = self.e.data.site("tcp")
            mujoco.mju_mat2Quat(quat, site.xmat)
            level = orientation(np.array([1, 0, 0, 0]))
            return {"world": {"position": value([0, 0, 0], "m", "world"), "orientation": level}, "table": {"position": value(list(cell.TABLE_ORIGIN), "m", "world"), "orientation": level},
                    "tool": {"position": value(rounded(site.xpos), "m", "world"), "orientation": orientation(quat), "moves": True}}
        return super().query(name, params)

    def locations(self) -> Json:
        return {n: {"label": at.label, "position": value(list(at.position), "m", "world"), "size": value(list(at.size), "m"), "free": len(self.free_slots(n))} for n, at in cell.LOCATIONS.items()}

    def bounds(self) -> tuple[tuple[float, ...], tuple[float, ...]]:
        assert self.arm
        return self.arm.bounds

    # --- Planning ---

    def basis(self) -> str:
        """Identifies the scene a plan was made for. It changes once anything has moved by more
        than 2 mm (or 0.01 rad), measured from the scene the last identifier stood for."""
        e = self.e
        with e.lock:
            now = np.concatenate([e.data.qpos[self.planner.qadr], *(np.concatenate(e.pose(n)) for n in e.objects())])
        state = (self.holding, self.fault)
        if self.seen is None or self.seen[1] != state or np.abs(self.seen[0] - now).max() > 0.002:
            self.seen = (now, state)
            self.scene_id = secrets.token_hex(8)
        return self.scene_id

    def validate_command(self, capability: str, args: Json) -> Json:
        if capability.startswith("sim."):
            return {"valid": True, "issues": [], "basis": ""}
        basis = self.basis()
        try:
            paths, extra = self.plan_for(capability, args)
        except Unreachable as exc:
            return refuse(exc.code, str(exc)) | {"basis": basis}
        self.plans = {(basis, repr((capability, args))): (paths, extra)}
        with self.planning:
            tool = [rounded(self.planner.forward(q)[0], 4) for p in paths for q in p.q[::max(1, len(p.q) // 24)]]
        waits = sum(0.45 for p in paths if p.grip is not None)
        return {"valid": True, "issues": [], "basis": basis, "duration_s": round((sum(p.duration for p in paths) + waits) / 1.0, 2), **extra,
                "stages": [p.stage for p in paths], "tool_path": value(tool, "m", "world")}

    def plan_for(self, capability: str, args: Json) -> tuple[list[Path], Json]:
        with self.planning:  # the planner has one scratch copy of the robot
            return self._plan_for(capability, args)

    def _plan_for(self, capability: str, args: Json) -> tuple[list[Path], Json]:
        e = self.e
        with e.lock:
            now, qpos = e.data.qpos[self.planner.qadr].copy(), e.data.qpos.copy()
        scene = Scene(qpos, self.held(qpos))
        if capability == "arm.pick_and_place":
            return self.plan_pick_and_place(args, now, qpos)
        if capability == "arm.home":
            return [self.planner.timed(self.planner.travel(scene, now, self.home), "Moving home")], {}
        if capability == "arm.move_to":
            target = np.array(args["target"]["value"])
            self.inside(target)
            _, r = self.planner.forward(now, qpos)
            yaw = args["yaw"]["value"] if "yaw" in args else math.atan2(r[1, 0], r[0, 0])
            for q in sorted(self.planner.reachable(target, tool_rotation(yaw), [now, self.home], "The target", many=True), key=lambda q: float((np.abs(q - now) / self.planner.speeds).max())):
                try:
                    return [self.planner.timed(self.planner.travel(scene, now, q), "Moving")], {}
                except Unreachable as exc:
                    problem = exc
            raise problem
        if capability == "arm.move_joints":
            q = np.array([args[j]["value"] if j in args else now[i] for i, j in enumerate(self.joints)])
            return [self.planner.timed(self.planner.travel(scene, now, q), "Moving")], {}
        return [], {}

    def inside(self, p: np.ndarray, what: str = "The target") -> None:
        low, high = self.bounds()
        if (p < np.array(low) - 1e-6).any() or (p > np.array(high) + 1e-6).any():
            raise Unreachable("OUTSIDE_WORKSPACE", f"{what} is outside the workspace of this robot.")

    def held(self, qpos: np.ndarray) -> Held | None:
        if not self.holding:
            return None
        p, r = self.planner.forward(qpos[self.planner.qadr], qpos)
        at = self.planner.m.joint(self.holding).qposadr[0]
        rotation = np.zeros(9)
        mujoco.mju_quat2Mat(rotation, qpos[at + 3:at + 7])
        return Held(self.holding, r.T @ (qpos[at:at + 3] - p), r.T @ rotation.reshape(3, 3))

    def footprint(self, name: str) -> tuple[float, float, float]:
        g = self.e.model.geom(name)
        x, y, z = g.size
        return (x, x, y) if g.type[0] == mujoco.mjtGeom.mjGEOM_CYLINDER else (x, y, z)

    def free_slots(self, name: str, moving: str | None = None) -> list[np.ndarray]:
        at = cell.LOCATIONS[name]
        others = [self.e.pose(o)[0] for o in self.e.objects() if o != moving]
        out = []
        for dx in at.slots:
            p = np.array(at.position) + [dx, 0, 0]
            if all(np.linalg.norm(o[:2] - p[:2]) > 0.05 or abs(o[2] - p[2]) > 0.08 for o in others):
                out.append(p)
        return out

    def find_object(self, args: Json) -> str:
        names = self.e.objects()
        if "object_id" in args:
            if args["object_id"] not in names:
                raise Unreachable("UNKNOWN_OBJECT", f"There is no object called {args['object_id']}. There are: {', '.join(names)}.")
            return str(args["object_id"])
        p = np.array(args["pick"]["value"])
        near = min(names, key=lambda n: float(np.linalg.norm(self.e.pose(n)[0] - p)))
        if np.linalg.norm(self.e.pose(near)[0] - p) > 0.015:
            raise Unreachable("UNKNOWN_OBJECT", "There is no object at the pick position.")
        return near

    def plan_pick_and_place(self, args: Json, now: np.ndarray, qpos: np.ndarray) -> tuple[list[Path], Json]:
        pl = self.planner
        if self.holding:
            raise Unreachable("GRIPPER_FULL", f"The gripper already holds {self.holding.replace('_', ' ')}.")
        name = self.find_object(args)
        half = self.footprint(name)
        position, quaternion = self.e.pose(name)
        rotation = np.zeros(9)
        mujoco.mju_quat2Mat(rotation, quaternion)
        if abs(rotation[8]) < 0.98:
            raise Unreachable("OBJECT_TIPPED", f"{name.replace('_', ' ')} is not standing upright, so it cannot be picked up from above.")
        self.inside(position, "The object")
        if "destination" in args:
            where = args["destination"]
            if where not in cell.LOCATIONS:
                raise Unreachable("UNKNOWN_LOCATION", f"There is no place called {where}. There are: {', '.join(cell.LOCATIONS)}.")
            spots = [s + [0, 0, half[2]] for s in self.free_slots(where, name)]
            if not spots:
                raise Unreachable("LOCATION_OCCUPIED", f"{cell.LOCATIONS[where].label} is full.")
            turns, label = [0.0], cell.LOCATIONS[where].label
        else:
            spots, turns, label = [np.array(args["place"]["value"])], [yaw_of(quaternion), 0.0], "The target"
        self.inside(spots[0], label)
        up = np.array([0, 0, 1.0])
        object_yaw = yaw_of(quaternion)
        round_ = self.e.model.geom(name).type[0] == mujoco.mjtGeom.mjGEOM_CYLINDER
        # Ways to take hold of it: across its width or its depth, from either side.
        grasps = [(a, w) for a, w in ((0.0, half[0]), (math.pi / 2, half[1]), (math.pi, half[0]), (-math.pi / 2, half[1])) if w <= OPEN - 0.004]
        if round_:
            grasps = [(a, half[0]) for a in np.arange(-math.pi, math.pi, math.pi / 6)]
        if not grasps:
            raise Unreachable("TOO_WIDE", f"{name.replace('_', ' ')} is too wide for the gripper.")
        first: Unreachable | None = None
        options = []
        for turn, width in grasps:
            yaw = math.remainder(object_yaw + turn, 2 * math.pi)
            tool = tool_rotation(yaw)
            try:
                for above in pl.reachable(position + up * ABOVE, tool, [now, self.home], "The object", many=True)[:3]:
                    options.append((float((np.abs(above - now) / pl.speeds).max()), yaw, width, tool, above))
            except Unreachable as exc:
                first = first or exc
        tried = 0
        top = self.bounds()[1][2] - 0.004
        for _, yaw, width, tool, above in sorted(options, key=lambda o: o[0]):
            tried += 1
            if tried > 14:
                break
            try:
                opened, closed = 0.0, OPEN - width
                free = Scene(qpos)
                approach = pl.travel(free, now, above)
                lower = pl.straight(above, position + up * ABOVE, position, tool, Scene(qpos, touching={name}), "The object")
                held = Held(name, np.zeros(3), tool.T @ rotation.reshape(3, 3))
                carried = qpos.copy()
                for j in ("finger_left", "finger_right"):
                    carried[pl.m.joint(j).qposadr[0]] = closed - 0.002
                lift = pl.straight(lower[-1], position, position + up * ABOVE, tool, Scene(carried, held, resting=True), "Lifting the object")
            except Unreachable as exc:
                first = first or exc
                continue
            for spot in spots:
                for turn in turns:
                    # The object may end up turned by a quarter if that is what fits.
                    for quarter in (0, math.pi, math.pi / 2, -math.pi / 2):
                        target_yaw = math.remainder(yaw - object_yaw + turn + quarter, 2 * math.pi)
                        if "destination" in args and quarter in (math.pi / 2, -math.pi / 2) and max(half[0], half[1]) > cell.LOCATIONS[args["destination"]].size[1] / 2:
                            continue
                        there = tool_rotation(target_yaw)
                        high = spot + up * min(ABOVE, top - spot[2])
                        try:
                            over = pl.reachable(high, there, [lift[-1], self.home], label)[0]
                            moving = Scene(carried, held)
                            carry = pl.travel(moving, lift[-1], over)
                            down = pl.straight(over, high, spot + [0, 0, 0.001], there, Scene(carried, held, resting=True), label)
                            after = carried.copy()
                            k = pl.m.joint(name).qposadr[0]
                            after[k:k + 3] = spot
                            final = there @ held.rotation
                            mujoco.mju_mat2Quat(after[k + 3:k + 7], final.ravel())
                            release = max(0.0, closed - 0.006)
                            for j in ("finger_left", "finger_right"):
                                after[pl.m.joint(j).qposadr[0]] = release
                            leave = pl.straight(down[-1], spot + [0, 0, 0.001], high, there, Scene(after, touching={name}), "Leaving")
                            back = pl.travel(Scene(after), leave[-1], self.home)
                        except Unreachable as exc:
                            first = first if first and first.code != "COLLISION" else exc
                            continue
                        return [
                            pl.timed(approach, "Approaching", grip=opened), pl.timed(lower, "Lowering", straight=True), pl.timed(lift, "Lifting", grip=0.034, straight=True), pl.timed(carry, "Carrying"),
                            pl.timed(down, "Placing", straight=True), pl.timed(leave, "Letting go", grip=release, straight=True), pl.timed(back, "Moving home", grip=0.0),
                        ], {"object": name, "width": value(round(2 * width, 4), "m"), "target": value(rounded(spot), "m", "world")}
        raise first or Unreachable("NO_PATH", "No way to carry the object there was found.")

    # --- Moving ---

    def planned(self, run: Execution) -> tuple[list[Path], Json]:
        """The plan that was approved, if the scene is still the same; otherwise a new one."""
        basis = self.basis()
        if run.basis and run.basis != basis:
            raise TaskFailed("STALE_PLAN", "Something moved after this task was planned. Plan it again.")
        saved = self.plans.pop((basis, repr((run.capability, run.args))), None)
        if saved:
            return saved
        try:
            return self.plan_for(run.capability, run.args)
        except Unreachable as exc:
            raise TaskFailed(exc.code, str(exc)) from None

    @contextmanager
    def moving(self, motion: Motion | Tracker, allowed: set[Any]) -> Iterator[Guard]:
        """Has the physics thread carry out a motion, and stop it if the arm is held back or touches anything that is not ``allowed``."""
        e, guard = self.e, Guard()
        limits = np.array([0.02 if self.joint_unit(j) == "m" else 0.12 for j in self.joints])

        def control(dt: float) -> None:
            q = motion.advance(dt)
            e.data.ctrl[self.actuators] = q + self.lead * motion.velocity
            guard.late = guard.late + dt if (np.abs(e.data.qpos[self.planner.qadr] - q) > limits).any() else 0.0
            if guard.late > 0.15 and not guard.problem:
                guard.problem = "BLOCKED"
            elif e.data.ncon and not guard.problem and (hit := self.unexpected_contact(allowed)):
                guard.problem = hit
            if guard.problem:
                motion.hold = True
            if motion.resting and (guard.problem or guard.ending or not (motion.hold or motion.endless)):
                guard.done.set()

        with e.lock:
            e.controller = control
        e.wake()
        try:
            yield guard
        finally:
            with e.lock:
                e.controller = None
                e.data.ctrl[self.actuators] = e.data.qpos[self.planner.qadr] if motion.goal is None else motion.goal
        if guard.problem == "BLOCKED":
            raise TaskFailed("BLOCKED", "Something held the arm back. It stopped where it was.")
        if guard.problem:
            raise TaskFailed("COLLISION", f"The arm touched {guard.problem.replace('_', ' ')} and stopped.")

    def follow(self, run: Execution, path: Path, start: float, end: float) -> None:
        """Move along a path. Pausing and cancelling slow the arm to a controlled stop."""
        motion = Motion(path)
        with self.moving(motion, {self.holding} | {path.stage in ("Lowering", "Letting go") and self.target}) as guard:
            while not guard.done.wait(0.02):
                if self.fault == "disconnect":
                    raise ConnectionLost("The simulated controller stopped answering.")
                guard.ending = run.cancelled.is_set()
                if not guard.problem:
                    motion.hold = run.cancelled.is_set() or not run.running.is_set()
                run.progress(start + (end - start) * motion.fraction, path.stage if run.running.is_set() else "Paused")
        run.check()

    def follow_joints(self, run: Execution, linger: Json | None = None) -> Json:
        e, pl = self.e, self.planner
        patience = linger["value"] if linger else 3.0
        with e.lock:
            motion = Tracker(e.data.qpos[pl.qadr], pl.speeds)
        far = np.array([0.06 if self.joint_unit(j) == "m" else 0.4 for j in self.joints])
        heard, seen, width, squeezed = time.monotonic(), 0, None, math.inf
        refused: TaskFailed | None = None
        e.start_recording(run.task)
        try:
            with self.moving(motion, set(e.objects())) as guard:
                while not guard.done.wait(0.004):
                    if self.fault == "disconnect":
                        raise ConnectionLost("The simulated controller stopped answering.")
                    if float(e.data.time) > squeezed:
                        squeezed, self.holding = math.inf, self.grasped()
                    wanted = run.wanted()
                    if run.cancelled.is_set() or guard.problem or refused:
                        guard.ending = True
                    elif wanted is None:
                        guard.ending = time.monotonic() - heard > patience
                        run.progress(0.0, "Waiting for set-points")
                    elif run.updates != seen:
                        heard, seen = time.monotonic(), run.updates
                        target = np.array([wanted[j]["value"] for j in self.joints])
                        if (away := np.abs(target - motion.q) / far).max() > 1:
                            j = self.joints[int(away.argmax())]
                            refused = TaskFailed("STEP_TOO_LARGE", f"The set-point for {j} is too far from where the arm is. Follow it in small steps, or go there with arm.move_joints.")
                            continue
                        with e.lock:
                            qpos = e.data.qpos.copy()
                        with self.planning:
                            scene = Scene(qpos, self.held(qpos), touching=set(e.objects()), resting=True)
                            hit = pl.collision(scene, (motion.q + target) / 2) or pl.collision(scene, target)
                        if hit:
                            refused = TaskFailed("COLLISION", f"The arm stopped before a set-point where {describe(hit)}")
                            continue
                        motion.target = target
                        if self.gripper and "gripper" in wanted and wanted["gripper"]["value"] != width:
                            width = wanted["gripper"]["value"]
                            squeezed = float(e.data.time) + 0.4
                            if width > 2 * (OPEN - float(e.data.joint("finger_left").qpos[0])):
                                self.holding = None
                            with e.lock:
                                e.data.ctrl[self.grip] = OPEN - width / 2
                        run.progress(0.0, "Following")
            run.check()
            if refused:
                raise refused
            return {"updates": run.updates, "joints": self.read_state(["joints"])["channels"]["joints"]}
        finally:
            e.stop_recording()

    def grasped(self) -> str | None:
        """The object between the fingers, if they hold one."""
        finger, tool = float(self.e.data.joint("finger_left").qpos[0]), self.e.data.site("tcp").xpos
        near = [n for n in self.e.objects() if np.linalg.norm(self.e.pose(n)[0] - tool) < 0.03]
        return near[0] if near and finger < float(self.e.data.ctrl[self.grip]) - 0.002 else None

    def unexpected_contact(self, allowed: set[Any]) -> str:
        m, d = self.e.model, self.e.data
        for c in d.contact[:d.ncon]:
            a, b = int(m.geom_bodyid[c.geom1]), int(m.geom_bodyid[c.geom2])
            if (a in self.planner.robot) != (b in self.planner.robot) and c.dist < 0:
                other = self.planner.name(c.geom2 if a in self.planner.robot else c.geom1)
                if other not in allowed:
                    return other
        return ""

    def set_grip(self, run: Execution, target: float, seconds: float = 0.45) -> float:
        with self.e.lock:
            self.e.data.ctrl[self.grip] = target
        self.e.sleep(run, seconds)
        return float(self.e.data.joint("finger_left").qpos[0])

    target: str | None = None

    @capability("arm.pick_and_place", motion=True, exclusive=["motion"], pausable=True, one_of=[["object_id", "pick"], ["destination", "place"]], params={
        "object_id": {"type": "string", "help": "Name of the object"}, "pick": {**WORLD, "help": "Centre of the object, instead of its name"},
        "destination": {"type": "string", "help": "Name of a place"}, "place": {**WORLD, "help": "Where the centre of the object should end up, instead of a place"}},
        description="Pick up an object and put it somewhere else.")
    def pick_and_place(self, run: Execution, **args: Any) -> Json:
        paths, plan = self.planned(run)
        name = plan["object"]
        self.target = name
        e = self.e
        e.start_recording(run.task)
        total = sum(p.duration for p in paths)
        at = 0.0
        try:
            for path in paths:
                if path.stage == "Lifting":
                    squeezed = self.set_grip(run, 0.034)
                    if squeezed > OPEN - 0.5 * plan["width"]["value"] + 0.006:
                        raise TaskFailed("NOTHING_GRASPED", f"The fingers closed without finding {name.replace('_', ' ')}.")
                    self.holding = name
                elif path.stage == "Letting go":
                    self.set_grip(run, path.grip or 0.0, 0.25)
                    self.holding = None
                elif path.grip is not None:
                    with e.lock:
                        e.data.ctrl[self.grip] = path.grip
                self.follow(run, path, at / total, (at + path.duration) / total)
                at += path.duration
                if path.stage in ("Lifting", "Carrying") and self.dropped(name):
                    self.holding = None
                    raise TaskFailed("DROPPED", f"{name.replace('_', ' ').capitalize()} slipped out of the gripper.")
            final, _ = e.pose(name)
            error = float(np.linalg.norm(final - np.array(plan["target"]["value"])))
            result = {"object": name, "position": value(rounded(final), "m", "world"), "error": value(round(error, 5), "m"), "at": self.location_of(final)}
            if error > 0.012:
                raise TaskFailed("MISPLACED", f"{name.replace('_', ' ').capitalize()} ended up {error * 1000:.0f} mm from the target.", result)
            return result
        finally:
            self.target = None
            if self.holding and self.dropped(name):
                self.holding = None
            e.stop_recording()

    def dropped(self, name: str) -> bool:
        return float(np.linalg.norm(self.e.pose(name)[0] - self.e.data.site("tcp").xpos)) > 0.02

    def simple(self, run: Execution) -> Json:
        paths, _ = self.planned(run)
        self.e.start_recording(run.task)
        try:
            for i, path in enumerate(paths):
                self.follow(run, path, i / len(paths), (i + 1) / len(paths))
            self.e.sleep(run, 0.1)
        finally:
            self.e.stop_recording()
        return {"position": value(rounded(self.e.data.site("tcp").xpos), "m", "world")}

    @capability("arm.move_to", motion=True, exclusive=["motion"], pausable=True, params={"target": {**WORLD, "required": True}, "yaw": {"type": "number", "unit": "rad", "min": -3.15, "max": 3.15, "help": "Direction in which the fingers close"}},
                description="Move the tool to a position, pointing down.")
    def move_to(self, run: Execution, **args: Any) -> Json:
        return self.simple(run)

    @capability("arm.home", motion=True, exclusive=["motion"], pausable=True, description="Return to the rest position.")
    def go_home(self, run: Execution) -> Json:
        return self.simple(run)

    def move_joints(self, run: Execution, **args: Any) -> Json:
        return self.simple(run)

    def discover_capabilities(self) -> list[Json]:
        """Joint moves are described by each robot's own joints, with their limits and units."""
        params = {j: {"type": "number", "unit": self.joint_unit(j), "min": round(float(self.planner.low[i]), 4), "max": round(float(self.planner.high[i]), 4)} for i, j in enumerate(self.joints)}
        joints = {"name": "arm.move_joints", "description": "Move single joints. Joints that are left out stay where they are.", "physical_motion": True, "exclusive": ["motion"], "params": params, "one_of": [], "pausable": True}
        aims: Json = {j: {**spec, "required": True} for j, spec in params.items()}
        if self.gripper:
            aims["gripper"] = {"type": "number", "unit": "m", "min": 0, "max": 2 * OPEN, "help": "Distance between the fingers"}
        follow = {"name": "arm.follow_joints", "description": "Follow joint positions that the sender keeps updating, as a trajectory controller does. Stops when the updates stop, and before a collision.", "physical_motion": True, "exclusive": ["motion"],
                  "params": {"linger": {"type": "number", "unit": "s", "min": 0.5, "max": 60, "help": "How long to wait for more once the updates stop, 3 s unless given"}}, "one_of": [], "pausable": False, "steering": {"params": aims, "timeout_ms": 200}}
        rest = [c for c in super().discover_capabilities() if self.gripper or c["name"] not in ("arm.pick_and_place", "gripper.open", "gripper.close")]
        return sorted([*rest, joints, follow], key=lambda c: c["name"])

    def execute(self, run: Execution) -> Any:
        own: dict[str, Callable[..., Json]] = {"arm.move_joints": self.move_joints, "arm.follow_joints": self.follow_joints}
        return own[run.capability](run, **run.args) if run.capability in own else super().execute(run)

    @capability("gripper.open", motion=True, exclusive=["motion"], description="Open the gripper.")
    def open(self, run: Execution) -> Json:
        self.set_grip(run, 0.0)
        self.holding = None
        return {"gripper": value(round(2 * (OPEN - float(self.e.data.joint("finger_left").qpos[0])), 4), "m")}

    @capability("gripper.close", motion=True, exclusive=["motion"], description="Close the gripper on whatever is between its fingers.")
    def close(self, run: Execution) -> Json:
        reached = self.set_grip(run, 0.034)
        self.holding = self.grasped()
        return {"gripper": value(round(2 * (OPEN - reached), 4), "m"), "holding": self.holding}

    # --- The simulation itself ---

    @capability("sim.inject_fault", motion=False, params={"fault": {"type": "string", "required": True, "enum": ["none", "slippery", "jam", "camera", "disconnect"]}},
                description="Break something on purpose, to see how the system reacts.")
    def inject_fault(self, run: Execution, fault: str) -> Json:
        self.clear_fault()
        m = self.e.model
        with self.e.lock:
            if fault == "slippery":
                for g in (*(("pad_left", "pad_right") if self.gripper else ()), *self.e.objects()):
                    m.geom(g).friction[:] = (0.01, 0.0001, 0.0001)
            elif fault == "jam":  # the second joint loses its strength
                m.actuator_forcerange[self.actuators[1]] = (-0.5, 0.5)
                m.dof_damping[self.planner.vadr[1]] = 5000
        self.fault = None if fault == "none" else fault
        return {"injected": fault}
