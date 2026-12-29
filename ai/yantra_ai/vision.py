"""Finds coloured objects in a picture with depth, and measures where they are.

Everything here is classical image processing. It runs offline, on a CPU, in a few milliseconds.
"""

from __future__ import annotations

import base64
import math
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
from yantrastack.errors import YantraError

Json = dict[str, Any]
Array = np.ndarray

# Hue ranges on OpenCV's 0-179 scale. Red wraps around.
COLOURS: dict[str, list[tuple[int, int]]] = {"red": [(0, 5), (172, 179)], "orange": [(7, 19)], "yellow": [(22, 34)], "green": [(45, 85)], "blue": [(100, 124)], "purple": [(128, 155)]}


@dataclass
class Frame:
    """A camera picture, and the camera's position and optics if they are known: ``focal`` is 0 when they are not."""

    bgr: Array
    depth: Array | None  # metres along the viewing direction
    focal: float
    centre: tuple[float, float]
    position: Array
    rotation: Array
    time_s: float
    simulated: bool
    camera: str = ""

    @classmethod
    def from_json(cls, j: Json) -> Frame:
        def decode(text: str, how: int) -> Array:
            image = cv2.imdecode(np.frombuffer(base64.b64decode(text), np.uint8), how)
            if image is None:
                raise ValueError("The picture cannot be read.")
            return image
        depth = decode(j["depth"], cv2.IMREAD_UNCHANGED).astype(np.float32) / 10000 if "depth" in j else None
        if "rotation" in j:
            focal, centre, position, rotation = j["focal_px"], (j["centre_px"][0], j["centre_px"][1]), np.array(j["position"]["value"]), np.array(j["rotation"]).reshape(3, 3)
        else:  # an ordinary camera that nobody has measured: a picture to look at
            depth, focal, centre, position, rotation = None, 0.0, (j["width"] / 2, j["height"] / 2), np.zeros(3), np.eye(3)
        return cls(decode(j["image"], cv2.IMREAD_COLOR), depth, focal, centre, position, rotation, j["time_s"], j["simulated"], j["camera"])

    def project(self, point: Array) -> tuple[float, float]:
        """Pixel at which a point in the world appears."""
        x, y, z = self.rotation.T @ (np.asarray(point) - self.position)
        return self.centre[0] + self.focal * x / -z - 0.5, self.centre[1] - self.focal * y / -z - 0.5

    def point(self, u: float, v: float) -> Array:
        """Position in the world of what is seen at a pixel."""
        if self.depth is None:
            raise ValueError("This picture has no depth.")
        z = float(self.depth[round(v), round(u)])
        return self.position + self.rotation @ np.array([(u + 0.5 - self.centre[0]) / self.focal * z, (self.centre[1] - v - 0.5) / self.focal * z, -z])

    def points(self, mask: Array) -> Array:
        """Positions in the world of every pixel in a mask."""
        assert self.depth is not None
        v, u = np.nonzero(mask)
        z = self.depth[v, u]
        local = np.stack([(u + 0.5 - self.centre[0]) / self.focal * z, (self.centre[1] - v - 0.5) / self.focal * z, -z], axis=1)
        return self.position + local @ self.rotation.T


@dataclass
class Detection:
    """One object. ``position`` is its centre and ``size`` its extent, in metres in the world frame."""

    colour: str
    shape: str  # block, box or cylinder
    position: Array
    size: tuple[float, float, float]
    yaw: float
    confidence: float  # how well colour and outline fit, from 0 to 1. Not a probability.
    box: tuple[int, int, int, int]  # x, y, width and height in the picture

    @property
    def label(self) -> str:
        return f"{self.colour} {self.shape}"

    def to_json(self) -> Json:
        return {"label": self.label, "colour": self.colour, "shape": self.shape, "confidence": round(self.confidence, 3), "box": list(self.box), "yaw": {"value": round(self.yaw, 4), "unit": "rad", "frame": "world"},
                "position": {"value": [round(float(v), 4) for v in self.position], "unit": "m", "frame": "world"}, "size": {"value": [round(float(v), 4) for v in self.size], "unit": "m"}}


def grab(robot: Any, camera: str = "", width: int = 640, height: int = 480) -> Frame:
    """Take a picture, with depth if the camera measures it. Without a name: the camera above the scene, or the only one."""
    return Frame.from_json(robot.query("camera", name=camera or robot.info.get("cameras", ["top"])[0], width=width, height=height, depth=True))


def colour_mask(hsv: Array, colour: str) -> Array:
    mask = np.zeros(hsv.shape[:2], np.uint8)
    for low, high in COLOURS[colour]:
        mask |= cv2.inRange(hsv, np.array([low, 130, 60]), np.array([high, 255, 255])).astype(np.uint8)
    return mask


def detect(frame: Frame, *, smallest: float = 0.012, largest: float = 0.15, ceiling: float = 0.25, min_confidence: float = 0.5) -> list[Detection]:
    """Coloured blocks, boxes and cylinders standing upright, surest first.

    Needs depth. The position comes from the top face, which is also what a gripper from above sees.
    Things thinner than ``smallest``, wider than ``largest`` or higher than ``ceiling`` are taken to be
    part of the machine.
    """
    if frame.depth is None:
        raise YantraError("NO_DEPTH", "This camera measures no distance, so nothing can be located in its pictures.")
    hsv = cv2.cvtColor(frame.bgr, cv2.COLOR_BGR2HSV)
    found = []
    for colour in COLOURS:
        mask = colour_mask(hsv, colour)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        for i in range(1, count):
            x, y, w, h, area = (int(v) for v in stats[i])
            if area < 40 or x == 0 or y == 0 or x + w == mask.shape[1] or y + h == mask.shape[0]:
                continue
            window = (slice(max(0, y - 6), y + h + 6), slice(max(0, x - 6), x + w + 6))
            d = _measure(frame, labels[window] == i, window, colour, (x, y, w, h))
            if d and smallest <= min(d.size[:2]) and max(d.size) <= largest and d.size[2] >= smallest and d.position[2] + d.size[2] / 2 <= ceiling and d.confidence >= min_confidence:
                found.append(d)
    return sorted(found, key=lambda d: -d.confidence)


def _measure(frame: Frame, mask: Array, window: tuple[slice, slice], colour: str, box: tuple[int, int, int, int]) -> Detection | None:
    assert frame.depth is not None
    whole = np.zeros(frame.depth.shape, bool)
    whole[window] = mask
    points = frame.points(whole)
    top = float(np.percentile(points[:, 2], 97))
    face = points[np.abs(points[:, 2] - top) < 0.004]
    if len(face) < 20:
        return None
    (cx, cy), (a, b), degrees = cv2.minAreaRect(face[:, :2].astype(np.float32))
    if min(a, b) < 1e-3:
        return None
    pixel = float(np.median(frame.depth[whole])) / frame.focal  # outlines run through pixel centres
    fill = float(cv2.contourArea(cv2.convexHull(face[:, :2].astype(np.float32)))) / (a * b)
    round_ = fill < 0.88
    fit = 1 - abs(fill - (math.pi / 4 if round_ else 1.0)) / (math.pi / 4 if round_ else 1.0)
    # The surface it stands on: the highest level just outside its outline.
    ring = np.zeros_like(whole)
    ring[window] = cv2.dilate(mask.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool) & ~mask
    around = frame.points(ring)[:, 2]
    around = around[(around < top - 0.008) & (around > top - 0.20)]
    if len(around) < 8:
        return None
    levels, edges = np.histogram(around, bins=max(1, int(np.ptp(around) / 0.004)))
    good = np.nonzero(levels >= max(6, 0.12 * len(around)))[0]
    support = float(np.median(around[(around >= edges[good[-1]]) & (around <= edges[good[-1] + 1])])) if len(good) else float(np.median(around))
    filled = mask.sum() / max(1, cv2.contourArea(cv2.convexHull(np.argwhere(mask)[:, ::-1].astype(np.int32))))
    height = top - support
    long, short = (a, b) if a >= b else (b, a)
    yaw = math.radians(degrees if a >= b else degrees + 90)
    cube = long / short < 1.2
    yaw = math.remainder(yaw, math.pi / 2 if cube else math.pi)
    return Detection(colour, "cylinder" if round_ else "block" if cube and height < 1.35 * long else "box", np.array([cx, cy, (top + support) / 2]), (long + pixel, short + pixel, height), 0.0 if round_ else yaw,
                     float(np.clip(fit * min(1.0, filled), 0, 1)), box)
