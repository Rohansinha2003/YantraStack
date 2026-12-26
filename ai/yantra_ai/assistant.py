"""From a sentence to a reviewed proposal, and from an approval to a report.

    request -> what the camera sees -> interpretation -> steps -> checks -> rehearsal
            -> a person approves -> the runtime runs each step -> the camera checks the outcome

A provider, whether rules or a language model, only takes part in the interpretation. Everything
after it is ordinary code. Nothing moves before a named person has approved, and each step still
passes every check of the runtime.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

import psutil
from yantrastack.client import home_dir
from yantrastack.errors import SafetyRefused, YantraError
from yantrastack.robot import Robot

from .intent import ACTIONS, Choice, Context, Intent, NotUnderstood, check
from .language import interpret, is_stop
from .rehearsal import rehearse
from .scene import Item, Scene, look

Json = dict[str, Any]
KEEP = 200  # proposals on disk
VALID_FOR_S = 300  # an old approval says little about the present scene


class Provider(Protocol):
    """Turns a request into an answer for ``intent.check``. It never talks to a device."""

    name: str

    def interpret(self, text: str, context: Context) -> Any: ...


class Offline:
    name = "offline"

    def interpret(self, text: str, context: Context) -> Intent:
        return interpret(text, context)


@dataclass
class Step:
    action: str
    capability: str
    args: Json
    text: str
    object: str = ""
    place: str = ""
    plan: Json | None = None
    rehearsal: Json | None = None
    task: str | None = None
    state: str = "waiting"  # waiting, running, completed, failed, cancelled, faulted, skipped or unknown
    result: Any = None
    error: Json | None = None
    duration_s: float | None = None
    confirmed: bool | None = None  # what the camera says afterwards; none when it cannot tell


@dataclass
class Proposal:
    id: str
    at: int
    text: str
    device: str
    simulated: bool
    provider: str
    asked_by: str
    state: str = "ready"  # ready, question, answered, impossible, running, completed, failed, rejected or expired
    message: str = ""
    seen: list[Json] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    rehearsed: bool = False
    approved_by: str = ""
    approved_at: int | None = None
    runner: int = 0  # the process that runs it
    finished_at: int | None = None
    report: str = ""

    def to_json(self) -> Json:
        return asdict(self)

    @classmethod
    def from_json(cls, j: Json) -> Proposal:
        return cls(**{**j, "steps": [Step(**s) for s in j["steps"]]})


class Store:
    """Proposals as files in <home>/ai/proposals, so that they work without a database."""

    def __init__(self, home: Path | None = None) -> None:
        self.folder = (home or home_dir()) / "ai" / "proposals"

    def save(self, p: Proposal) -> None:
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        new = self.folder / f".{p.id}.{secrets.token_hex(4)}"
        new.write_text(json.dumps(p.to_json(), ensure_ascii=False))
        os.replace(new, self.folder / f"{p.id}.json")
        for old in sorted(self.folder.glob("*.json"))[:-KEEP]:
            old.unlink(missing_ok=True)

    def load(self, ident: str) -> Proposal:
        path = self.folder / f"{ident}.json"
        if not re.fullmatch(r"p-[0-9a-f]+-[0-9a-f]+", ident) or not path.is_file():
            raise YantraError("UNKNOWN_PROPOSAL", f"There is no proposal {ident[:60]}.")
        p = Proposal.from_json(json.loads(path.read_text()))
        if p.state == "ready" and time.time() * 1000 - p.at > VALID_FOR_S * 1000:
            p.state, p.message = "expired", "This proposal is too old. Ask again."
        if p.state == "running" and not _alive(p):
            p.state, p.message = "failed", "The program that ran this proposal has ended. The remaining steps were not run, and will not be."
            for s in p.steps:
                s.state = {"waiting": "skipped", "running": "unknown"}.get(s.state, s.state)
        return p

    def recent(self, limit: int = 50) -> list[Proposal]:
        return [self.load(f.stem) for f in sorted(self.folder.glob("p-*.json"), reverse=True)[:limit]]


def _alive(p: Proposal) -> bool:
    try:
        return psutil.Process(p.runner).create_time() * 1000 <= (p.approved_at or 0)
    except psutil.Error:
        return False


class Assistant:
    def __init__(self, home: Path | None = None, provider: Provider | None = None) -> None:
        self.store, self.provider = Store(home), provider or Offline()

    # --- Proposing ---

    def propose(self, robot: Robot, text: str, asked_by: str = "") -> Proposal:
        """Never moves the device. The only exception to waiting for approval is a request to stop."""
        p = Proposal(f"p-{int(time.time() * 1000):011x}-{secrets.token_hex(4)}", int(time.time() * 1000), text.strip()[:2000], robot.id, robot.simulated, self.provider.name, asked_by)
        if is_stop(p.text):
            p.state, p.message = "answered", stop(robot)
        else:
            scene = look(robot)
            context = Context.of(robot, scene)
            p.seen = [i.to_json() for i in scene.items]
            try:
                raw = self.provider.interpret(p.text, context)
                intent = check(asdict(raw) if isinstance(raw, Intent) else raw, context)
            except NotUnderstood as exc:
                intent = Intent(question=str(exc))
            if intent.question:
                p.state, p.message = "question", intent.question
            elif not intent.steps:
                p.state, p.message = "answered", intent.answer
            else:
                p.steps, p.message = [step(c, scene, context) for c in intent.steps], intent.answer
                self._examine(robot, p)
        self.store.save(p)
        return p

    @staticmethod
    def _examine(robot: Robot, p: Proposal) -> None:
        """Let the device check the first step, and rehearse all of them where that is possible."""
        first = p.steps[0]
        plan = robot.tasks.create(first.capability, **first.args).plan()
        first.plan = plan.data
        if not plan.valid:
            p.state, p.message = "impossible", plan.reason
            return
        trial = rehearse(robot, [(s.capability, s.args) for s in p.steps])
        p.rehearsed = trial["possible"]
        for s, r in zip(p.steps, trial["steps"], strict=False):
            s.rehearsal = {k: r.get(k) for k in ("ok", "duration_s", "error")}
            s.plan = s.plan or r["plan"]
        if trial["possible"] and not trial["ok"]:
            number = len(trial["steps"])
            p.state, p.message = "impossible", f"Step {number} fails in the rehearsal: {trial['steps'][-1]['error']['message']}"
        elif not trial["possible"]:
            p.message = f"Not rehearsed. {trial['reason']}"

    # --- Deciding and running ---

    def reject(self, ident: str, by: str) -> Proposal:
        p = self._ready(ident)
        p.state, p.message, p.finished_at = "rejected", f"Rejected by {by}.", int(time.time() * 1000)
        self.store.save(p)
        return p

    def approve(self, ident: str, by: str, *, simulation: bool = True) -> Proposal:
        """Record who approved. Running is a separate call, so that it can happen elsewhere."""
        p = self._ready(ident)
        if not by:
            raise SafetyRefused("NOT_APPROVED", "A named person has to approve a proposal.")
        if simulation != p.simulated:
            raise SafetyRefused("HARDWARE_NOT_CONFIRMED", f"{p.device} is {'simulated' if p.simulated else 'physical hardware'}, but the approval says simulation={str(simulation).lower()}.")
        p.approved_by, p.approved_at, p.runner, p.state, p.message = by, int(time.time() * 1000), os.getpid(), "running", ""
        self.store.save(p)
        return p

    def _ready(self, ident: str) -> Proposal:
        p = self.store.load(ident)
        if p.state != "ready":
            raise YantraError("PROPOSAL_NOT_READY", f"This proposal is {p.state}" + (f": {p.message}" if p.message else "."))
        return p

    def run(self, p: Proposal, robot: Robot, on_progress: Callable[[int, float, str], None] | None = None) -> Proposal:
        """Run an approved proposal step by step. The first step that does not succeed ends it."""
        if not p.approved_by or p.state != "running" or robot.id != p.device:
            raise SafetyRefused("NOT_APPROVED", "This proposal has not been approved.")
        ended = False
        for number, s in enumerate(p.steps, 1):
            if ended:
                s.state = "skipped"
                continue
            try:
                self._run_step(p, s, number, robot, on_progress)
            except YantraError as exc:
                s.state, s.error = "failed", exc.to_dict()
            ended = s.state != "completed"
            self.store.save(p)
        p.state = "failed" if ended else "completed"
        p.finished_at = int(time.time() * 1000)
        p.report = report(p)
        self.store.save(p)
        return p

    def _run_step(self, p: Proposal, s: Step, number: int, robot: Robot, on_progress: Callable[[int, float, str], None] | None) -> None:
        task = robot.tasks.create(s.capability, timeout_s=180, **s.args)
        plan = task.plan()
        if not plan.valid:
            s.state, s.error = "failed", plan.issues[0]
            return
        if number == 1 and s.plan and s.plan.get("basis") and plan.basis != s.plan["basis"]:
            raise SafetyRefused("STALE_PLAN", "Something moved after this proposal was made. Ask again.")
        s.state, s.task = "running", task.create()
        self.store.save(p)  # which task belongs to this step is written down before anything moves
        result = task.run(simulation=p.simulated, on_progress=(lambda f, stage: on_progress(number, f, stage)) if on_progress else None)
        s.state, s.result, s.error, s.duration_s = result.state, result.data, result.error, result.duration_s
        if result.ok and s.object and s.place:
            s.confirmed = confirm(robot, s)


def step(c: Choice, scene: Scene, context: Context) -> Step:
    """The command that a choice stands for. Positions come from the camera measurement."""
    action = ACTIONS[c.action]
    if c.action == "pick_and_place":
        item: Item = next(i for i in scene.items if i.number == c.object)
        at = [round(float(v), 4) for v in item.seen.position]
        place = scene.places[str(c.place)]
        return Step(c.action, action.capability, {"pick": {"value": at, "unit": "m", "frame": "world"}, "destination": place.id},
                    f"Pick up the {item.label} {scene.where(item)} at x {at[0]:.3f}, y {at[1]:.3f} m and put it on: {place.label}", item.label, place.id)
    if c.action == "navigate":
        place = scene.places[str(c.place)]
        return Step(c.action, action.capability, {"destination": place.id}, f"Go to: {place.label}", "", place.id)
    return Step(c.action, action.capability, {}, action.meaning[0].upper() + action.meaning[1:])


def confirm(robot: Robot, s: Step) -> bool | None:
    """Look again: is the object where it should be now?"""
    try:
        after = look(robot)
    except (YantraError, ValueError):
        return None
    same = [i for i in after.items if i.label == s.object or i.seen.colour == s.object.split()[0]]
    return any(i.place == s.place for i in same) if same else None


def stop(robot: Robot) -> str:
    active = robot.runtime.call("tasks.list", device=robot.id, active=True)
    for t in active:
        robot.runtime.call("tasks.cancel", task=t["id"], reason="asked to stop")
    said = f"Asked {len(active)} task{'s' if len(active) > 1 else ''} to stop." if active else f"Nothing is running on {robot.id}."
    return f"{said} This is not an emergency stop."


def report(p: Proposal) -> str:
    where = "in simulation" if p.simulated else "on hardware"
    took = sum(s.duration_s or 0 for s in p.steps)
    done = sum(s.state == "completed" for s in p.steps)
    lines = [f"{'Completed' if p.state == 'completed' else 'Stopped early'} {where}: {done} of {len(p.steps)} step{'s' if len(p.steps) > 1 else ''}, {took:.1f} s of movement. Approved by {p.approved_by}."]
    for n, s in enumerate(p.steps, 1):
        line = f"{n}. {s.text}: {s.state}"
        if s.duration_s is not None:
            line += f" in {s.duration_s:.1f} s"
        if s.error:
            line += f". {s.error['message']} [{s.error['code']}]"
        elif s.confirmed is not None:
            line += ". The camera sees it there." if s.confirmed else ". The camera does NOT see it there; please check."
        lines.append(line)
    return "\n".join(lines)
