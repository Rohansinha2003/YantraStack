"""Driver SDK. A driver is a separate program that speaks JSON-RPC on standard input and output.

Subclass :class:`Driver`, mark operations with :func:`capability`, and end the file with
``serve(MyDriver())``. The runtime starts it, checks every command against the declared
parameters, and stops it if it stops answering. A program with several kinds of devices ends with
``serve(choose)``, where ``choose`` gets the configuration and returns the right driver.
"""

from __future__ import annotations

import json
import queue
import sys
import threading
import time
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

Json = dict[str, Any]


class DriverError(Exception):
    """A refusal with a stable code. The device is in a known state."""

    def __init__(self, code: str, message: str, details: Json | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.details = code, message, details or {}


class TaskFailed(DriverError):
    """The operation did not succeed, and the device is in a known state."""


class ConnectionLost(DriverError):
    """Contact with the device was lost, so its state is unknown."""

    def __init__(self, message: str) -> None:
        super().__init__("CONNECTION_LOST", message)


class ControlLost(DriverError):
    """The device still answers but no longer does what it is told: it fell over, or an axis ran away.

    The task ends as faulted, and hardware is disarmed until a person has looked at it.
    """


class Cancelled(Exception):
    """Raised inside an operation once it has been asked to stop."""


@dataclass
class Execution:
    """Handed to a running operation."""

    task: str
    capability: str
    args: Json  # checked against the declared parameters
    basis: str = ""  # what the plan relied on
    cancelled: threading.Event = field(default_factory=threading.Event)  # set when it has to stop
    running: threading.Event = field(default_factory=threading.Event)  # cleared while it is paused
    updates: int = 0  # how many set-points have arrived
    _send: Callable[[str, Json], None] = lambda method, params: None
    _said: tuple[float, str] = (0.0, "")
    _wanted: tuple[float, Json] = (0.0, {})

    def __post_init__(self) -> None:
        self.running.set()

    def progress(self, fraction: float, stage: str = "") -> None:
        """Call as often as you like. It reports each new stage, and otherwise ten times a second."""
        now = time.monotonic()
        if stage == self._said[1] and now - self._said[0] < 0.1:
            return
        self._said = (now, stage)
        self._send("progress", {"task": self.task, "fraction": fraction, "stage": stage})

    def steer(self, set_points: Json, life_s: float) -> None:
        """Called by the kit when new set-points arrive."""
        self._wanted = (time.monotonic() + life_s, set_points)
        self.updates += 1

    def wanted(self) -> Json | None:
        """The newest set-points of an operation that is steered. None once they are too old: bring the device to a stop then."""
        until, set_points = self._wanted
        return set_points if time.monotonic() < until else None

    def check(self) -> None:
        """Call this often. It stops a cancelled operation."""
        if self.cancelled.is_set():
            raise Cancelled

    def sleep(self, seconds: float) -> None:
        """Wait, and stop at once when the operation is cancelled."""
        if self.cancelled.wait(seconds):
            raise Cancelled


def capability(name: str, *, motion: bool, params: Json | None = None, exclusive: Sequence[str] = (), one_of: Sequence[Sequence[str]] = (),
               pausable: bool = False, steering: Json | None = None, steering_timeout_ms: int = 300, description: str = "") -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare an operation. ``motion`` states whether it can move hardware.

    ``steering`` names parameters that the sender keeps updating while the operation runs. The operation
    reads them with ``run.wanted()``, which returns None when no update has come for ``steering_timeout_ms``.
    """

    def mark(fn: Callable[..., Any]) -> Callable[..., Any]:
        fn.__yantra_capability__ = {  # type: ignore[attr-defined]
            "name": name, "description": description or (fn.__doc__ or "").strip(), "physical_motion": motion,
            "exclusive": list(exclusive), "params": params or {}, "one_of": [list(g) for g in one_of], "pausable": pausable,
            **({"steering": {"params": steering, "timeout_ms": steering_timeout_ms}} if steering else {})}
        return fn

    return mark


def value(channel_value: Any, unit: str, frame: str | None = None, **extra: Any) -> Json:
    """A measured or commanded quantity as it appears in device state."""
    out: Json = {"value": channel_value, "unit": unit, **extra}
    if frame:
        out["frame"] = frame
    return out


class Driver:
    """Base class. Override what the device needs; the defaults suit a simple board.

    Three kinds of threads call it. ``validate_command`` and ``query`` may take long and share one
    thread. Each operation has a thread of its own. Everything else must answer at once, because
    the runtime treats a device that is silent for too long as lost.
    """

    device_id = ""
    config: Json

    def initialize(self, device_id: str, config: Json) -> Json:
        """Store the configuration and return the device descriptor. Do not touch hardware yet."""
        self.device_id, self.config = device_id, config
        return self.descriptor()

    def descriptor(self) -> Json:
        """What the device is: ``manufacturer``, ``model``, versions, ``simulated``, ``frames``, ``units``, ``limits`` and ``calibration``. Every driver needs it."""
        raise NotImplementedError

    def connect(self) -> Json | None:
        """Open the device. Return any descriptor fields read from it, such as its firmware version."""
        return None

    def disconnect(self) -> None:
        """Release the device."""

    def discover_capabilities(self) -> list[Json]:
        """The operations of this device. By default all methods that are marked with :func:`capability`."""
        marked = [getattr(getattr(self, n, None), "__yantra_capability__", None) for n in dir(type(self))]
        return sorted((c for c in marked if c), key=lambda c: c["name"])

    def get_status(self) -> Json:
        """Health and connection. The runtime asks for it all the time, also while an operation runs."""
        return {"health": "ok", "connection": "ok"}

    def read_state(self, channels: list[str] | None = None) -> Json:
        """Return ``{"channels": {...}}``. Reading must not change the device."""
        return {"channels": {}}

    def query(self, name: str, params: Json) -> Any:
        """Answer a question about something larger or rarer than the state, such as a picture."""
        raise DriverError("UNKNOWN_QUERY", f"This device has no query called {name}.")

    def validate_command(self, capability: str, args: Json) -> Json:
        """Check a command without acting on it. Return ``{"valid": bool, "issues": [...], "basis": str}``."""
        return {"valid": True, "issues": [], "basis": ""}

    def execute(self, run: Execution) -> Any:
        """Run a marked operation. Return its result, or raise TaskFailed."""
        for n in dir(type(self)):
            fn: Any = getattr(self, n, None)
            if getattr(fn, "__yantra_capability__", {}).get("name") == run.capability:
                return fn(run, **run.args)
        raise DriverError("UNSUPPORTED_CAPABILITY", f"This device cannot do {run.capability}.")

    def cancel(self, run: Execution) -> None:
        """Bring an operation to a controlled stop. By default ``run.check()`` and ``run.sleep()`` end it."""
        run.cancelled.set()

    def pause(self, run: Execution) -> None:
        """Hold an operation that can pause. By default this clears ``run.running``."""
        run.running.clear()

    def resume(self, run: Execution) -> None:
        """Let it go on."""
        run.running.set()

    def shutdown(self) -> None:
        """The runtime ends this driver. Leave the device at rest."""
        self.disconnect()

    # Available to drivers while they run.
    _notify: Callable[[str, Json], None] = staticmethod(lambda method, params: None)

    def emit(self, name: str, data: Any = None, severity: str = "info") -> None:
        """Report an event, such as a pressed button."""
        self._notify("event", {"name": name, "data": data, "severity": severity})

    def report_lost(self, reason: str) -> None:
        """Say that contact with the device has been lost. The runtime ends what runs on it."""
        self._notify("connection", {"state": "lost", "reason": reason})


def refuse(code: str, message: str, **details: Any) -> Json:
    """The answer to a command that cannot be carried out."""
    return {"valid": False, "issues": [{"code": code, "message": message, **details}], "basis": ""}


SLOW = ("validate_command", "query")


class Server:
    def __init__(self, driver: Driver | Callable[[Json], Driver], reader: Any = None, writer: Any = None) -> None:
        self.make = (lambda config: driver) if isinstance(driver, Driver) else driver
        self.reader, self.writer = reader or sys.stdin, writer or sys.stdout
        if writer is None:
            sys.stdout = sys.stderr  # a stray print() must not corrupt the protocol
        self.lock = threading.Lock()
        self.runs: dict[str, Execution] = {}
        self.slow: queue.SimpleQueue[Json] = queue.SimpleQueue()
        self.driver = driver if isinstance(driver, Driver) else Driver()

    def send(self, message: Json) -> None:
        line = json.dumps({"jsonrpc": "2.0", **message}, allow_nan=False)
        with self.lock:
            self.writer.write(line + "\n")
            self.writer.flush()

    def notify(self, method: str, params: Json) -> None:
        try:
            self.send({"method": method, "params": params})
        except (OSError, ValueError):
            pass

    def _work(self, run: Execution) -> None:
        outcome: Json = {"task": run.task}
        lost: str | None = None
        try:
            outcome |= {"outcome": "completed", "result": self.driver.execute(run)}
        except Cancelled:
            outcome |= {"outcome": "cancelled"}
        except ConnectionLost as exc:
            lost = exc.message
            outcome |= {"outcome": "faulted", "error": {"code": exc.code, "message": exc.message}}
        except ControlLost as exc:
            outcome |= {"outcome": "faulted", "error": {"code": exc.code, "message": exc.message, "details": exc.details}}
        except DriverError as exc:
            outcome |= {"outcome": "failed", "error": {"code": exc.code, "message": exc.message, "details": exc.details}}
        except Exception as exc:
            traceback.print_exc()
            outcome |= {"outcome": "faulted", "error": {"code": "DRIVER_BUG", "message": f"The driver failed unexpectedly: {exc}"}}
        self.runs.pop(run.task, None)
        self.notify("done", outcome)
        if lost is not None:
            self.driver.report_lost(lost)

    def handle(self, method: str, params: Json) -> Any:
        d = self.driver
        if method == "initialize":
            if params["protocol"] != 1:
                raise DriverError("PROTOCOL_MISMATCH", "This driver speaks protocol 1.")
            d = self.driver = self.make(params["config"])
            d._notify = self.notify
            return {"descriptor": d.initialize(params["device_id"], params["config"])}
        if method == "connect":
            return {"descriptor": d.connect() or {}}
        if method == "discover_capabilities":
            return {"capabilities": d.discover_capabilities()}
        if method == "get_status":
            return d.get_status()
        if method == "read_state":
            return {"timestamp_ms": int(time.time() * 1000), **d.read_state(params.get("channels"))}
        if method == "query":
            return d.query(params["name"], params.get("params", {}))
        if method == "validate_command":
            return d.validate_command(params["capability"], params["args"])
        if method == "execute":
            run = Execution(params["task"], params["capability"], params["args"], params.get("basis", ""), _send=self.notify)
            self.runs[run.task] = run
            threading.Thread(target=self._work, args=(run,), name=run.task, daemon=True).start()
            return {"accepted": True}
        if method in ("cancel", "pause", "resume"):
            active = self.runs.get(params["task"])
            if active is None:
                raise DriverError("TASK_NOT_ACTIVE", "That task is not running here.")
            getattr(d, method)(active)
            return {}
        if method in ("disconnect", "shutdown"):
            for active in list(self.runs.values()):
                active.cancelled.set()
            getattr(d, method)()
            return {}
        raise DriverError("UNKNOWN_METHOD", f"Unknown method {method}.")

    def answer(self, request: Json) -> None:
        reply: Json = {"id": request.get("id")}
        try:
            reply["result"] = self.handle(request["method"], request.get("params") or {})
        except DriverError as exc:
            reply["error"] = {"code": -32000, "message": exc.message, "data": {"code": exc.code, "details": exc.details}}
        except Exception as exc:
            traceback.print_exc()
            reply["error"] = {"code": -32603, "message": f"The driver failed unexpectedly: {exc}", "data": {"code": "DRIVER_BUG"}}
        self.send(reply)

    def _answer_slow(self) -> None:
        while True:
            try:
                self.answer(self.slow.get())
            except (OSError, ValueError):  # the runtime has closed the connection
                return

    def run(self) -> None:
        threading.Thread(target=self._answer_slow, name="slow-answers", daemon=True).start()
        for line in self.reader:
            request = json.loads(line)
            if request["method"] == "steer":  # nobody waits for an answer, and the next one soon follows
                update = request["params"]
                if active := self.runs.get(update["task"]):
                    active.steer(update["set_points"], update["life_ms"] / 1000)
                continue
            if request["method"] in SLOW:
                self.slow.put(request)
                continue
            self.answer(request)
            if request["method"] == "shutdown":
                return
        self.driver.shutdown()  # the runtime has gone away


def serve(driver: Driver | Callable[[Json], Driver]) -> None:
    """Run the driver until the runtime ends it. The last line of every driver."""
    Server(driver).run()
