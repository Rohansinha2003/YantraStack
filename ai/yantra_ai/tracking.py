"""Follows objects from picture to picture: which one is which, where it is and how fast it moves.

Each object has a filter that expects it to keep its speed. That smooths the noise of single
measurements, and it carries an object over the moments in which a gripper hides it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .vision import Array, Detection

GATE = 30.7  # squared distance in standard deviations; one true match in a million lies outside
NEAR = 0.02  # metres; two objects cannot be this close to each other, so it is the same one


@dataclass
class Track:
    id: int
    last: Detection
    first_seen_s: float
    seen_s: float
    state: Array  # position and velocity, one column for each axis
    spread: Array = field(repr=False)  # uncertainty of position and velocity, the same for every axis
    hits: int = 1
    time_s: float = 0.0

    @property
    def position(self) -> Array:
        return np.asarray(self.state[0])

    @property
    def velocity(self) -> Array:
        return np.asarray(self.state[1])

    @property
    def hidden_s(self) -> float:
        """For how long the object has not been seen. Meanwhile its position is an expectation."""
        return self.time_s - self.seen_s

    def to_json(self) -> dict[str, Any]:
        return {**self.last.to_json(), "id": self.id, "hidden_s": round(self.hidden_s, 3), "seen_for_s": round(self.seen_s - self.first_seen_s, 3),
                "position": {"value": [round(float(v), 4) for v in self.position], "unit": "m", "frame": "world"},
                "velocity": {"value": [round(float(v), 4) for v in self.velocity], "unit": "m/s", "frame": "world"}}


class Tracker:
    """``noise_m`` is the error of one measurement, ``agility`` how hard objects are accelerated in m/s2."""

    def __init__(self, noise_m: float = 0.002, agility: float = 0.8, forget_s: float = 3.0, confirm: int = 2) -> None:
        self.noise, self.agility, self.forget_s, self.confirm = noise_m**2, agility**2, forget_s, confirm
        self.tracks: list[Track] = []
        self.created = 0
        self.time_s: float | None = None

    def update(self, detections: Sequence[Detection], time_s: float) -> list[Track]:
        """Take in one picture and return the objects seen often enough to be believed."""
        if self.time_s is not None and time_s < self.time_s:
            self.tracks.clear()  # the clock was set back, for example by a reset of the simulation
        for t in self.tracks:
            self._expect(t, time_s)
        pairs = sorted((self._unlikely(t, d), i, j) for i, t in enumerate(self.tracks) for j, d in enumerate(detections) if self._possible(t, d))
        tracks, found = set(range(len(self.tracks))), set(range(len(detections)))
        for _, i, j in pairs:  # the likeliest pair first
            if i in tracks and j in found:
                tracks.remove(i)
                found.remove(j)
                self._correct(self.tracks[i], detections[j], time_s)
        self.tracks = [t for t in self.tracks if t.hidden_s <= (self.forget_s if t.hits >= self.confirm else 0)]
        for j in sorted(found):
            self.created += 1
            d = detections[j]
            self.tracks.append(Track(self.created, d, time_s, time_s, np.stack([d.position, np.zeros(3)]).astype(float), np.diag([self.noise, 0.25]), 1, time_s))
        self.time_s = time_s
        return [t for t in self.tracks if t.hits >= self.confirm]

    def _expect(self, t: Track, time_s: float) -> None:
        dt = time_s - t.time_s
        step = np.array([[1, dt], [0, 1]])
        t.state = step @ t.state
        t.spread = step @ t.spread @ step.T + self.agility * np.array([[dt**4 / 4, dt**3 / 2], [dt**3 / 2, dt**2]])
        t.time_s = time_s

    def _distance(self, t: Track, d: Detection) -> float:
        return float(np.sum((d.position - t.position) ** 2) / (t.spread[0, 0] + self.noise))

    def _possible(self, t: Track, d: Detection) -> bool:
        return d.colour == t.last.colour and bool(self._distance(t, d) < GATE or np.linalg.norm(d.position - t.position) < NEAR)

    def _unlikely(self, t: Track, d: Detection) -> float:
        """Without the second term, a lost track with a wide spread would win against one that is sure."""
        return self._distance(t, d) + 3 * math.log(t.spread[0, 0] + self.noise)

    def _correct(self, t: Track, d: Detection, time_s: float) -> None:
        gain = t.spread[:, :1] / (t.spread[0, 0] + self.noise)
        t.state = t.state + gain @ (d.position - t.position)[None, :]
        t.spread = t.spread - gain @ t.spread[:1, :]
        t.last, t.seen_s, t.hits = d, time_s, t.hits + 1
