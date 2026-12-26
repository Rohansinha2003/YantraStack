"""Summaries of measurements over time."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from typing import Any

Row = tuple[str, str, str, dt.datetime, float]  # name, unit, quality, time, value


def compress(rows: Iterable[Row], points: int) -> list[dict[str, Any]]:
    """At most ``points`` intervals per series. Each keeps its extremes, so a short spike stays visible."""
    series: dict[tuple[str, str], list[Row]] = {}
    for row in rows:
        series.setdefault((row[0], row[1]), []).append(row)
    return [{"name": name, "unit": unit, "quality": values[-1][2], "points": _intervals(values, points)} for (name, unit), values in sorted(series.items())]


def _intervals(rows: Sequence[Row], points: int) -> list[dict[str, Any]]:
    if len(rows) <= points:
        return [{"at": r[3], "value": r[4], "low": r[4], "high": r[4]} for r in rows]
    first, span = rows[0][3], (rows[-1][3] - rows[0][3]).total_seconds() or 1.0
    groups: dict[int, list[Row]] = {}
    for r in rows:
        groups.setdefault(min(points - 1, int((r[3] - first).total_seconds() / span * points)), []).append(r)
    out = []
    for group in groups.values():
        values = [r[4] for r in group]
        out.append({"at": group[len(group) // 2][3], "value": round(sum(values) / len(values), 6), "low": min(values), "high": max(values)})
    return out
