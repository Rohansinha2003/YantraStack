"""Finds joint positions and collision-free paths, and turns paths into smooth motion."""

from __future__ import annotations

import copy
import itertools
import time
from dataclasses import dataclass, field

import mujoco
import numpy as np

Array = np.ndarray
MARGIN = 0.003  # metres kept between the robot and everything else


class Unreachable(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def tool_rotation(yaw: float) -> Array:
    """The tool pointing straight down, closing its fingers along ``yaw``."""
    c, s = np.cos(yaw), np.sin(yaw)
    return np.array([[c, s, 0], [s, -c, 0], [0, 0, -1.0]])


@dataclass
class Held:
    """An object carried by the gripper: its pose relative to the tool."""

    name: str
    offset: Array
    rotation: Array


@dataclass
class Path:
    """Joint positions along a path, and the least time (s) each step needs at full speed."""

    q: Array
    dt: Array
    stage: str = ""
    grip: float | None = None

    @property
    def duration(self) -> float:
        return float(self.dt.sum()) + Motion.RAMP


@dataclass
class Scene:
    """The parts of the world a plan depends on."""

    qpos: Array
    held: Held | None = None
    touching: set[str] = field(default_factory=set)  # bodies the fingers may touch
    resting: bool = False  # the held object may touch what it stands on


class Planner:
    def __init__(self, model: mujoco.MjModel, joints: list[str], speeds: Array, site: str = "tcp", root: str = "base", tool_speed: float = 0.25) -> None:
        self.m = copy.copy(model)
        self.d = mujoco.MjData(self.m)
        self.speeds, self.site, self.tool_speed = np.asarray(speeds, float), self.m.site(site).id, tool_speed
        ids = [self.m.joint(j).id for j in joints]
        self.qadr = np.array([self.m.jnt_qposadr[i] for i in ids])
        self.vadr = np.array([self.m.jnt_dofadr[i] for i in ids])
        self.low, self.high = self.m.jnt_range[ids].T.copy()
        self.span = np.where(self.high - self.low > 0, self.high - self.low, 1.0)
        rooted = self.m.body(root).id
        self.robot = {b for b in range(self.m.nbody) if self._below(b, rooted)}
        self.hand = {b for b in self.robot if self.m.body(b).name in ("hand", "finger_left", "finger_right")}
        for g in range(self.m.ngeom):
            if int(self.m.geom_bodyid[g]) in self.robot:
                self.m.geom_margin[g] = MARGIN
        self.random = np.random.default_rng(7)  # the same request always gives the same plan
        self.ignored: set[tuple[int, int]] = set()

    def _below(self, body: int, root: int) -> bool:
        while body > 0:
            if body == root:
                return True
            body = int(self.m.body_parentid[body])
        return False

    def learn_neighbours(self, qpos: Array, q: Array) -> None:
        """Links that nearly touch in the rest position are neighbours, not collisions."""
        self._pose(Scene(qpos), q)
        for c in self.d.contact[:self.d.ncon]:
            a, b = sorted((int(self.m.geom_bodyid[c.geom1]), int(self.m.geom_bodyid[c.geom2])))
            if a in self.robot and b in self.robot:
                self.ignored.add((a, b))

    # --- Kinematics ---

    def forward(self, q: Array, qpos: Array | None = None) -> tuple[Array, Array]:
        if qpos is not None:
            self.d.qpos[:] = qpos
        self.d.qpos[self.qadr] = q
        mujoco.mj_kinematics(self.m, self.d)
        return self.d.site_xpos[self.site].copy(), self.d.site_xmat[self.site].reshape(3, 3).copy()

    def _solve(self, position: Array, rotation: Array, seed: Array, limited: bool = True) -> Array | None:
        """Damped least squares from one starting point."""
        q = seed.copy()
        jp, jr = np.zeros((3, self.m.nv)), np.zeros((3, self.m.nv))
        for _ in range(120):
            p, r = self.forward(q)
            e = np.empty(6)
            e[:3] = position - p
            e[3:] = 0.5 * (np.cross(r[:, 0], rotation[:, 0]) + np.cross(r[:, 1], rotation[:, 1]) + np.cross(r[:, 2], rotation[:, 2]))
            facing = np.trace(r.T @ rotation)
            if np.abs(e[:3]).max() < 1e-4 and np.abs(e[3:]).max() < 1e-3 and facing > 2.9:
                return q
            if facing < -0.99 and np.abs(e[3:]).max() < 1e-2:  # exactly opposite: nudge it off the balance point
                q = q + self.random.normal(0, 0.2, len(q)) * (self.span > 1)
                continue
            mujoco.mj_comPos(self.m, self.d)
            mujoco.mj_jacSite(self.m, self.d, jp, jr, self.site)
            j = np.vstack([jp[:, self.vadr], jr[:, self.vadr] * 0.3])
            e[3:] *= 0.3
            step = j.T @ np.linalg.solve(j @ j.T + 1e-4 * np.eye(6), e)
            q = q + step * min(1.0, 0.35 / max(1e-9, np.abs(step).max()))
            if limited:
                q = np.clip(q, self.low + 1e-4, self.high - 1e-4)
        return None

    def inverse(self, position: Array, rotation: Array, seeds: list[Array], many: bool = False) -> list[Array]:
        """Joint positions that put the tool there: the first one found, or several different ones."""
        found: list[Array] = []
        for seed in [*seeds, *(self.random.uniform(self.low, self.high) for _ in range(12 if many or not found else 0))]:
            q = self._solve(position, rotation, seed)
            if q is not None and all(np.abs(q - f).max() > 0.05 for f in found):
                found.append(q)
                if not many:
                    break
        return found

    def reachable(self, position: Array, rotation: Array, seeds: list[Array], what: str, many: bool = False) -> list[Array]:
        found = self.inverse(position, rotation, seeds, many)
        if not found:
            if any(self._solve(position, rotation, s, limited=False) is not None for s in seeds[:2]):
                raise Unreachable("JOINT_LIMIT", f"{what} cannot be reached without passing a joint limit.")
            raise Unreachable("OUT_OF_REACH", f"{what} is out of reach.")
        return found

    # --- Collisions ---

    def _pose(self, scene: Scene, q: Array) -> None:
        self.d.qpos[:] = scene.qpos
        self.d.qpos[self.qadr] = q
        mujoco.mj_kinematics(self.m, self.d)
        if scene.held:
            p, r = self.d.site_xpos[self.site], self.d.site_xmat[self.site].reshape(3, 3)
            at = self.m.joint(scene.held.name).qposadr[0]
            self.d.qpos[at:at + 3] = p + r @ scene.held.offset
            mujoco.mju_mat2Quat(self.d.qpos[at + 3:at + 7], (r @ scene.held.rotation).ravel())
            mujoco.mj_kinematics(self.m, self.d)
        mujoco.mj_collision(self.m, self.d)

    def collision(self, scene: Scene, q: Array) -> tuple[str, str] | None:
        """The first pair of bodies that would touch, or None."""
        self._pose(scene, q)
        held = self.m.body(scene.held.name).id if scene.held else -1
        for c in self.d.contact[:self.d.ncon]:
            a, b = sorted((int(self.m.geom_bodyid[c.geom1]), int(self.m.geom_bodyid[c.geom2])))
            ours = (a in self.robot) + (b in self.robot)
            if not ours and held not in (a, b):
                continue
            if ours == 2 and (a, b) in self.ignored:
                continue
            if held in (a, b):
                other = b if a == held else a
                if other in self.hand or (scene.resting and c.dist > -0.003):
                    continue
            elif ours == 1:
                other = b if a in self.robot else a
                if self.m.body(other).name in scene.touching and (a in self.hand or b in self.hand):
                    continue
                if c.dist > MARGIN:
                    continue
            return self.name(c.geom1), self.name(c.geom2)
        return None

    def name(self, geom: int) -> str:
        """The body a shape belongs to, or the shape itself for fixed things such as the table."""
        body = int(self.m.geom_bodyid[geom])
        return (self.m.geom(geom).name.removesuffix("_edge") if self.m.body_weldid[body] == 0 else self.m.body(body).name) or "the surroundings"

    def clear(self, scene: Scene, a: Array, b: Array, step: float = 0.03) -> bool:
        n = max(2, int(np.ceil(np.abs((b - a) / np.minimum(self.span, 3.0) * 3).max() / step)) + 1)
        return all(self.collision(scene, a + (b - a) * t) is None for t in np.linspace(0, 1, n)[1:])

    # --- Paths ---

    def timed(self, q: Array, stage: str, grip: float | None = None, straight: bool = False) -> Path:
        steps = np.abs(np.diff(q, axis=0)) / self.speeds
        dt = steps.max(axis=1) if len(steps) else np.zeros(0)
        if straight:
            points = np.array([self.forward(x)[0] for x in q])
            dt = np.maximum(dt, np.linalg.norm(np.diff(points, axis=0), axis=1) / (self.tool_speed * 0.6))
        return Path(q, np.maximum(dt, 1e-6), stage, grip)

    def straight(self, start: Array, a: Array, b: Array, rotation: Array, scene: Scene, what: str) -> Array:
        """Joint positions that move the tool along a straight line without turning it."""
        n = max(2, int(np.linalg.norm(b - a) / 0.008) + 1)
        out, q = [start], start
        for t in np.linspace(0, 1, n)[1:]:
            nxt = self._solve(a + (b - a) * t, rotation, q)
            if nxt is None or np.abs(nxt - q).max() > 0.5:
                raise Unreachable("OUT_OF_REACH", f"{what} cannot be reached in a straight line.")
            if hit := self.collision(scene, nxt):
                raise Unreachable("COLLISION", f"{what}: {describe(hit)}")
            out.append(nxt)
            q = nxt
        return np.array(out)

    def travel(self, scene: Scene, a: Array, b: Array, budget_s: float = 1.5) -> Array:
        """A collision-free path: directly if possible, otherwise by searching (RRT-Connect)."""
        for q, name in ((a, "The starting position"), (b, "The end of the path")):
            if hit := self.collision(scene, q):
                raise Unreachable("COLLISION", f"{name} is blocked: {describe(hit)}")
        if self.clear(scene, a, b):
            return self._dense(np.array([a, b]))
        trees: list[tuple[list[Array], list[int]]] = [([a], [-1]), ([b], [-1])]
        deadline = time.monotonic() + budget_s
        reach = 0.25
        while time.monotonic() < deadline:
            for k in (0, 1):
                nodes, parents = trees[k]
                target = self.random.uniform(self.low, self.high)
                i = self._nearest(nodes, target)
                new = self._toward(nodes[i], target, reach)
                if not self.clear(scene, nodes[i], new):
                    continue
                nodes.append(new)
                parents.append(i)
                others, others_parents = trees[1 - k]
                j = self._nearest(others, new)
                while True:
                    nxt = self._toward(others[j], new, reach)
                    if not self.clear(scene, others[j], nxt):
                        break
                    others.append(nxt)
                    others_parents.append(j)
                    j = len(others) - 1
                    if np.allclose(nxt, new):
                        one, two = self._trace(trees[k], len(nodes) - 1), self._trace(trees[1 - k], j)
                        path = one[::-1] + two[1:] if k == 0 else two[::-1] + one[1:]
                        return self._dense(self._shorten(scene, path))
        raise Unreachable("NO_PATH", "No path around the obstacles was found.")

    def _nearest(self, nodes: list[Array], q: Array) -> int:
        return int(np.argmin((((np.array(nodes) - q) / self.span) ** 2).sum(axis=1)))

    def _toward(self, a: Array, b: Array, reach: float) -> Array:
        d = (b - a) / np.minimum(self.span, 3.0) * 3
        far = float(np.abs(d).max())
        return b if far <= reach else a + (b - a) * (reach / far)

    @staticmethod
    def _trace(tree: tuple[list[Array], list[int]], i: int) -> list[Array]:
        out = []
        while i >= 0:
            out.append(tree[0][i])
            i = tree[1][i]
        return out

    def _shorten(self, scene: Scene, path: list[Array]) -> Array:
        for _ in range(60):
            if len(path) < 3:
                break
            i, j = sorted(self.random.integers(0, len(path), 2))
            if j - i > 1 and self.clear(scene, path[i], path[j]):
                path = path[:i + 1] + path[j:]
        return np.array(path)

    def _dense(self, corners: Array) -> Array:
        """Fill in points, and round the corners so that the arm does not have to stop at them."""
        out = [corners[0]]
        for a, b in itertools.pairwise(corners):
            n = max(2, int(np.ceil((np.abs(b - a) / self.span).max() * 60)) + 1)
            out += [a + (b - a) * t for t in np.linspace(0, 1, n)[1:]]
        q = np.array(out)
        if len(corners) > 2:
            for _ in range(8):
                q[1:-1] = 0.25 * q[:-2] + 0.5 * q[1:-1] + 0.25 * q[2:]
        return q


def describe(pair: tuple[str, str]) -> str:
    a, b = pair
    return f"{a.replace('_', ' ')} would touch {b.replace('_', ' ')}."


class Tracker:
    """Follows a target that keeps changing, within the speed of each joint.

    It is never faster than it can brake, so it comes to rest at the newest target and not beyond it.
    """

    LAG = 0.04  # seconds it trails behind a moving target
    endless = True

    def __init__(self, q: Array, speeds: Array) -> None:
        self.q, self.target, self.velocity = q.copy(), q.copy(), np.zeros(len(q))
        self.speeds, self.acceleration = speeds, speeds / 0.12
        self.hold = False

    @property
    def resting(self) -> bool:
        return bool((np.abs(self.velocity) < 0.002 * self.speeds).all() and (self.hold or (np.abs(self.target - self.q) < 1e-4).all()))

    @property
    def goal(self) -> Array | None:
        return None if self.hold else self.q

    def advance(self, dt: float) -> Array:
        gap = self.target - self.q
        limit = np.minimum(self.speeds, np.minimum(np.abs(gap) / self.LAG, np.sqrt(1.8 * self.acceleration * np.abs(gap))))
        wanted = np.zeros(len(gap)) if self.hold else np.sign(gap) * limit
        change = self.acceleration * dt
        self.velocity = self.velocity + np.clip(wanted - self.velocity, -change, change)
        self.q = self.q + self.velocity * dt
        return self.q


class Motion:
    """Follows a path with smooth starts and stops. It can slow to a halt anywhere and carry on."""

    RAMP = 0.35  # seconds to reach full speed
    endless = False

    def __init__(self, path: Path, speed: float = 1.0) -> None:
        self.q = path.q
        self.at = np.concatenate([[0.0], np.cumsum(path.dt)]) / speed
        self.s, self.rate, self.hold = 0.0, 0.0, False
        self.velocity = np.zeros(path.q.shape[1])
        self._last = path.q[0]

    @property
    def finished(self) -> bool:
        return self.s >= self.at[-1] - 1e-9

    @property
    def resting(self) -> bool:
        return self.finished or (self.hold and self.rate <= 0)

    @property
    def goal(self) -> Array | None:
        """Where the arm is to stay. None if it stopped on the way."""
        return self.q[-1] if self.finished else None

    @property
    def fraction(self) -> float:
        return 1.0 if self.at[-1] <= 0 else self.s / float(self.at[-1])

    def advance(self, dt: float) -> Array:
        q = self._next(dt)
        self.velocity, self._last = (q - self._last) / dt, q
        return q

    def _next(self, dt: float) -> Array:
        left = float(self.at[-1]) - self.s
        wanted = 0.0 if self.hold else min(1.0, max(0.02, np.sqrt(1.7 * left / self.RAMP)))
        change = dt / self.RAMP
        self.rate += float(np.clip(wanted - self.rate, -change, change))
        self.s = min(self.s + self.rate * dt, float(self.at[-1]))
        i = min(int(np.searchsorted(self.at, self.s, side="right")) - 1, len(self.q) - 2) if len(self.q) > 1 else 0
        if len(self.q) == 1:
            return self.q[0]
        width = self.at[i + 1] - self.at[i]
        t = (self.s - self.at[i]) / width if width > 0 else 1.0
        return self.q[i] + (self.q[i + 1] - self.q[i]) * min(1.0, t)
