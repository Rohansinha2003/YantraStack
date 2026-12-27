"""Where the links of a Universal Robots arm are, from the measurements that its maker publishes.

The controller knows the calibrated measurements of its own arm. These nominal ones are a few millimetres off.
They serve to look at a path before it is driven. The robot itself works out where its target is.

A place is a pair of a rotation (three rows) and a position in metres.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Sequence

Vec = tuple[float, float, float]
Rotation = tuple[Vec, Vec, Vec]
Place = tuple[Rotation, Vec]

JOINTS = ("shoulder_pan", "shoulder_lift", "elbow", "wrist_1", "wrist_2", "wrist_3")
ALPHA = (math.pi / 2, 0.0, 0.0, math.pi / 2, -math.pi / 2, 0.0)
# d1, a2, a3, d4, d5, d6 in metres:
# https://www.universal-robots.com/articles/ur/application-installation/dh-parameters-for-calculations-of-kinematics-and-dynamics/
MODELS: dict[str, tuple[float, float, float, float, float, float]] = {
    "UR3e": (0.15185, -0.24355, -0.2132, 0.13105, 0.08535, 0.0921),
    "UR5e": (0.1625, -0.425, -0.3922, 0.1333, 0.0997, 0.0996),
    "UR7e": (0.1625, -0.425, -0.3922, 0.1333, 0.0997, 0.0996),
    "UR8 Long": (0.2186, -0.8989, -0.7149, 0.1824, 0.1361, 0.1434),
    "UR10e": (0.1807, -0.6127, -0.57155, 0.17415, 0.11985, 0.11655),
    "UR12e": (0.1807, -0.6127, -0.57155, 0.17415, 0.11985, 0.11655),
    "UR15": (0.2186, -0.6475, -0.5164, 0.1824, 0.1361, 0.1434),
    "UR16e": (0.1807, -0.4784, -0.36, 0.17415, 0.11985, 0.11655),
    "UR18": (0.2186, -0.475, -0.3389, 0.1824, 0.1361, 0.1434),
    "UR20": (0.2363, -0.862, -0.7287, 0.201, 0.1593, 0.1543),
    "UR30": (0.2363, -0.637, -0.5037, 0.201, 0.1593, 0.1543),
}
STILL: Place = (((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), (0.0, 0.0, 0.0))


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def turn(r: Rotation, v: Sequence[float]) -> Vec:
    return _dot(r[0], v), _dot(r[1], v), _dot(r[2], v)


def join(a: Place, b: Place) -> Place:
    """The place ``b``, given as seen from ``a``."""
    columns = tuple(zip(*b[0], strict=True))
    x, y, z = turn(a[0], b[1])
    r = tuple((_dot(row, columns[0]), _dot(row, columns[1]), _dot(row, columns[2])) for row in a[0])
    return (r[0], r[1], r[2]), (x + a[1][0], y + a[1][1], z + a[1][2])


def inverse(a: Place) -> Place:
    c = tuple(zip(*a[0], strict=True))
    r: Rotation = ((c[0][0], c[0][1], c[0][2]), (c[1][0], c[1][1], c[1][2]), (c[2][0], c[2][1], c[2][2]))
    x, y, z = turn(r, a[1])
    return r, (-x, -y, -z)


def from_vector(pose: Sequence[float]) -> Place:
    """From the way in which the robot writes it: x, y, z and a rotation vector."""
    x, y, z, *v = pose
    angle = math.hypot(*v)
    if angle < 1e-12:
        return STILL[0], (x, y, z)
    a, b, c = (n / angle for n in v)
    s, k = math.sin(angle), 1 - math.cos(angle)
    return ((1 - k * (b * b + c * c), k * a * b - s * c, k * a * c + s * b),
            (k * a * b + s * c, 1 - k * (a * a + c * c), k * b * c - s * a),
            (k * a * c - s * b, k * b * c + s * a, 1 - k * (a * a + b * b))), (x, y, z)


def quaternion(r: Rotation) -> tuple[float, float, float, float]:
    """w, x, y, z, with w not negative."""
    size = (1 + r[0][0] + r[1][1] + r[2][2], 1 + r[0][0] - r[1][1] - r[2][2], 1 - r[0][0] + r[1][1] - r[2][2], 1 - r[0][0] - r[1][1] + r[2][2])
    i = max(range(4), key=lambda n: size[n])
    a, b, c = r[2][1] - r[1][2], r[0][2] - r[2][0], r[1][0] - r[0][1]
    d, e, f = r[0][1] + r[1][0], r[0][2] + r[2][0], r[1][2] + r[2][1]
    q = ((size[0], a, b, c), (a, size[1], d, e), (b, d, size[2], f), (c, e, f, size[3]))[i]
    n = math.copysign(2 * math.sqrt(size[i]), q[0] or 1.0)
    return q[0] / n, q[1] / n, q[2] / n, q[3] / n


def to_vector(place: Place) -> list[float]:
    w, *v = quaternion(place[0])
    n = math.hypot(*v)
    k = 2 * math.atan2(n, w) / n if n > 1e-12 else 2.0
    return [*place[1], *(k * c for c in v)]


def pointing_down(target: Sequence[float], yaw: float) -> Place:
    c, s = math.cos(yaw), math.sin(yaw)
    return ((c, s, 0.0), (s, -c, 0.0), (0.0, 0.0, -1.0)), (target[0], target[1], target[2])


def _step(theta: float, d: float, a: float, alpha: float) -> Place:
    c, s, ca, sa = math.cos(theta), math.sin(theta), math.cos(alpha), math.sin(alpha)
    return ((c, -s * ca, s * sa), (s, c * ca, -c * sa), (0.0, sa, ca)), (a * c, a * s, d)


class Arm:
    def __init__(self, model: str) -> None:
        self.d1, self.a2, self.a3, self.d4, self.d5, self.d6 = size = MODELS[model]
        self.d, self.a = (self.d1, 0.0, 0.0, self.d4, self.d5, self.d6), (0.0, self.a2, self.a3, 0.0, 0.0, 0.0)
        self.reach = round(-self.a2 - self.a3 + self.d5, 3)  # of the last wrist, from the shoulder
        self.thickness = 0.04 + 0.04 * (-size[1] - size[2])  # of the upper arm and the column, estimated

    def frames(self, q: Sequence[float], tool: Place = STILL) -> list[Place]:
        """The base, the ends of the six links, and the tool."""
        out = [STILL]
        for i in range(6):
            out.append(join(out[-1], _step(q[i], self.d[i], self.a[i], ALPHA[i])))
        return [*out, join(out[-1], tool)]

    def solutions(self, target: Place, tool: Place = STILL) -> list[list[float]]:
        """Every way to bring the tool there: the shoulder left or right, the elbow up or down, the wrist turned or not."""
        flange = join(target, inverse(tool))
        r, p = flange
        out: list[list[float]] = []
        x, y = p[0] - self.d6 * r[0][2], p[1] - self.d6 * r[1][2]
        away = math.hypot(x, y)
        if away < self.d4:
            return out  # too close to its own axis
        for side in (1, -1):
            q1 = math.atan2(y, x) + side * math.acos(self.d4 / away) + math.pi / 2
            s1, c1 = math.sin(q1), math.cos(q1)
            lean = (p[0] * s1 - p[1] * c1 - self.d4) / self.d6
            if abs(lean) > 1 + 1e-9:
                continue
            for flip in (1, -1):
                q5 = flip * math.acos(max(-1.0, min(1.0, lean)))
                s5 = math.sin(q5)
                # With the fifth axis straight the fourth and sixth turn about the same line; then the sixth stays at zero
                q6 = math.atan2((-r[0][1] * s1 + r[1][1] * c1) / s5, (r[0][0] * s1 - r[1][0] * c1) / s5) if abs(s5) > 1e-9 else 0.0
                wrist = join(_step(q5, self.d5, 0.0, ALPHA[4]), _step(q6, self.d6, 0.0, 0.0))
                fourth = join(join(inverse(_step(q1, self.d1, 0.0, ALPHA[0])), flange), inverse(wrist))
                bx, by, _ = join(fourth, (STILL[0], (0.0, -self.d4, 0.0)))[1]
                span = bx * bx + by * by
                bend = (span - self.a2 ** 2 - self.a3 ** 2) / (2 * self.a2 * self.a3)
                if abs(bend) > 1:
                    continue  # out of reach, or too close
                for elbow in (1, -1):
                    q3 = elbow * math.acos(bend)
                    q2 = math.atan2(-by, -bx) - math.asin(max(-1.0, min(1.0, -self.a3 * math.sin(q3) / math.sqrt(span))))
                    before = join(_step(q2, 0.0, self.a2, 0.0), _step(q3, 0.0, self.a3, 0.0))
                    left = join(inverse(before), fourth)[0]
                    q4 = math.atan2(left[1][0], left[0][0])
                    out.append([math.remainder(v, 2 * math.pi) for v in (q1, q2, q3, q4, q5, q6)])
        return out

    def touches_itself(self, frames: list[Place]) -> bool:
        """A rough look with straight lines and an estimated thickness: do the wrist or the tool come too close to the column or the upper arm?"""
        p = [f[1] for f in frames]
        return any(apart(a, b) < self.thickness + 0.03 for a in itertools.pairwise(p[3:]) for b in ((p[0], p[1]), (p[1], p[2])))


def apart(one: tuple[Vec, Vec], other: tuple[Vec, Vec]) -> float:
    """The shortest distance between two straight pieces."""
    (p, p2), (q, q2) = one, other
    u, v, w = (tuple(b - a for a, b in zip(m, n, strict=True)) for m, n in ((p, p2), (q, q2), (q, p)))
    a, b, c, d, e = _dot(u, u), _dot(u, v), _dot(v, v), _dot(u, w), _dot(v, w)
    slant = a * c - b * b

    def clamp(n: float) -> float:
        return max(0.0, min(1.0, n))
    s = clamp((b * e - c * d) / slant) if slant > 1e-12 else 0.0
    t = clamp((b * s + e) / c) if c > 1e-12 else 0.0
    s = clamp((b * t - d) / a) if a > 1e-12 else 0.0
    return math.dist([m + s * n for m, n in zip(p, u, strict=True)], [m + t * n for m, n in zip(q, v, strict=True)])


def between(start: Sequence[float], goal: Sequence[float], widest: float = 0.03) -> list[list[float]]:
    """Points of a joint movement, close enough together that no joint turns by more than ``widest`` in between."""
    n = max(1, math.ceil(max(abs(b - a) for a, b in zip(start, goal, strict=True)) / widest))
    return [[a + (b - a) * i / n for a, b in zip(start, goal, strict=True)] for i in range(n + 1)]


def fastest(points: Iterable[list[Place]], turned: float) -> float:
    """How far the elbow, a wrist or the tool moves at most while the joint that turns the most turns by one radian."""
    farthest = max((math.dist(a[i][1], b[i][1]) for a, b in itertools.pairwise(points) for i in (2, 3, 4, 5, 6, 7)), default=0.0)
    return farthest / turned if turned > 0 else 0.0
