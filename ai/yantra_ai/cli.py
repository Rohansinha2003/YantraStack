"""The commands ``yantra ask``, ``yantra see`` and ``yantra models``."""

from __future__ import annotations

import getpass
import signal
import sys
from pathlib import Path
from typing import Any

import cv2
from yantrastack import packaging
from yantrastack.cli import show
from yantrastack.client import Runtime
from yantrastack.errors import YantraError
from yantrastack.robot import Robot

from .assistant import Assistant, Proposal, stop
from .classify import classify
from .models import Registry, pack
from .providers import create
from .vision import detect, grab


def describe(p: Proposal) -> str:
    if p.state in ("question", "answered"):
        return p.message
    lines = [f"Proposal {p.id} for {p.device} ({'simulation' if p.simulated else 'HARDWARE'}), understood by: {p.provider}"]
    for n, s in enumerate(p.steps, 1):
        lines.append(f"  {n}. {s.text}")
        if s.rehearsal:
            lines.append("     " + (f"rehearsed: succeeds in {s.rehearsal['duration_s']:.1f} s" if s.rehearsal["ok"] else f"rehearsed: fails. {s.rehearsal['error']['message']}"))
        elif s.plan and s.plan.get("duration_s"):
            lines.append(f"     checked by the device: about {s.plan['duration_s']:.1f} s")
    if p.message:
        lines.append(show.colour(p.message, "red" if p.state == "impossible" else "yellow"))
    return "\n".join(lines)


def ask(runtime: Runtime, a: Any) -> None:
    robot = Robot.connect(a.device, runtime)
    who = getpass.getuser()
    assistant = Assistant(provider=create(a.provider, share_picture=a.share_picture))
    p = assistant.propose(robot, a.text, who)
    if p.state != "ready":
        show.data(p.to_json(), describe(p))
        if p.state in ("impossible", "question"):
            raise SystemExit(1)
        return
    show.note(describe(p))
    if not a.yes and (show.as_json or not sys.stdin.isatty()):
        show.data(p.to_json(), "Nothing has moved. To approve and run it, add --yes.")
        return
    if not a.yes and input(f"Run this {'in simulation' if p.simulated else 'ON HARDWARE'}? [y/N] ").strip().lower() not in ("y", "yes"):
        assistant.reject(p.id, who)
        show.note("Rejected. Nothing has moved.")
        return
    p = assistant.approve(p.id, who, simulation=not a.hardware)
    progress = show.Progress()
    before = signal.signal(signal.SIGINT, lambda *_: show.note("\n" + stop(robot)))  # Ctrl-C stops the machine, not just this window
    try:
        p = assistant.run(p, robot, lambda n, f, stage: progress(f, f"Step {n}: {stage}"))
    finally:
        signal.signal(signal.SIGINT, before)
        progress.clear()
    show.data(p.to_json(), p.report)
    if p.state != "completed":
        raise SystemExit(4)


def see(runtime: Runtime, a: Any) -> None:
    robot = Robot.connect(a.device, runtime)
    frame = grab(robot, a.camera)
    found = detect(frame) if frame.depth is not None else []
    second = classify(Registry().load(a.model), frame.bgr, found) if a.model else [None] * len(found)
    out, rows = [], []
    for d, extra in zip(found, second, strict=True):
        out.append({**d.to_json(), **({"model_says": extra[0], "model_score": round(extra[1], 3)} if extra else {})})
        x, y, z = d.position
        rows.append([d.label, f"{x:.3f}, {y:.3f}, {z:.3f} m", " x ".join(f"{v * 1000:.0f}" for v in d.size) + " mm", f"{d.confidence:.2f}", *([f"{extra[0]} ({extra[1]:.2f})"] if extra else [])])
    if a.save:
        picture = frame.bgr.copy()
        for d in found:
            x0, y0, w, h = d.box
            cv2.rectangle(picture, (x0 - 2, y0 - 2), (x0 + w + 2, y0 + h + 2), (255, 255, 255), 1)
            cv2.putText(picture, d.label, (x0, max(12, y0 - 7)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
        if not cv2.imwrite(a.save, picture):
            raise YantraError("INVALID_REQUEST", f"{a.save} cannot be written. Use a name that ends in .png or .jpg.")
    title = f"{len(found)} object{'' if len(found) == 1 else 's'} in the {'simulated ' if frame.simulated else ''}picture of {frame.camera}"
    if frame.depth is None:
        title = "This camera measures no distance, so nothing can be located in its pictures." + (f" The picture is in {a.save}." if a.save else " Save the picture with --save FILE.")
    show.data({"device": robot.id, "camera": frame.camera, "depth": frame.depth is not None, "simulated": frame.simulated, "objects": out},
              title + ("\n" + show.table(["OBJECT", "CENTRE", "SIZE", "FIT", *(["MODEL SAYS"] if a.model else [])], rows) if rows else ""))


def models(a: Any) -> None:
    registry = Registry()
    if a.action in (None, "list"):
        entries = registry.list()
        show.data([e.to_json() for e in entries], show.table(["MODEL", "VERSION", "TASK", "FROM", "TRAINED ON"], [[e.name, e.version, e.about["task"], e.source, "simulation only" if e.about["training"]["simulated"] else "real data"] for e in entries]))
    elif a.action == "show":
        entry = registry.get(a.model)
        card = entry.folder / "MODEL_CARD.md"
        show.data(entry.to_json(), card.read_text().rstrip() if card.is_file() else f"{entry.about['title']} {entry.version}")
    elif a.action == "benchmark":
        r = registry.load(a.model, device=a.processor).benchmark(a.runs)
        show.data(r, f"{r['median_ms']:.2f} ms for one picture (median of {r['runs']}; 95 % within {r['p95_ms']:.2f} ms), {r['provider']}. Loading and the first picture took {r['first_ms']:.0f} ms.")
    elif a.action == "package":
        path = pack(Path(a.path), Path(a.output) if a.output else None, packaging.load_key(a.key))
        show.data({"package": str(path)}, f"Built and signed {path}")
    elif a.action == "add":
        entry = registry.add(Path(a.path), allow_unsigned=a.allow_unsigned)
        show.data(entry.to_json(), f"Added {entry.name} {entry.version}.")
    else:
        registry.remove(a.model, a.version)
        show.data({"removed": a.model, "version": a.version}, f"Removed {a.model} {a.version}.")
