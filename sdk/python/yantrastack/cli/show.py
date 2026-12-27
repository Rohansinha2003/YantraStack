"""Terminal output: tables, colours and human-readable values, or JSON with --json."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterable, Sequence
from typing import Any

as_json = False
_COLOURS = {"red": 31, "green": 32, "yellow": 33, "blue": 34, "grey": 90, "bold": 1}
_STATES = {
    "online": "green", "running": "green", "ok": "green", "completed": "green", "starting": "blue", "queued": "blue", "validating": "blue", "paused": "yellow",
    "warn": "yellow", "warning": "yellow", "cancelled": "yellow", "stopped": "grey", "offline": "grey", "created": "grey", "skip": "grey",
    "lost": "red", "faulted": "red", "failed": "red", "fail": "red", "error": "red", "crashed": "red", "memory_limit": "red",
}


def colour(text: str, name: str, stream: Any = None) -> str:
    if as_json or os.environ.get("NO_COLOR") or not (stream or sys.stdout).isatty():
        return text
    return f"\033[{_COLOURS[name]}m{text}\033[0m"


def state(text: str) -> str:
    return colour(text, _STATES[text]) if text in _STATES else text


def data(value: Any, text: str | None = None) -> None:
    """Print ``value`` as JSON with --json, otherwise ``text``."""
    if as_json or text is None:
        print(json.dumps(value, indent=2, ensure_ascii=False))
    else:
        print(text)


def note(text: str) -> None:
    """A remark for people. Never part of JSON output."""
    if not as_json:
        print(text)


class Progress:
    """One line that keeps changing in a terminal, one line for each stage elsewhere, nothing with --json."""

    def __init__(self) -> None:
        self.last, self.live = "", sys.stdout.isatty() and not as_json

    def __call__(self, fraction: float, stage: str) -> None:
        if self.live:
            print(f"\r{int(fraction * 100):3d}%  {stage:<40}", end="", flush=True)
        elif stage != self.last and not as_json:
            print(f"{int(fraction * 100):3d}%  {stage}", flush=True)
        self.last = stage

    def clear(self) -> None:
        if self.live:
            print("\r" + " " * 50, end="\r")


def _width(text: str) -> int:
    out, skipping = 0, False
    for c in text:
        if c == "\033":
            skipping = True
        elif skipping:
            skipping = c != "m"
        else:
            out += 1
    return out


def table(headers: Sequence[str], rows: Iterable[Sequence[Any]], empty: str = "Nothing to show.") -> str:
    cells = [[("" if c is None else str(c)) for c in row] for row in rows]
    if not cells:
        return empty
    widths = [max(_width(r[i]) for r in [list(headers), *cells]) for i in range(len(headers))]
    lines = [colour("  ".join(h.upper().ljust(w) for h, w in zip(headers, widths, strict=True)).rstrip(), "grey")]
    for row in cells:
        lines.append("  ".join(c + " " * (w - _width(c)) for c, w in zip(row, widths, strict=True)).rstrip())
    return "\n".join(lines)


def size(n: float | None) -> str:
    if n is None:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1000
    return ""


def ago(ms: int | None) -> str:
    if not ms:
        return ""
    s = max(0, int(time.time() - ms / 1000))
    for limit, unit, step in ((60, "s", 1), (3600, "min", 60), (86400, "h", 3600)):
        if s < limit:
            return f"{s // step} {unit} ago"
    return f"{s // 86400} d ago"


def clock(ms: int) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ms / 1000))


def quantity(value: Any) -> str:
    """Show a measured value with its unit, frame and quality."""
    def one(v: Any) -> str:  # nothing was measured: a laser scanner has directions without an echo
        return "–" if v is None else f"{v + 0.0:g}" if isinstance(v, float) else str(v)  # + 0.0 turns -0 into 0
    if isinstance(value, dict) and "value" in value:
        v = value["value"]
        text = one(v) if not isinstance(v, list) else "[" + ", ".join(map(one, v)) + "]" if len(v) <= 12 else "[" + ", ".join(map(one, v[:6])) + f", …], {len(v)} values"
        out = text + ("" if value.get("unit") in (None, "1") else f" {value['unit']}")
        extra = [value["frame"]] if value.get("frame") else []
        if value.get("quality") not in (None, "ok", "simulated"):
            extra.append(value["quality"] + (f", ±{value['uncertainty']:g}" if "uncertainty" in value else ""))
        return out + (f" ({', '.join(extra)})" if extra else "")
    return json.dumps(value) if isinstance(value, dict | list) else str(value)
