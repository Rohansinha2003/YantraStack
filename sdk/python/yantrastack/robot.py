"""The robot-independent application API."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .client import Json, Runtime, Subscription
from .errors import InvalidArguments, SafetyRefused, from_code

FINISHED = {"completed", "failed", "cancelled", "faulted"}


@dataclass(frozen=True)
class Plan:
    """What the device intends to do. ``basis`` identifies the scene and calibration it relies on."""

    valid: bool  # whether the device can do it as things are now
    issues: list[Json] = field(default_factory=list)  # code and message of each problem
    duration_s: float | None = None  # how long it should take, if the device can tell
    basis: str = ""  # a start with this plan is refused if the scene has changed since
    data: Json = field(default_factory=dict)  # everything the device answered, such as the path

    @property
    def reason(self) -> str:
        """All problems in one sentence, or an empty text."""
        return "; ".join(i["message"] for i in self.issues)


@dataclass(frozen=True)
class Result:
    """How a task ended."""

    task_id: str
    state: str  # completed, failed, cancelled or faulted
    simulated: bool  # whether it happened in a simulation
    data: Any = None  # what the operation returned
    error: Json | None = None  # code, message and details if it did not complete
    duration_s: float | None = None  # from start to end

    @property
    def ok(self) -> bool:
        """Whether it completed."""
        return self.state == "completed"

    def raise_for_state(self) -> Result:
        """Raise the error of a task that did not complete. Otherwise return this result."""
        if not self.ok:
            error = self.error or {"code": self.state.upper(), "message": f"The task was {self.state}."}
            raise from_code(error["code"], error["message"], error.get("details"))
        return self

    def __str__(self) -> str:
        where = "simulation" if self.simulated else "hardware"
        took = f" in {self.duration_s:.1f} s" if self.duration_s is not None else ""
        why = f": {self.error['message']} [{self.error['code']}]" if self.error else ""
        return f"{self.state} ({where}){took}{why}"

    @classmethod
    def from_json(cls, task: Json) -> Result:
        """From a task as the runtime describes it."""
        started, finished = task.get("started_at"), task.get("finished_at")
        return cls(task["id"], task["state"], task["simulated"], task.get("result"), task.get("error"),
                   (finished - started) / 1000 if started and finished else None)


class Task:
    """One operation on one robot. Nothing is sent until it is planned or run."""

    def __init__(self, robot: Robot, capability: str, args: Json, *, timeout_s: float = 60, priority: int = 0, on_busy: str = "queue", while_connected: bool = False) -> None:
        self.robot, self.capability, self.args = robot, capability, args
        self.timeout_s, self.priority, self.on_busy, self.while_connected = timeout_s, priority, on_busy, while_connected
        self.id: str | None = None
        self._plan: Plan | None = None

    def create(self) -> str:
        """Enter this task in the runtime without starting it, and return its number. ``start`` and ``run`` do this by themselves."""
        if self.id is None:
            created = self.robot.runtime.call(
                "tasks.create", device=self.robot.id, capability=self.capability, args=self.args,
                timeout_ms=int(self.timeout_s * 1000), priority=self.priority, on_busy=self.on_busy, while_connected=self.while_connected)
            self.id = created["id"]
        assert self.id is not None
        return self.id

    def plan(self) -> Plan:
        """Ask the device to check this task without moving anything. A task that was only planned leaves no trace."""
        plan = self.robot.runtime.call("tasks.check", device=self.robot.id, capability=self.capability, args=self.args)
        self._plan = Plan(plan.get("valid", False), plan.get("issues", []), plan.get("duration_s"), plan.get("basis", ""), plan)
        return self._plan

    def start(self, *, simulation: bool = True) -> Task:
        """Start without waiting. Hardware must be confirmed with ``simulation=False``."""
        if simulation and not self.robot.simulated:
            raise SafetyRefused("HARDWARE_NOT_CONFIRMED", f"{self.robot.id} is physical hardware. Pass simulation=False to run on it.")
        if not simulation and self.robot.simulated:
            raise SafetyRefused("HARDWARE_NOT_CONFIRMED", f"{self.robot.id} is simulated, but simulation=False was requested.")
        self.robot.runtime.call("tasks.start", task=self.create(), basis=self._plan.basis if self._plan else "", issued_at=int(time.time() * 1000))
        return self

    def run(self, *, simulation: bool = True, on_progress: Callable[[float, str], None] | None = None) -> Result:
        """Start and wait for the end. Refusals raise; a run that fails is returned as a Result."""
        task_id = self.create()
        listener: Subscription | None = None
        if on_progress is not None:
            def report(event: Json) -> None:
                if event["data"].get("task") == task_id:
                    on_progress(event["data"]["progress"], event["data"]["stage"])
            listener = self.robot.runtime.on("task.progress", report)
        try:
            self.start(simulation=simulation)
            return self.wait()
        finally:
            if listener:
                listener.close()

    async def arun(self, *, simulation: bool = True) -> Result:
        """``run`` for asyncio."""
        return await asyncio.to_thread(self.run, simulation=simulation)

    def wait(self, timeout_s: float | None = None) -> Result:
        """Wait for the end of a task that was started. After ``timeout_s`` it raises TimeoutError, and the task goes on."""
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        while True:
            left = 30.0 if deadline is None else max(0.001, min(30.0, deadline - time.monotonic()))
            task = self.robot.runtime.call("tasks.wait", _timeout=left + 10, task=self.create(), timeout_ms=int(left * 1000) or 1)
            if task["state"] in FINISHED:
                self.id, self._plan = None, None  # the next run is a new task; it never resumes this one
                return Result.from_json(task)
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(f"Task {task['id']} is still {task['state']}.")

    def steer(self, **set_points: Any) -> None:
        """Update what a running task aims for, for example ``task.steer(speed=Quantity(0.3, "m/s"), turn_rate=Quantity(0, "rad/s"))``.

        Only for capabilities that declare ``steering``. Repeat it several times a second, even when nothing changes:
        the device stops as soon as the updates stop.
        """
        if self.id is None:
            raise InvalidArguments("TASK_NOT_ACTIVE", "Only a running task can be steered. Start it first.")
        self.robot.runtime.call("tasks.steer", task=self.id, set_points=set_points, issued_at=int(time.time() * 1000))

    def status(self) -> Json:
        """The task as the runtime sees it: state, stage, progress, and every change of its state."""
        return self.robot.runtime.call("tasks.get", task=self.create())

    def cancel(self) -> None:
        """Ask for a controlled stop and return at once; ``wait`` tells when it is over. This is not an emergency stop."""
        self.robot.runtime.call("tasks.cancel", task=self.create())

    def pause(self) -> None:
        """Hold the task, if the operation can pause."""
        self.robot.runtime.call("tasks.pause", task=self.create())

    def resume(self) -> None:
        """Let a paused task go on."""
        self.robot.runtime.call("tasks.resume", task=self.create())


class Tasks:
    """Builds tasks from the robot's capabilities: ``arm.pick_and_place`` is ``tasks.pick_and_place``."""

    def __init__(self, robot: Robot) -> None:
        self._robot = robot

    def create(self, capability: str, *, timeout_s: float = 60, priority: int = 0, on_busy: str = "queue", while_connected: bool = False, **args: Any) -> Task:
        """With ``while_connected``, the task is cancelled when this program ends or its connection breaks."""
        return Task(self._robot, capability, args, timeout_s=timeout_s, priority=priority, on_busy=on_busy, while_connected=while_connected)

    def __getattr__(self, action: str) -> Callable[..., Task]:
        if action.startswith("_"):
            raise AttributeError(action)
        names = [n for n in self._robot.capabilities() if n.split(".", 1)[1].replace(".", "_") == action]
        if len(names) != 1:
            problem = f"offers several: {', '.join(names)}" if names else f"cannot do {action}. It offers: {', '.join(self._robot.capabilities()) or 'nothing'}"
            raise InvalidArguments("UNSUPPORTED_CAPABILITY", f"{self._robot.id} {problem}.")
        return lambda **kwargs: self.create(names[0], **kwargs)


class Robot:
    """Any device: an arm, a mobile base, or a board with one sensor."""

    def __init__(self, runtime: Runtime, info: Json) -> None:
        self.runtime, self._info = runtime, info
        self.id: str = info["id"]
        self.tasks = Tasks(self)

    @classmethod
    def connect(cls, device: str, runtime: Runtime | None = None) -> Robot:
        """A registered device by its name. Connects it first if necessary."""
        runtime = runtime or Runtime()
        info = runtime.call("devices.get", device=device)
        if info["link"] != "online" and runtime.session["role"] != "app":
            info = runtime.call("devices.connect", _timeout=90, device=device)
        return cls(runtime, info)

    @staticmethod
    def discover(runtime: Runtime | None = None) -> list[Json]:
        """Registered devices, and boards and cameras that are not in use yet."""
        runtime = runtime or Runtime()
        devices = [{"id": d["id"], "driver": d["driver"], "link": d["link"], "simulated": d["simulated"]} for d in runtime.call("devices.list")]
        return devices + [{"id": None, **p} for p in runtime.call("devices.discover") if not p["device"]]

    @property
    def simulated(self) -> bool:
        """Whether it is a simulation and not hardware."""
        return bool(self._info["simulated"])

    @property
    def info(self) -> Json:
        """What the device says about itself: vendor, model, versions, calibration and frames."""
        return self._info["descriptor"]

    @property
    def interfaces(self) -> list[str]:
        """What kind of device this is, such as RoboticArm, Camera or Battery."""
        return list(self._info["interfaces"])

    @property
    def driver(self) -> str:
        """The name of its driver."""
        return str(self._info["driver"])

    @property
    def config(self) -> Json:
        """The settings with which it was registered."""
        return dict(self._info["config"])

    def refresh(self) -> Json:
        """Fetch the newest description of the device."""
        self._info = self.runtime.call("devices.get", device=self.id)
        return self._info

    def status(self) -> Json:
        """Connection, health, fault, and until when it is armed."""
        d = self.refresh()
        return {"id": d["id"], "link": d["link"], "simulated": d["simulated"], "health": d["status"].get("health", "unknown"),
                "fault": d["fault"], "armed_until": d["armed_until"], "status": d["status"]}

    def capabilities(self) -> list[str]:
        """The names of the operations it offers."""
        return [c["name"] for c in self._info["capabilities"]]

    def describe(self, capability: str) -> Json:
        """One operation with its parameters, units and limits."""
        for c in self._info["capabilities"]:
            if c["name"] == capability:
                return c
        raise InvalidArguments("UNSUPPORTED_CAPABILITY", f"{self.id} cannot do {capability}.")

    def read(self, *channels: str) -> Json:
        """Current state, for example ``robot.read("sensors")``."""
        return self.runtime.call("devices.read", device=self.id, channels=list(channels) or None)["channels"]

    def query(self, what: str, /, **params: Any) -> Any:
        """Something larger or rarer than the state, for example ``robot.query("camera")`` or ``robot.query("locations")``."""
        return self.runtime.call("devices.query", device=self.id, name=what, params=params)

    def subscribe(self, listener: Callable[[Json], None], hz: float = 5) -> Subscription:
        """Call ``listener`` with the current state, up to ``hz`` times a second."""
        return self.runtime.watch(self.id, lambda m: listener(m["state"]["channels"]), hz)

    def lease(self, ttl_s: int = 60, resource: str = "motion") -> None:
        """Keep other applications off this robot between tasks."""
        self.runtime.call("resources.lease", resource=f"{self.id}/{resource}", ttl_s=ttl_s)

    def release(self, resource: str = "motion") -> None:
        """Give it back before the time of the lease is over."""
        self.runtime.call("resources.release", resource=f"{self.id}/{resource}")

    def __repr__(self) -> str:
        return f"Robot({self.id!r}, {'simulated' if self.simulated else 'hardware'})"
