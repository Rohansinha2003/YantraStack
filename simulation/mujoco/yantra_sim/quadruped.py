"""A four-legged robot that trots. Twelve motors, about the size of a large dog."""

from __future__ import annotations

import math
from typing import ClassVar

import mujoco
import numpy as np
from yantrastack.driver import Execution, Json, capability

from .base import yaw_of
from .legged import G, Gait, LeggedDriver, crouching, turned
from .warehouse import BLUE, DARK, GREY, LIGHT, ROBOT, RUBBER, SHOW, STATIONS, warehouse

HIP_X, HIP_Y, OUT, THIGH, SHANK = 0.20, 0.06, 0.08, 0.21, 0.21  # places of the hips, then lengths, in metres
FOOT = 0.022
LEGS = {"front_left": (1, 1), "front_right": (1, -1), "rear_left": (-1, 1), "rear_right": (-1, -1)}
MOTORS = {"hip": (120, 3, 30), "thigh": (120, 3, 30), "knee": (140, 3, 45)}  # stiffness, damping, strongest torque in N m
FRICTION = 0.5  # of a joint
CATCH = (0.12, 0.06)  # seconds; how far ahead of its fall a foot lands, for small and for large shoves


def quadruped() -> str:
    x, y, heading, _ = STATIONS["dock"]
    legs = "".join(f"""
      <body name="{n}_hip" pos="{sx * HIP_X} {sy * HIP_Y} 0"><joint name="{n}_hip" axis="1 0 0" range="-0.8 0.8"/>
        <geom type="cylinder" size="0.042 0.034" euler="0 1.5708 0" mass="0.6" rgba="{GREY}" {ROBOT}/>
        <body name="{n}_thigh" pos="0 {sy * OUT} 0"><joint name="{n}_thigh" axis="0 1 0" range="-1.6 2.9"/>
          <geom type="cylinder" size="0.044 0.022" euler="1.5708 0 0" mass="0.2" rgba="{DARK}" {ROBOT}/>
          <geom type="cylinder" size="0.020 0.025" euler="1.5708 0 0" mass="0" rgba="{BLUE}" {SHOW}/>
          <geom type="capsule" fromto="0 0 -0.02 0 0 {-THIGH}" size="0.026" mass="0.7" rgba="{LIGHT}" {ROBOT}/>
          <body name="{n}_shank" pos="0 0 {-THIGH}"><joint name="{n}_knee" axis="0 1 0" range="-2.7 -0.4"/>
            <geom type="capsule" fromto="0 0 0 0 0 {-SHANK}" size="0.014" mass="0.2" rgba="{RUBBER}" {ROBOT}/>
            <body name="{n}_foot" pos="0 0 {-SHANK}"><geom type="sphere" size="{FOOT}" mass="0.06" rgba="{DARK}" friction="0.9 0.01 0.0001" condim="4" {ROBOT}/>
              <site name="{n}_foot" type="sphere" size="{FOOT + 0.004}" rgba="0 0 0 0"/></body></body></body></body>""" for n, (sx, sy) in LEGS.items())
    robot = f"""<body name="trunk" pos="{x} {y} 0.35" euler="0 0 {heading}"><freejoint name="robot"/>
      <geom type="box" size="0.225 0.075 0.045" mass="6" rgba="{LIGHT}" {ROBOT}/>
      <geom type="box" size="0.17 0.055 0.006" pos="-0.02 0 0.05" mass="0" rgba="{DARK}" {SHOW}/>
      <geom type="box" size="0.045 0.055 0.04" pos="0.265 0 0.012" mass="0.5" rgba="{DARK}" {ROBOT}/>
      <geom type="box" size="0.002 0.035 0.005" pos="0.311 0 0.03" mass="0" rgba="{BLUE}" {SHOW}/>
      <geom type="cylinder" size="0.034 0.016" pos="0.20 0 -0.055" mass="0" rgba="{RUBBER}" {SHOW}/>
      <site name="imu"/><camera name="front" pos="0.312 0 0.01" xyaxes="0 -1 0 0 0 1" fovy="65"/>{legs}</body>"""
    motors = "".join(f'<position name="{n}_{j}" joint="{n}_{j}" kp="{p}" kv="{v}" forcerange="-{f} {f}"/>' for n in LEGS for j, (p, v, f) in MOTORS.items())
    return warehouse("quadruped", robot, motors, "".join(f'<touch name="{n}_foot" site="{n}_foot"/>' for n in LEGS), 0.002, f'<default><joint damping="{FRICTION}" armature="0.012"/></default>')


def leg_angles(x: float, y: float, z: float, side: int) -> tuple[float, float, float]:
    """Hip, thigh and knee for a foot at a place seen from the hip. ``side`` is 1 on the left."""
    rest = math.sqrt(max(y * y + z * z - OUT * OUT, 1e-9))  # from the thigh joint to the foot, seen from the front
    hip = math.atan2(y, -z) - math.atan2(side * OUT, rest)
    r = min(math.hypot(x, rest), THIGH + SHANK - 1e-4)
    knee = -math.acos(max(-1.0, min(1.0, (r * r - THIGH**2 - SHANK**2) / (2 * THIGH * SHANK))))
    return hip, math.atan2(-x, rest) - math.atan2(SHANK * math.sin(knee), THIGH + SHANK * math.cos(knee)), knee


def leg_load(angles: np.ndarray, foot: np.ndarray, force: float) -> np.ndarray:
    """Torques with which a leg holds ``force`` newtons. ``foot`` is its place seen from the hip."""
    knee = -THIGH * math.sin(angles[1])  # how far the knee is in front of the hip
    return np.array([-foot[1] * force, foot[0] * force, (foot[0] - knee) * force])


class Trot(Gait):
    """Diagonal legs step together. Where a foot lands depends on the speed that is wanted and on the speed that is measured, which is what keeps the robot upright."""

    PERIOD, DUTY, LIFT = 0.44, 0.58, 0.07  # seconds for one cycle, share of it on the floor, height of a step
    BEAT: ClassVar = {"front_left": 0.0, "rear_right": 0.0, "front_right": 0.5, "rear_left": 0.5}
    tall, low = 0.30, 0.12
    keep = ("speed", "cycle", "steps_left", "patience", "holding", "spot", "feet", "lifted", "swinging", "drift", "extra", "targets", "rates", "loads")

    def begin(self) -> None:
        self.speed = np.zeros(3)  # ahead, sideways, turning
        self.cycle = self.steps_left = self.patience = 0.0
        self.holding, self.spot = True, self.here()  # without a command it stays on its spot
        self.feet = {n: np.array([sx * HIP_X, sy * (HIP_Y + OUT), -self.height]) for n, (sx, sy) in LEGS.items()}
        self.lifted = {n: f.copy() for n, f in self.feet.items()}
        self.swinging = dict.fromkeys(LEGS, False)
        self.drift = np.zeros(2)  # measured speed, smoothed
        self.extra = np.zeros(2)  # speed to add so that the measured speed is the wanted one
        self.targets: dict[str, np.ndarray] = {}
        self.rates = {n: np.zeros(3) for n in LEGS}
        self.motors = {n: [int(self.m.actuator(f"{n}_{j}").id) for j in MOTORS] for n in LEGS}
        self.stiffness = np.array([p for p, _, _ in MOTORS.values()], dtype=float)
        self.lead = np.array([(v + FRICTION) / p for p, v, _ in MOTORS.values()])  # a motor lags behind a moving target by this many seconds
        self.weight = float(self.m.body_subtreemass[self.trunk]) * G
        self.loads = {n: 0.25 for n in LEGS}  # share of the weight that each leg is expected to carry

    def still(self) -> bool:
        return self.steps_left <= 0

    def here(self) -> np.ndarray:
        return np.array([*self.d.xpos[self.trunk][:2], yaw_of(self.d.xquat[self.trunk])])

    def resting(self) -> np.ndarray:
        """Where it will stand if it is told to stop now."""
        x, y, yaw = self.here()
        far = turned(self.drift * np.abs(self.drift) / 2.4 + self.drift * 0.05, yaw)
        return np.array([x + far[0], y + far[1], yaw + self.speed[2] * 0.10])

    def wish(self, dt: float, shaken: bool) -> tuple[float, float, float]:
        """The speeds to walk with: those of the command, or whatever brings it back to its spot."""
        if any(self.command):
            self.holding, self.patience = False, 3.0
            return self.command[0], 0.0, self.command[1]
        if shaken and self.still():  # somebody pushed it: it catches itself and stays there
            self.holding, self.patience = False, 3.0
        if not self.holding:
            self.holding, self.spot = True, self.resting()
        x, y, yaw = self.here()
        ahead, aside = turned((self.spot[0] - x, self.spot[1] - y), -yaw)
        turn = math.remainder(self.spot[2] - yaw, 2 * math.pi)
        if self.patience <= 0 or (self.still() and not shaken) or (math.hypot(ahead, aside) < 0.02 and abs(turn) < 0.03):
            return 0.0, 0.0, 0.0
        self.patience -= dt
        return max(-0.2, min(0.2, 3 * ahead)), max(-0.15, min(0.15, 3 * aside)), max(-0.5, min(0.5, 2 * turn))

    def control(self, dt: float) -> None:
        d = self.d
        body = d.xmat[self.trunk].reshape(3, 3)
        yaw = math.atan2(body[1, 0], body[0, 0])
        self.drift += (turned(d.qvel[:2], -yaw) - self.drift) * min(1.0, dt / 0.04)
        shaken = body[2, 2] < 0.985 or math.hypot(*(self.drift - self.speed[:2])) > 0.3
        for i, (wish, limit) in enumerate(zip(self.wish(dt, shaken), (1.2, 1.2, 4.0), strict=True)):
            self.speed[i] += max(-limit * dt, min(limit * dt, wish - self.speed[i]))
        ahead, aside, w = (float(v) for v in self.speed)
        if abs(ahead) + abs(aside) + abs(w) > 1e-3 or shaken:
            self.steps_left = 2 * self.PERIOD  # afterwards it puts its feet back under the hips
        self.steps_left = max(0.0, self.steps_left - dt)
        walking = self.steps_left > 0
        if walking:
            self.cycle += dt / self.PERIOD
            if not shaken:
                self.extra = np.clip(self.extra + 0.8 * (self.speed[:2] - self.drift) * dt, -0.15, 0.15)
        self.lower(dt)
        swing_time = self.PERIOD * (1 - self.DUTY)
        ahead, aside = ahead + float(self.extra[0]), aside + float(self.extra[1])
        down = [n for n in LEGS if not (walking and (self.cycle + self.BEAT[n]) % 1.0 >= self.DUTY)]
        off_course = self.drift - self.speed[:2]
        catch = off_course * (CATCH[0] + CATCH[1] * min(1.0, math.hypot(*off_course) / 0.6))  # step to where it would fall
        for n, (sx, sy) in LEGS.items():
            beat = (self.cycle + self.BEAT[n]) % 1.0
            home = np.array([sx * HIP_X, sy * (HIP_Y + OUT)])
            foot = self.feet[n]
            if walking and beat >= self.DUTY:
                if not self.swinging[n]:
                    self.swinging[n], self.lifted[n] = True, foot.copy()
                u = (beat - self.DUTY) / (1 - self.DUTY)
                floor = np.array([ahead - w * home[1], aside + w * home[0]])  # how the robot moves over the floor at this leg
                land = home + floor * self.PERIOD * self.DUTY / 2 + catch
                k = u - math.sin(2 * math.pi * u) / (2 * math.pi)
                off, on = self.lifted[n][:2] - floor * u * swing_time, land + floor * (1 - u) * swing_time  # both places move with the floor
                foot[:2] = off + (on - off) * k
                foot[2] = -self.height + self.LIFT * math.sin(math.pi * u) ** 2
            else:
                self.swinging[n] = False
                if walking:
                    foot[:2] -= np.array([ahead - w * foot[1], aside + w * foot[0]]) * dt
                foot[2] = -self.height
            seen = foot - np.array([sx * HIP_X, sy * HIP_Y, 0])
            target = np.array(leg_angles(seen[0], seen[1], seen[2], sy))
            self.loads[n] += ((1 / len(down) if n in down else 0.0) - self.loads[n]) * min(1.0, dt / 0.015)
            self.rates[n] += ((target - self.targets.get(n, target)) / dt - self.rates[n]) * 0.5
            self.targets[n] = target
            d.ctrl[self.motors[n]] = target + self.rates[n] * self.lead + leg_load(target, seen, self.loads[n] * self.weight) / self.stiffness


class QuadrupedDriver(LeggedDriver):
    title = "Four-legged robot, 0.7 m/s"
    note = "Rigid-body physics with twelve motors. The gait stands in for the controller of a manufacturer. The battery is a simple energy model."
    lidar_at = (0.20, 0.27)
    reach = (0.33, 0.30, 0.25)
    radius = 0.38
    max_speed, max_turn = 0.7, 1.2
    steer, settle = 2.5, 2.0
    arrival, facing = 0.04, 0.04
    capacity, standby = 240.0, 35.0
    settling = 5.0
    feet = tuple(f"{n}_foot" for n in LEGS)

    def descriptor(self) -> Json:
        return super().descriptor() | {"interfaces": ["SimulatedDevice", "Device", "MobileBase", "LiDAR", "IMU", "Battery", "Camera", "Sensor"]}

    def build(self) -> mujoco.MjModel:
        return mujoco.MjModel.from_xml_string(quadruped())

    def make_gait(self) -> Gait:
        return Trot(self.e.model, self.e.data, self.trunk_id)

    def stance(self) -> dict[str, float]:
        return {"height": Trot.tall + FOOT, **{f"{n}_{j}": a for n, (_, side) in LEGS.items() for j, a in zip(MOTORS, leg_angles(0, side * OUT, -Trot.tall, side), strict=True)}}

    def resting(self) -> tuple[float, float, float]:
        x, y, yaw = self.gait.resting()
        return float(x), float(y), float(yaw)

    @capability("body.crouch", motion=True, exclusive=["motion"], params=crouching(Trot.low, Trot.tall), description="Bend the knees until the hips are at a height.")
    def crouch(self, run: Execution, height: Json) -> Json:
        return self.settle_at(run, height["value"])
