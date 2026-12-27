"""Physical quantities. The runtime never converts units, so conversions are explicit and happen here."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .errors import InvalidArguments

# unit -> (dimension, factor to the base unit)
_UNITS: dict[str, tuple[str, float]] = {
    "m": ("length", 1.0), "cm": ("length", 0.01), "mm": ("length", 0.001),
    "rad": ("angle", 1.0), "deg": ("angle", math.pi / 180),
    "m/s": ("speed", 1.0), "mm/s": ("speed", 0.001),
    "rad/s": ("turn rate", 1.0), "deg/s": ("turn rate", math.pi / 180),
    "s": ("time", 1.0), "ms": ("time", 0.001),
}


@dataclass(frozen=True)
class Quantity:
    """A value with its unit, and for positions the frame in which it is measured."""

    value: float | tuple[float, ...]
    unit: str  # such as m, rad or m/s
    frame: str | None = None  # such as world or map

    def to(self, unit: str) -> Quantity:
        """Convert explicitly, for example ``millimetres([300, 0, 20], "world").to("m")``."""
        if unit == self.unit:
            return self
        here, there = _UNITS.get(self.unit), _UNITS.get(unit)
        if here is None or there is None or here[0] != there[0]:
            raise InvalidArguments("UNIT_MISMATCH", f"Cannot convert {self.unit} to {unit}.")
        # Multiply before dividing so that whole millimetres stay exact where possible.
        def convert(v: float) -> float:
            return round(v * here[1] / there[1], 12)
        value = tuple(map(convert, self.value)) if isinstance(self.value, tuple) else convert(self.value)
        return Quantity(value, unit, self.frame)

    def to_json(self) -> dict[str, Any]:
        """As it is sent and stored."""
        out: dict[str, Any] = {"value": list(self.value) if isinstance(self.value, tuple) else self.value, "unit": self.unit}
        if self.frame is not None:
            out["frame"] = self.frame
        return out


def _make(value: float | Sequence[float], unit: str, frame: str | None) -> Quantity:
    return Quantity(float(value) if isinstance(value, int | float) else tuple(float(v) for v in value), unit, frame)


def metres(value: float | Sequence[float], frame: str | None = None) -> Quantity:
    return _make(value, "m", frame)


def millimetres(value: float | Sequence[float], frame: str | None = None) -> Quantity:
    return _make(value, "mm", frame)


def radians(value: float | Sequence[float]) -> Quantity:
    return _make(value, "rad", None)


def degrees(value: float | Sequence[float]) -> Quantity:
    return _make(value, "deg", None)


def to_json(value: Any) -> Any:
    if isinstance(value, Quantity):
        return value.to_json()
    if isinstance(value, dict):
        return {k: to_json(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [to_json(v) for v in value]
    return value
