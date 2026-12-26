"""A robot on two legs that walks, turns, crouches, looks around and waves.

It plans its footsteps, moves its weight so that it always stands on its feet (preview control of the
zero-moment point, Kajita et al. 2003), and catches itself with its ankles and with where it steps.
"""

from __future__ import annotations

import math

import mujoco
import numpy as np
from yantrastack.driver import Execution, Json, capability, value

from .legged import G, Gait, LeggedDriver, crouching, rotation, turned
from .warehouse import BLUE, DARK, GREY, LIGHT, ROBOT, RUBBER, SHOW, STATIONS, warehouse

HIP, THIGH, SHANK, ANKLE = 0.085, 0.31, 0.31, 0.065  # half the distance of the hips, lengths, height of the ankle over the floor, in metres
SOLE, TOE = (0.115, 0.055, 0.015), 0.025  # half the size of a foot, and how far its middle is in front of the ankle
UPRIGHT = 0.64  # height of the hips while walking
SPREAD, CLEAR = 0.10, 0.17  # half the distance of the feet, and the smallest distance of a step beside the other foot
SIDES = {"left": 1, "right": -1}
LEG = ("hip_yaw", "hip_roll", "hip_pitch", "knee", "ankle_pitch", "ankle_roll")
ARM = ("shoulder_pitch", "shoulder_roll", "elbow")
HEAD = ("head_yaw", "head_pitch")
MOTORS = {  # stiffness in N m/rad, damping, strongest torque in N m
    "hip_yaw": (600, 12, 90), "hip_roll": (1500, 30, 140), "hip_pitch": (1500, 30, 140), "knee": (1500, 30, 160), "ankle_pitch": (900, 16, 70), "ankle_roll": (700, 12, 60),
    "shoulder_pitch": (80, 4, 30), "shoulder_roll": (80, 4, 30), "elbow": (60, 3, 20), "head_yaw": (20, 1, 8), "head_pitch": (20, 1, 8)}
FRICTION = 0.3  # of a joint
RELAXED = (0.0, 0.10, -0.35)  # arms hanging down


def humanoid() -> str:
    x, y, heading, _ = STATIONS["dock"]

    def leg(side: str, s: int) -> str:
        touch = f'contype="{2 if s > 0 else 4}" conaffinity="{5 if s > 0 else 3}" group="2"'  # the legs can hit each other
        return f"""
      <body name="{side}_hip" pos="0 {s * HIP} 0"><joint name="{side}_hip_yaw" axis="0 0 1" range="-1 1"/><geom type="sphere" size="0.045" mass="0.6" rgba="{GREY}" {ROBOT}/>
       <body name="{side}_hip_fork"><joint name="{side}_hip_roll" axis="1 0 0" range="-0.7 0.7"/><geom type="sphere" size="0.04" mass="0.8" rgba="{GREY}" {ROBOT}/>
        <body name="{side}_thigh"><joint name="{side}_hip_pitch" axis="0 1 0" range="-2.2 1.0"/><geom type="capsule" fromto="0 0 -0.04 0 0 {-THIGH + 0.03}" size="0.05" mass="2.6" rgba="{LIGHT}" {ROBOT}/>
         <body name="{side}_shank" pos="0 0 {-THIGH}"><joint name="{side}_knee" axis="0 1 0" range="0 2.4"/><geom type="capsule" fromto="0 0 -0.01 0 0 {-SHANK + 0.03}" size="0.038" mass="1.6" rgba="{LIGHT}" {touch}/>
          <geom type="cylinder" size="0.043 0.045" euler="1.5708 0 0" mass="0" rgba="{DARK}" {SHOW}/><geom type="cylinder" size="0.018 0.047" euler="1.5708 0 0" mass="0" rgba="{BLUE}" {SHOW}/>
          <body name="{side}_ankle" pos="0 0 {-SHANK}"><joint name="{side}_ankle_pitch" axis="0 1 0" range="-1.2 0.9"/><geom type="sphere" size="0.028" mass="0.2" rgba="{GREY}" {ROBOT}/>
           <body name="{side}_foot"><joint name="{side}_ankle_roll" axis="1 0 0" range="-0.6 0.6"/>
            <geom type="box" size="{SOLE[0]} {SOLE[1]} {SOLE[2]}" pos="{TOE} 0 {SOLE[2] - ANKLE}" mass="0.6" rgba="{DARK}" friction="1 0.01 0.001" {touch}/>
            <geom type="box" size="0.05 0.04 0.016" pos="0.005 0 {2 * SOLE[2] - ANKLE + 0.014}" mass="0" rgba="{LIGHT}" {SHOW}/>
            <site name="{side}_foot" type="box" size="{SOLE[0] + 0.01} {SOLE[1] + 0.01} {SOLE[2]}" pos="{TOE} 0 {SOLE[2] - ANKLE - 0.005}" rgba="0 0 0 0"/></body></body></body></body></body></body>"""

    def arm(side: str, s: int) -> str:
        return f"""
      <body name="{side}_shoulder" pos="0 {s * 0.155} 0.38"><joint name="{side}_shoulder_pitch" axis="0 1 0" range="-3 1.2"/><geom type="sphere" size="0.047" mass="0.5" rgba="{GREY}" {ROBOT}/>
       <body name="{side}_upper_arm"><joint name="{side}_shoulder_roll" axis="1 0 0" range="-2.8 2.8"/><geom type="capsule" fromto="0 {s * 0.02} -0.03 0 {s * 0.03} -0.19" size="0.032" mass="1.0" rgba="{LIGHT}" {ROBOT}/>
        <body name="{side}_forearm" pos="0 {s * 0.03} -0.21"><joint name="{side}_elbow" axis="0 1 0" range="-2.4 0.05"/><geom type="sphere" size="0.034" mass="0.1" rgba="{GREY}" {ROBOT}/><geom type="capsule" fromto="0 0 -0.03 0 0 -0.16" size="0.027" mass="0.6" rgba="{LIGHT}" {ROBOT}/>
         <body name="{side}_hand" pos="0 0 -0.215"><geom type="ellipsoid" size="0.024 0.032 0.045" mass="0.25" rgba="{DARK}" {ROBOT}/></body></body></body></body>"""
    robot = f"""<body name="trunk" pos="{x} {y} 0.66" euler="0 0 {heading}"><freejoint name="robot"/><site name="imu" pos="0 0 0.05"/>
      <geom type="box" size="0.06 0.09 0.045" pos="0 0 0.03" mass="4.5" rgba="{GREY}" {ROBOT}/>
      <geom type="cylinder" size="0.055 0.03" pos="0 0 0.095" mass="0" rgba="{RUBBER}" {SHOW}/>
      <geom type="box" size="0.072 0.115 0.145" pos="0 0 0.265" mass="12" rgba="{LIGHT}" {ROBOT}/>
      <geom type="box" size="0.004 0.085 0.075" pos="0.073 0 0.30" mass="0" rgba="{DARK}" {SHOW}/>
      <geom type="box" size="0.002 0.045 0.004" pos="0.078 0 0.325" mass="0" rgba="{BLUE}" {SHOW}/>
      <body name="neck" pos="0 0 0.50"><joint name="head_yaw" axis="0 0 1" range="-1.4 1.4"/><geom type="cylinder" size="0.032 0.045" pos="0 0 -0.045" mass="0.3" rgba="{RUBBER}" {ROBOT}/>
        <body name="head"><joint name="head_pitch" axis="0 1 0" range="-0.6 0.8"/><geom type="ellipsoid" size="0.078 0.070 0.095" pos="0.005 0 0.07" mass="1.5" rgba="{LIGHT}" {ROBOT}/>
          <geom type="ellipsoid" size="0.055 0.058 0.042" pos="0.036 0 0.078" mass="0" rgba="{DARK}" {SHOW}/><geom type="cylinder" size="0.035 0.012" pos="-0.005 0 0.165" mass="0" rgba="{RUBBER}" {SHOW}/>
          <camera name="front" pos="0.095 0 0.078" xyaxes="0 -1 0 0 0 1" fovy="65"/></body></body>
      {"".join(leg(n, s) + arm(n, s) for n, s in SIDES.items())}</body>"""
    names = [f"{side}_{j}" for side in SIDES for j in (*LEG, *ARM)] + list(HEAD)
    motors = ""
    for n in names:
        p, v, f = MOTORS[n.removeprefix("left_").removeprefix("right_")]
        motors += f'<position name="{n}" joint="{n}" kp="{p}" kv="{v}" forcerange="-{f} {f}"/>'
    return warehouse("humanoid", robot, motors, "".join(f'<touch name="{s}_foot" site="{s}_foot"/>' for s in SIDES), 0.002, f'<default><joint damping="{FRICTION}" armature="0.02"/></default>')


def leg_angles(hip: np.ndarray, body: np.ndarray, ankle: np.ndarray, foot: np.ndarray) -> np.ndarray:
    """Six joint angles that put an ankle at a place, with the foot turned as wanted. Closed form, because the axes of the hip meet in one point."""
    r = foot.T @ (hip - ankle)
    far = float(np.linalg.norm(r))
    knee = math.acos(max(-1.0, min(0.9998, (far * far - THIGH**2 - SHANK**2) / (2 * THIGH * SHANK))))
    roll = math.atan2(r[1], r[2])
    pitch = -math.atan2(r[0], math.copysign(math.hypot(r[1], r[2]), r[2])) - math.asin(max(-1.0, min(1.0, THIGH / far * math.sin(math.pi - knee))))
    turn = body.T @ foot @ rotation("x", -roll) @ rotation("y", -pitch - knee)
    yaw = math.atan2(-turn[0, 1], turn[1, 1])
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([yaw, math.atan2(turn[2, 1], -turn[0, 1] * s + turn[1, 1] * c), math.atan2(-turn[2, 0], turn[2, 2]), knee, pitch, roll])


class Preview:
    """Moves the centre of mass so that the point on which the robot stands follows a plan.

    The robot is seen as a mass on a light leg. Because the plan is known in advance, the mass starts to
    move before the weight has to be on the other foot.
    """

    def __init__(self, height: float, dt: float = 0.01, horizon: float = 1.6, effort: float = 1e-6) -> None:
        self.dt, self.n = dt, round(horizon / dt)
        self.a, self.b = np.array([[1, dt, dt * dt / 2], [0, 1, dt], [0, 0, 1]]), np.array([dt**3 / 6, dt * dt / 2, dt])
        self.c = np.array([1, 0, -height / G])  # the point of support, from place and acceleration
        a = np.block([[np.ones((1, 1)), (self.c @ self.a)[None]], [np.zeros((3, 1)), self.a]])
        b = np.concatenate([[self.c @ self.b], self.b])
        cost = np.diag([1.0, 0, 0, 0])
        p = cost.copy()
        for _ in range(5000):  # Riccati equation
            k = (b @ p @ a) / (effort + b @ p @ b)
            better = a.T @ p @ a - np.outer(a.T @ p @ b, k) + cost
            done = np.abs(better - p).max() < 1e-9 * max(1.0, np.abs(p).max())
            p = better
            if done:
                break
        scale = 1 / (effort + b @ p @ b)
        gain = scale * b @ p @ a
        self.sum_gain, self.gain = float(gain[0]), gain[1:]
        closed, x = a - np.outer(b, gain), np.zeros(4)
        x = -closed.T @ p @ np.array([1.0, 0, 0, 0])
        self.future = np.zeros(self.n)
        self.future[0] = -self.sum_gain
        for i in range(1, self.n):
            self.future[i] = scale * b @ x
            x = closed.T @ x

    def step(self, mass: np.ndarray, total: np.ndarray, plan: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """``mass`` holds place, speed and acceleration of the centre of mass, one column for each direction."""
        support = self.c @ mass
        total = total + support - plan[0]
        jerk = -self.sum_gain * total - self.gain @ mass - self.future @ plan
        return self.a @ mass + np.outer(self.b, jerk), total, support


class Walk(Gait):
    """Phases: stand, shift (the weight to one foot), then single and double support in turn."""

    STEP, DOUBLE, LIFT = 0.70, 0.18, 0.05  # seconds, and the height of a step in metres
    LEAN, FIRST, LAST = 0.40, 0.50, 0.35  # before the first step it leans, then puts its weight on one foot; after the last one it stands on both
    SINGLE = STEP - DOUBLE
    tall, low = UPRIGHT, 0.42
    keep = ("speed", "phase", "t", "clock", "support", "closing", "feet", "lifted", "planned", "goal", "moved_from", "mass", "before", "total", "point", "offset", "error", "targets", "shares", "arms", "head", "arm_goal", "head_goal")

    def begin(self) -> None:
        m, d = self.m, self.d
        self.legs = {s: [int(m.actuator(f"{s}_{j}").id) for j in LEG] for s in SIDES}
        self.arm_motors = {s: [int(m.actuator(f"{s}_{j}").id) for j in ARM] for s in SIDES}
        self.head_motors = [int(m.actuator(j).id) for j in HEAD]
        self.foot_bodies = {s: int(m.body(f"{s}_foot").id) for s in SIDES}
        self.stiffness = np.array([MOTORS[j][0] for j in LEG], dtype=float)
        self.lead = np.array([(MOTORS[j][1] + FRICTION) / MOTORS[j][0] for j in LEG])
        self.weight = float(m.body_subtreemass[self.trunk]) * G
        self.leg_joints = {s: [int(m.joint(f"{s}_{j}").id) for j in LEG] for s in SIDES}
        self.carried = {s: np.array([self.weight - G * float(m.body_subtreemass[m.jnt_bodyid[j]]) for j in self.leg_joints[s]]) for s in SIDES}  # what each joint holds up when the robot stands on this leg
        centre = d.subtree_com[self.trunk]
        self.preview = Preview(float(centre[2]))
        self.rhythm = math.sqrt(G / float(centre[2]))  # how fast it would fall
        self.speed = [0.0, 0.0]
        self.phase, self.support, self.closing = "stand", "left", False
        self.t = self.clock = 0.0
        self.feet = {s: self.measure(s) for s in SIDES}
        self.lifted = self.planned = self.goal = self.feet["right"].copy()
        self.mass = np.zeros((3, 2))
        self.mass[0] = centre[:2]
        self.before = self.mass.copy()
        self.total, self.error = np.zeros(2), np.zeros(2)
        self.point = self.moved_from = centre[:2].copy()  # where the weight is on the floor
        self.offset = turned((centre - d.xpos[self.trunk])[:2], -self.feet["left"][2])  # of the centre of mass from the hips
        self.targets: dict[str, np.ndarray] = {}
        self.shares = dict.fromkeys(SIDES, 0.5)
        self.arms = {s: np.array([RELAXED[0], k * RELAXED[1], RELAXED[2]]) for s, k in SIDES.items()}
        self.arm_goal = {s: a.copy() for s, a in self.arms.items()}
        self.head, self.head_goal = np.zeros(2), np.zeros(2)

    def measure(self, side: str) -> np.ndarray:
        """Where a foot is on the floor: x, y and heading."""
        turn = self.d.xmat[self.foot_bodies[side]]
        return np.array([*self.d.xpos[self.foot_bodies[side]][:2], math.atan2(turn[3], turn[0])])

    def still(self) -> bool:
        return self.phase == "stand" and not any(self.command)

    def resting(self) -> np.ndarray:
        if self.phase == "stand":
            return self.middle(self.feet["left"], self.feet["right"])
        return self.centre(self.goal, self.other()) if self.phase == "single" else self.centre(self.feet[self.support], self.support)

    @staticmethod
    def middle(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return np.array([*(a[:2] + b[:2]) / 2, a[2] + math.remainder(b[2] - a[2], 2 * math.pi) / 2])

    @staticmethod
    def centre(foot: np.ndarray, side: str) -> np.ndarray:
        """Where the robot stands if this foot stays and the other one is put next to it."""
        return np.array([*(foot[:2] - turned((0, SIDES[side] * SPREAD), foot[2])), foot[2]])

    def other(self) -> str:
        return "right" if self.support == "left" else "left"

    # --- Planning ---

    def next_foot(self, standing: np.ndarray, side: str) -> np.ndarray:
        """Where the other foot goes, from the one that stands."""
        x, y, yaw = self.centre(standing, side)
        v, w = self.speed
        go = turned((v * self.STEP, 0), yaw + w * self.STEP / 2)
        yaw += w * self.STEP
        beside = turned((0, -SIDES[side] * SPREAD), yaw)
        return np.array([x + go[0] + beside[0], y + go[1] + beside[1], yaw])

    @staticmethod
    def on(foot: np.ndarray) -> np.ndarray:
        """The best place for the weight on a foot."""
        return foot[:2] + turned((TOE * 0.8, 0), foot[2])

    def between(self) -> np.ndarray:
        """The best place for the weight when standing on both feet."""
        return (self.on(self.feet["left"]) + self.on(self.feet["right"])) / 2

    def outlook(self) -> np.ndarray:
        """Where the weight should be during the next moments, one row for each step of the preview."""
        n, dt = self.preview.n, self.preview.dt
        out, i = np.empty((n, 2)), 0

        def hold(point: np.ndarray, seconds: float) -> None:
            nonlocal i
            k = min(n - i, max(0, round(seconds / dt)))
            out[i:i + k] = point
            i += k

        def move(a: np.ndarray, b: np.ndarray, seconds: float, done: float = 0.0) -> None:
            nonlocal i
            steps, first = max(1, round(seconds / dt)), round(done / dt)
            k = min(n - i, max(0, steps - first))
            out[i:i + k] = a + (b - a) * (np.arange(first + 1, first + 1 + k) / steps)[:, None]
            i += k
        both = self.between()
        if self.phase == "stand":
            hold(both, 9)
            return out
        standing, side, left, landing = self.feet[self.support], self.support, self.SINGLE, None
        if self.phase == "shift":
            hold(self.moved_from, self.LEAN - self.t)
            move(self.moved_from, self.on(standing), self.FIRST, max(0.0, self.t - self.LEAN))
        elif self.phase == "double" and self.closing:
            move(self.moved_from, both, self.LAST, self.t)
            hold(both, 9)
            return out
        elif self.phase == "double":
            move(self.moved_from, self.on(standing), self.DOUBLE, self.t)
        else:
            left, landing = self.SINGLE - self.t, self.goal
        while i < n:
            hold(self.on(standing), left)
            following = self.next_foot(standing, side) if landing is None else landing
            move(self.on(standing), self.on(following), self.DOUBLE)
            standing, side, left, landing = following, "right" if side == "left" else "left", self.SINGLE, None
        return out

    # --- Control ---

    def anchor(self) -> None:
        """The foot that stands may have slipped. Move the whole plan to where it really is."""
        old, new = self.feet[self.support].copy(), self.measure(self.support)
        turn = math.remainder(new[2] - old[2], 2 * math.pi)

        def moved(p: np.ndarray) -> np.ndarray:
            return new[:2] + turned(p - old[:2], turn)
        for foot in self.feet.values():
            foot[:2], foot[2] = moved(foot[:2]), foot[2] + turn
        for mass in (self.mass, self.before):
            mass[0], mass[1], mass[2] = moved(mass[0]), turned(mass[1], turn), turned(mass[2], turn)
        self.point, self.total = moved(self.point), turned(self.total, turn)

    def advance(self) -> None:
        """Go on to the next phase when it is time. Called once for each step of the preview."""
        for i, limit in ((0, 0.25), (1, 0.6)):
            self.speed[i] += max(-limit * self.preview.dt, min(limit * self.preview.dt, self.command[i] - self.speed[i]))
        self.t += self.preview.dt
        late = self.t + 1e-9
        if self.phase == "stand":
            if any(self.command):
                self.speed = [max(-0.12, min(0.12, self.command[0])), max(-0.25, min(0.25, self.command[1]))]
                self.support = "left" if self.command[1] < 0 else "right"
                self.phase, self.t, self.moved_from, self.closing = "shift", 0.0, self.between(), False
        elif (self.phase == "shift" and late >= self.LEAN + self.FIRST) or (self.phase == "double" and not self.closing and late >= self.DOUBLE):
            self.phase, self.t = "single", 0.0
            self.anchor()
            if not any(self.command):
                self.speed = [0.0, 0.0]
            self.lifted = self.feet[self.other()].copy()
            self.planned = self.next_foot(self.feet[self.support], self.support)
            self.goal = self.planned.copy()
        elif self.phase == "double" and late >= self.LAST:
            self.phase, self.t = "stand", 0.0
        elif self.phase == "single" and late >= self.SINGLE:
            landed = self.other()
            self.feet[landed] = self.goal.copy()
            a, b = self.feet["left"], self.feet["right"]
            apart = turned(a[:2] - b[:2], -(a[2] + b[2]) / 2)
            self.closing = not any(self.command) and abs(apart[0]) < 0.015 and abs(a[2] - b[2]) < 0.03
            self.moved_from = self.on(self.feet[self.support])
            self.phase, self.t, self.support = "double", 0.0, landed
        self.before = self.mass
        self.mass, self.total, self.point = self.preview.step(self.mass, self.total, self.outlook())

    def correct(self) -> None:
        """Step to where the robot would fall, but never on the other foot."""
        stand = self.feet[self.support]
        out = SIDES[self.other()]
        place = turned(self.planned[:2] + np.clip(self.error, -0.12, 0.12) - stand[:2], -stand[2])
        place[1] = out * max(CLEAR, out * place[1])
        self.goal[:2] = stand[:2] + turned(place, stand[2])

    def share(self) -> dict[str, float]:
        """How much of the weight each foot is meant to carry."""
        if self.phase == "single":
            return {self.support: 1.0, self.other(): 0.0}
        left, right = self.on(self.feet["left"]), self.on(self.feet["right"])
        across = left - right
        k = max(0.0, min(1.0, float((self.point - right) @ across) / max(float(across @ across), 1e-6)))
        return {"left": k, "right": 1 - k}

    def holding(self, side: str, share: float) -> np.ndarray:
        """Torques with which a leg carries its share."""
        d, joints = self.d, self.leg_joints[side]
        arm = np.array([*self.on(self.measure(side)), 0.0]) - d.xanchor[joints]
        axis = d.xaxis[joints]
        return (arm[:, 0] * axis[:, 1] - arm[:, 1] * axis[:, 0]) * self.carried[side] * share

    def control(self, dt: float) -> None:
        d = self.d
        body = d.xmat[self.trunk].reshape(3, 3)
        roll, pitch = math.atan2(body[2, 1], body[2, 2]), -math.asin(max(-1.0, min(1.0, float(body[2, 0]))))
        spin = body.T @ d.cvel[self.trunk][:3]
        self.lower(dt)
        self.clock += dt
        every = self.preview.dt
        if self.clock >= every - 1e-9:
            self.clock -= every
            self.advance()
        mass = self.before + (self.mass - self.before) * (self.clock / every)
        mujoco.mj_subtreeVel(self.m, d)
        centre, moving = d.subtree_com[self.trunk][:2], d.subtree_linvel[self.trunk][:2]
        off = (centre + moving / self.rhythm) - (mass[0] + mass[1] / self.rhythm)  # where it falls, compared with the plan
        self.error += (off - self.error) * min(1.0, dt / 0.02)
        feet = {}
        for side in SIDES:
            place, up = self.feet[side], 0.0
            if self.phase == "single" and side != self.support:
                k = min(1.0, max(0.0, (self.t + self.clock) / self.SINGLE))
                if k < 0.85:
                    self.correct()
                share = k - math.sin(2 * math.pi * k) / (2 * math.pi)
                place = np.array([*(self.lifted[:2] + (self.goal[:2] - self.lifted[:2]) * share), self.lifted[2] + math.remainder(self.goal[2] - self.lifted[2], 2 * math.pi) * share])
                up = self.LIFT * math.sin(math.pi * k) ** 2
            feet[side] = (place, up)
        yaw = self.middle(feet["left"][0], feet["right"][0])[2]
        if self.phase == "stand":  # crouching and waving move the centre of mass
            self.offset += (turned(centre - d.xpos[self.trunk][:2], -yaw) - self.offset) * min(1.0, dt / 0.3)
        upright = rotation("z", yaw)
        hips = np.array([*(mass[0] - turned(self.offset, yaw)), self.height])
        shares = self.share()
        for side in SIDES:
            self.shares[side] += (shares[side] - self.shares[side]) * min(1.0, dt / 0.015)
        for side, s in SIDES.items():
            (x, y, heading), up = feet[side]
            angles = leg_angles(hips + upright @ np.array([0, s * HIP, 0]), upright, np.array([x, y, up + ANKLE]), rotation("z", heading))
            target = angles + (angles - self.targets.get(side, angles)) / dt * self.lead
            self.targets[side] = angles
            target += self.holding(side, self.shares[side]) / self.stiffness
            if self.phase != "single" or side == self.support:  # push the weight back with the ankles
                push = turned(self.error, -heading) * 1.5 * self.weight * (1.0 if self.phase == "single" else 0.5)
                target[4] += 0.3 * pitch + 0.03 * spin[1] + max(-0.05, min(0.05, push[0] / self.stiffness[4]))
                target[5] += 0.3 * roll + 0.03 * spin[0] - max(-0.04, min(0.04, push[1] / self.stiffness[5]))
            d.ctrl[self.legs[side]] = target
        self.gesture(dt, {s: float(turned(f[0][:2] - hips[:2], -yaw)[0]) for s, f in feet.items()})

    def gesture(self, dt: float, ahead: dict[str, float]) -> None:
        """Arms and head. While walking, each arm swings with the leg on the other side."""
        for side in SIDES:
            goal = self.arm_goal[side].copy()
            if self.phase != "stand":
                goal[0] -= 0.9 * ahead["right" if side == "left" else "left"]
            self.arms[side] += np.clip(goal - self.arms[side], -3.0 * dt, 3.0 * dt)
            self.d.ctrl[self.arm_motors[side]] = self.arms[side]
        self.head += np.clip(self.head_goal - self.head, -1.5 * dt, 1.5 * dt)
        self.d.ctrl[self.head_motors] = self.head


class HumanoidDriver(LeggedDriver):
    title = "Humanoid, 1.3 m, 36 kg"
    note = "Rigid-body physics with twenty motors. The balance controller stands in for that of a manufacturer. The battery is a simple energy model."
    lidar_at = (0.0, 1.30)
    layers = tuple(1.24 / (0.45 * 1.22**i) for i in range(15))  # the scanner sits on the head and looks down to the floor all around
    reach = (0.16, 0.14, 0.27)
    radius = 0.32
    max_speed, max_turn = 0.3, 0.35
    steer = settle = 1 / Walk.STEP
    arrival, facing = 0.03, 0.04
    capacity, standby = 420.0, 90.0
    feet = ("left_foot", "right_foot")
    gait: Walk

    def build(self) -> mujoco.MjModel:
        return mujoco.MjModel.from_xml_string(humanoid())

    def make_gait(self) -> Gait:
        return Walk(self.e.model, self.e.data, self.trunk_id)

    def stance(self) -> dict[str, float]:
        out = {"height": UPRIGHT}
        for side, s in SIDES.items():
            angles = leg_angles(np.array([0, s * HIP, UPRIGHT]), np.eye(3), np.array([0, s * SPREAD, ANKLE]), np.eye(3))
            out |= {f"{side}_{j}": float(a) for j, a in zip(LEG, angles, strict=True)}
            out |= {f"{side}_{j}": a for j, a in zip(ARM, (RELAXED[0], s * RELAXED[1], RELAXED[2]), strict=True)}
        return out

    def pose(self) -> tuple[float, float, float]:
        """The middle between the feet, which does not sway like the body does."""
        x, y, yaw = Walk.middle(self.gait.measure("left"), self.gait.measure("right"))
        return float(x), float(y), float(yaw)

    def resting(self) -> tuple[float, float, float]:
        x, y, yaw = self.gait.resting()
        return float(x), float(y), float(yaw)

    def approach(self, rest: float) -> float:
        return rest / Walk.STEP  # the next step ends at the target

    def frames(self) -> dict[str, str]:
        return super().frames() | {n: n for n in ("head", "left_hand", "right_hand", "left_foot", "right_foot")}

    # --- Posture and gestures ---

    @capability("body.crouch", motion=True, exclusive=["motion"], params=crouching(Walk.low, Walk.tall), description="Bend the knees until the hips are at a height.")
    def crouch(self, run: Execution, height: Json) -> Json:
        return self.settle_at(run, height["value"])

    @capability("body.wave", motion=True, exclusive=["motion"], params={"hand": {"type": "string", "enum": ["left", "right"], "help": "right if you do not say"}, "times": {"type": "number", "unit": "1", "min": 1, "max": 10, "help": "3 if you do not say"}}, description="Raise a hand and wave.")
    def wave(self, run: Execution, hand: str = "right", times: float = 3) -> Json:
        gait, s = self.gait, SIDES[hand]
        self.reach_height(run, gait.tall)
        try:
            gait.arm_goal[hand] = np.array([0.0, s * 2.3, -0.5])
            for _ in range(20):
                self.pace(run)
            for i in range(int(times)):
                for swing in (0.35, -0.35):
                    gait.arm_goal[hand] = np.array([0.0, s * (2.3 + swing), -0.5])
                    for _ in range(8):
                        self.pace(run)
                run.progress((i + 1) / int(times), "Waving")
        finally:
            gait.arm_goal[hand] = np.array([RELAXED[0], s * RELAXED[1], RELAXED[2]])
        for _ in range(25):
            self.pace(run)
        return {"hand": hand, "times": int(times)}

    @capability("body.look", motion=True, exclusive=["motion"], params={
        "yaw": {"type": "number", "unit": "rad", "min": -1.3, "max": 1.3, "required": True, "help": "Positive looks to the left"},
        "pitch": {"type": "number", "unit": "rad", "min": -0.5, "max": 0.7, "help": "Positive looks down"}}, description="Turn the head, and with it the camera.")
    def look(self, run: Execution, yaw: Json, pitch: Json | None = None) -> Json:
        goal = np.array([yaw["value"], (pitch or {"value": 0.0})["value"]])
        self.gait.head_goal = goal
        while np.abs(self.gait.head - goal).max() > 1e-3:
            self.pace(run)
        self.e.sleep(run, 0.2)
        d = self.e.data
        at = {j: float(d.joint(f"head_{j}").qpos[0]) for j in ("yaw", "pitch")}
        return {j: value(round(a, 4), "rad") for j, a in at.items()}
