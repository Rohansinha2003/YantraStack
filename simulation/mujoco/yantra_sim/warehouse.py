"""A small warehouse: racks, stations, a charging dock, and the map a robot has of it."""

from __future__ import annotations

import heapq
import math

import numpy as np

HALF = (5.0, 3.5)  # half the size of the floor
CELL = 0.05

# name -> (x, y, heading, label)
STATIONS = {"dock": (-4.2, -2.6, math.pi / 2, "Charging dock"), "station_a": (-1.5, 0.5, 0.0, "Station A"), "station_b": (3.9, 1.0, math.pi / 2, "Station B"), "station_c": (0.9, 2.7, math.pi, "Station C")}
RACKS = {"rack_1": (-1.5, 1.35, 1.5, 0.25), "rack_2": (-1.5, -0.35, 1.5, 0.25), "rack_3": (2.6, 0.9, 0.25, 1.3), "pallet": (1.2, -1.7, 0.45, 0.45)}

# Shapes of a robot touch the world, but not each other, and the laser scanner does not see them.
ROBOT = 'contype="0" conaffinity="1" group="2"'
SHOW = 'contype="0" conaffinity="0" group="2"'
LIGHT, DARK, GREY, RUBBER, BLUE = "0.93 0.94 0.96 1", "0.05 0.09 0.17 1", "0.24 0.27 0.33 1", "0.16 0.18 0.22 1", "0.14 0.31 1 1"


def warehouse(name: str, robot: str, actuators: str, sensors: str, timestep: float, extra: str = "") -> str:
    """The MuJoCo model of the building with one robot in it."""
    walls = "".join(f'<geom name="wall_{n}" type="box" size="{sx} {sy} 0.25" pos="{x} {y} 0.25" rgba="0.80 0.83 0.88 1"/>' for n, x, y, sx, sy in (
        ("north", 0, HALF[1] + 0.05, HALF[0] + 0.1, 0.05), ("south", 0, -HALF[1] - 0.05, HALF[0] + 0.1, 0.05), ("east", HALF[0] + 0.05, 0, 0.05, HALF[1]), ("west", -HALF[0] - 0.05, 0, 0.05, HALF[1])))
    racks = ""
    for n, (x, y, sx, sy) in RACKS.items():
        if n == "pallet":
            racks += f'<geom name="{n}" type="box" size="{sx} {sy} 0.35" pos="{x} {y} 0.35" rgba="0.78 0.60 0.38 1"/>'
            continue
        racks += f'<geom name="{n}" type="box" size="{sx} {sy} 0.55" pos="{x} {y} 0.55" rgba="0.55 0.60 0.68 1"/>'
        racks += "".join(f'<geom name="{n}_beam{i}" type="box" size="{sx + 0.005} {sy + 0.005} 0.025" pos="{x} {y} {z}" rgba="1 0.39 0.12 1" contype="0" conaffinity="0"/>' for i, z in enumerate((0.35, 0.75)))
    spots = "".join(f'<geom name="mark_{n}" type="cylinder" size="0.30 0.002" pos="{x} {y} 0.002" rgba="{"0.14 0.31 1 1" if n != "dock" else "0.10 0.62 0.30 1"}" contype="0" conaffinity="0"/>' for n, (x, y, _, _) in STATIONS.items())
    boxes = "".join(f'<body name="{n}" pos="{x} {y} 0.2"><freejoint name="{n}"/><geom name="{n}" type="box" size="0.2 0.2 0.2" mass="8" rgba="0.85 0.66 0.42 1"/></body>' for n, x, y in (("box_1", 4.3, -2.8), ("box_2", 3.7, -2.8)))
    return f"""<mujoco model="{name}">
  <compiler angle="radian" autolimits="true"/><option timestep="{timestep}" integrator="implicitfast" cone="elliptic" impratio="30"/>
  <statistic center="0 0 0" extent="6"/>{extra}
  <visual><global offwidth="1280" offheight="960"/><map znear="0.01" zfar="4"/><quality shadowsize="2048"/><headlight ambient="0.28 0.28 0.3" diffuse="0.2 0.2 0.2" specular="0 0 0"/></visual>
  <worldbody>
    <light pos="-2 -3 7" dir="0.2 0.35 -0.9" diffuse="0.6 0.6 0.6" specular="0.1 0.1 0.1" castshadow="true" attenuation="1 0 0"/>
    <light pos="3 3 7" dir="-0.2 -0.2 -1" diffuse="0.25 0.25 0.27" castshadow="false" attenuation="1 0 0"/>
    <geom name="floor" type="plane" size="{HALF[0]} {HALF[1]} 0.1" rgba="0.62 0.65 0.70 1" friction="1 0.005 0.0001"/>
    {walls}{racks}{spots}
    <camera name="overview" pos="0 -9.0 8.2" xyaxes="1 0 0 0 0.68 0.735" fovy="40"/>
    <camera name="top" pos="0 0 9.6" xyaxes="1 0 0 0 1 0" fovy="42"/>
    {robot}{boxes}
  </worldbody>
  <actuator>{actuators}</actuator>
  <sensor>{sensors}<gyro name="gyro" site="imu"/><accelerometer name="accelerometer" site="imu"/></sensor>
</mujoco>"""


class Grid:
    """What the robot knows about the floor: the building plan, plus obstacles its LiDAR has seen."""

    def __init__(self, radius: float) -> None:
        self.radius = radius  # of the circle around the robot
        self.size = (round(2 * HALF[0] / CELL), round(2 * HALF[1] / CELL))
        xs, ys = (np.arange(n) * CELL + CELL / 2 - h for n, h in zip(self.size, HALF, strict=True))
        self.x, self.y = np.meshgrid(xs, ys, indexing="ij")
        self.fixed = np.zeros(self.size, bool)
        for x, y, sx, sy in RACKS.values():
            self.fixed |= (np.abs(self.x - x) <= sx) & (np.abs(self.y - y) <= sy)
        self.seen = np.zeros(self.size, bool)
        self.seen_at = np.full(self.size, -math.inf)
        self.known = self._around(self.fixed, 0.12) | (HALF[0] - np.abs(self.x) < 0.12) | (HALF[1] - np.abs(self.y) < 0.12)

    MEMORY = 45.0  # seconds an obstacle is remembered after it was last seen

    def observe(self, points: np.ndarray, now: float) -> bool:
        """Note obstacles that are not part of the building. True if there is something new."""
        inside = points[(np.abs(points[:, 0]) < HALF[0]) & (np.abs(points[:, 1]) < HALF[1])]
        i, j = np.minimum((inside + HALF) / CELL, np.array(self.size) - 1).astype(int).T
        new = ~self.known[i, j]
        self.seen_at[i[new], j[new]] = now
        before = self.seen
        self.seen = now - self.seen_at < self.MEMORY
        return bool((self.seen & ~before).any())

    def _around(self, blocked: np.ndarray, radius: float) -> np.ndarray:
        out = blocked.copy()
        n = int(radius / CELL)
        for i in range(-n, n + 1):
            for j in range(-n, n + 1):
                if 0 < i * i + j * j <= (radius / CELL) ** 2:
                    a, b = max(0, i), min(self.size[0], self.size[0] + i)
                    c, d = max(0, j), min(self.size[1], self.size[1] + j)
                    out[a:b, c:d] |= blocked[a - i:b - i, c - j:d - j]
        return out

    def index(self, x: float, y: float) -> tuple[int, int]:
        return (int(np.clip((x + HALF[0]) / CELL, 0, self.size[0] - 1)), int(np.clip((y + HALF[1]) / CELL, 0, self.size[1] - 1)))

    def near(self, radius: float) -> np.ndarray:
        """Cells within ``radius`` of anything solid, including the walls."""
        return self._around(self.fixed | self.seen, radius) | (HALF[0] - np.abs(self.x) < radius) | (HALF[1] - np.abs(self.y) < radius)

    def path(self, start: tuple[float, float], goal: tuple[float, float]) -> np.ndarray | None:
        """Shortest way that keeps the robot clear of obstacles (A*), with corners cut where that is safe."""
        solid, tight = self.near(self.radius), self.near(self.radius + 0.15)
        a, b = self.index(*start), self.index(*goal)
        if solid[b]:
            return None
        solid[a] = False
        cost = np.where(tight, 1.8, 1.0)
        best = {a: 0.0}
        parent: dict[tuple[int, int], tuple[int, int]] = {}
        heap = [(0.0, a)]
        steps = [(i, j, math.hypot(i, j)) for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j]
        while heap:
            _, here = heapq.heappop(heap)
            if here == b:
                break
            for i, j, length in steps:
                n = (here[0] + i, here[1] + j)
                if not (0 <= n[0] < self.size[0] and 0 <= n[1] < self.size[1]) or (solid[n] and not solid[here]) or (solid[n] and n != b and best[here] > 4):
                    continue
                g = best[here] + length * float(cost[n])
                if g < best.get(n, math.inf):
                    best[n], parent[n] = g, here
                    dx, dy = abs(n[0] - b[0]), abs(n[1] - b[1])
                    heapq.heappush(heap, (g + max(dx, dy) + 0.414 * min(dx, dy), n))
        if b not in parent and a != b:
            return None
        cells = [b]
        while cells[-1] != a:
            cells.append(parent[cells[-1]])
        points = [start, *[(float(self.x[c]), float(self.y[c])) for c in reversed(cells[1:-1])], goal]
        out, i = [points[0]], 0
        while i < len(points) - 1:  # pull the string tight
            j = len(points) - 1
            while j > i + 1 and not self.clear(points[i], points[j], tight if i or j < len(points) - 1 else solid):
                j -= 1
            out.append(points[j])
            i = j
        return np.array(out)

    def clear(self, a: tuple[float, float], b: tuple[float, float], solid: np.ndarray) -> bool:
        n = max(2, int(math.dist(a, b) / (CELL / 2)))
        return not any(solid[self.index(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)] for t in np.linspace(0, 1, n))
