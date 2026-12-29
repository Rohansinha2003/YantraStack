"""Devices, drivers and tasks. Each call is made at the runtime in the name of the signed-in person."""

from __future__ import annotations

import datetime as dt
import time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from sqlalchemy import select
from yantrastack import conformance
from yantrastack.errors import InvalidArguments, SafetyRefused

from ..models import Device, Node, SensorReading, SystemEvent, now
from ..schemas import (
    Arm,
    Check,
    CheckTask,
    Commissioning,
    DeviceOut,
    Done,
    DriverOut,
    EventPage,
    Lease,
    NewDevice,
    NewTask,
    PlanOut,
    PortOut,
    RunTask,
    Series,
    StartTask,
    SteerTask,
    TaskOut,
    TaskPage,
)
from ..web import Admin, Who
from .common import Shared
from .series import compress

router = APIRouter(prefix="/api/v1")
RESERVED = {"channels", "hz"}


# --- Devices ---

@router.get("/devices", tags=["devices"], response_model=list[DeviceOut])
async def list_devices(who: Who, shared: Shared) -> Any:
    """Every registered device with what it offers and how it is."""
    return await shared.edge.call(who, "devices.list")


@router.post("/devices", tags=["devices"], response_model=DeviceOut, status_code=201)
async def add_device(body: NewDevice, who: Admin, shared: Shared) -> Any:
    """Register a device with a driver. Nothing is connected yet."""
    return await shared.edge.call(who, "devices.add", device=body.id, driver=body.driver, config=body.config, auto_connect=body.auto_connect)


@router.get("/devices/discover", tags=["devices"], response_model=list[PortOut])
async def discover_ports(who: Who, shared: Shared) -> Any:
    """Boards on USB serial ports and cameras that are there now, and the drivers that may fit. Nothing is opened or switched on."""
    return await shared.edge.call(who, "devices.discover")


@router.get("/devices/{device}", tags=["devices"], response_model=DeviceOut)
async def get_device(device: str, who: Who, shared: Shared) -> Any:
    """One device with what it offers and how it is."""
    return await shared.edge.call(who, "devices.get", device=device)


@router.delete("/devices/{device}", tags=["devices"])
async def remove_device(device: str, who: Admin, shared: Shared) -> Done:
    """Forget a device. Its history stays."""
    await shared.edge.call(who, "devices.remove", device=device)
    return Done(done=f"removed {device}")


@router.post("/devices/{device}/connect", tags=["devices"], response_model=DeviceOut)
async def connect_device(device: str, who: Who, shared: Shared) -> Any:
    """Start its driver and connect. Nothing moves."""
    return await shared.edge.call(who, "devices.connect", device=device)


@router.post("/devices/{device}/disconnect", tags=["devices"], response_model=DeviceOut)
async def disconnect_device(device: str, who: Who, shared: Shared) -> Any:
    """Stop what runs on it and end its driver."""
    return await shared.edge.call(who, "devices.disconnect", device=device)


@router.post("/devices/{device}/commission", tags=["devices"], response_model=DeviceOut)
async def commission_device(device: str, body: Commissioning, who: Admin, shared: Shared) -> Any:
    """Record that a person has checked a physical machine. This does not replace a safety assessment."""
    return await shared.edge.call(who, "devices.commission", device=device, record=body.model_dump())


@router.post("/devices/{device}/arm", tags=["devices"])
async def arm_device(device: str, body: Arm, who: Who, shared: Shared) -> Any:
    """Allow a commissioned machine to move for a short time."""
    return await shared.edge.call(who, "devices.arm", device=device, ttl_s=body.ttl_s)


@router.post("/devices/{device}/disarm", tags=["devices"], response_model=DeviceOut)
async def disarm_device(device: str, who: Who, shared: Shared) -> Any:
    """End the permission to move at once, and stop what moves. This is not an emergency stop."""
    return await shared.edge.call(who, "devices.disarm", device=device)


@router.get("/devices/{device}/state", tags=["devices"])
async def read_state(device: str, who: Who, shared: Shared, channels: Annotated[str, Query(description="Separated by commas. Everything when empty.")] = "") -> dict[str, Any]:
    """The present state, measured by the driver now."""
    params = {"channels": channels.split(",")} if channels else {}
    return dict((await shared.edge.call(who, "devices.read", device=device, **params))["channels"])


@router.get("/devices/{device}/query/{name}", tags=["devices"])
async def query_device(device: str, name: str, request: Request, who: Who, shared: Shared) -> Any:
    """Ask for something specific: `scene`, `locations`, `frames`, `camera`, `map`, `recordings`, `digital`... Parameters are given in the address."""
    params: dict[str, Any] = {}
    for key, text in request.query_params.items():
        params[key] = text == "true" if text in ("true", "false") else int(text) if text.lstrip("-").isdigit() and len(text) < 12 else text
    return await shared.edge.call(who, "devices.query", device=device, name=name, params=params)


@router.post("/devices/{device}/lease", tags=["devices"])
async def lease_device(device: str, body: Lease, who: Who, shared: Shared) -> Any:
    """Reserve the device, so that nobody else can move it between your tasks."""
    return await shared.edge.call(who, "resources.lease", resource=f"{device}/motion", ttl_s=body.ttl_s)


@router.delete("/devices/{device}/lease", tags=["devices"])
async def release_device(device: str, who: Who, shared: Shared) -> Any:
    """Give a reservation back before its time is over."""
    return await shared.edge.call(who, "resources.release", resource=f"{device}/motion")


@router.get("/resources", tags=["devices"])
async def list_resources(who: Who, shared: Shared) -> Any:
    """Who owns or has reserved which device."""
    return await shared.edge.call(who, "resources.list")


@router.post("/devices/{device}/diagnose", tags=["devices"], response_model=list[Check])
async def diagnose_device(device: str, who: Who, shared: Shared) -> Any:
    """Read-only checks. Nothing moves."""
    d = await shared.edge.call(who, "devices.get", device=device)
    checks = [{"check": "connection", "result": "ok" if d["link"] == "online" else "fail", "message": f"The device is {d['link']}." + (f" {d['fault']['message']}" if d["fault"] else "")}]
    if d["link"] != "online":
        return checks
    status = d["status"] or {}
    checks.append({"check": "health", "result": {"ok": "ok", "warning": "warn"}.get(status.get("health", ""), "fail"), "message": status.get("message") or f"The driver reports {status.get('health')}."})
    times, values = [], []
    for _ in range(15):
        started = time.perf_counter()
        values.append((await shared.edge.call(who, "devices.read", device=device))["channels"])
        times.append((time.perf_counter() - started) * 1000)
    times.sort()
    checks.append({"check": "response time", "result": "ok" if times[-1] < 100 else "warn", "message": f"15 readings took {times[7]:.1f} ms in the middle and {times[-1]:.1f} ms at most."})
    missing = [name for name, s in values[-1].get("sensors", {}).items() if not isinstance(s.get("value"), (int, float))]
    if "sensors" in values[-1]:
        checks.append({"check": "sensors", "result": "warn" if missing else "ok", "message": f"No value from: {', '.join(missing)}." if missing else f"{len(values[-1]['sensors'])} sensors give values."})
    if status.get("damaged_frames") is not None:
        checks.append({"check": "transmission", "result": "ok" if status["damaged_frames"] < 5 else "warn", "message": f"{status['damaged_frames']} damaged messages since connecting."})
    x = d["descriptor"]
    checks.append({"check": "calibration", "result": "ok" if x["calibration"]["status"] in ("calibrated", "factory", "not-applicable") else "warn", "message": f"Calibration: {x['calibration']['status']}."})
    if d.get("process"):
        checks.append({"check": "driver process", "result": "ok" if d["process"]["memory_bytes"] < 600 << 20 else "warn", "message": f"Uses {d['process']['memory_bytes'] / 1e6:.0f} MB."})
    return checks


@router.get("/devices/{device}/history", tags=["devices"], response_model=EventPage)
def device_history(device: str, who: Who, shared: Shared, before: int | None = None, limit: int = Query(50, ge=1, le=500)) -> Any:
    """Connections, faults and changes of one device."""
    from ..db import page

    with shared.db.session() as s:
        rows, following = page(s, select(SystemEvent).join(Node, Node.id == SystemEvent.node_id).where(Node.local.is_(True), SystemEvent.source == device, SystemEvent.topic.like("device.%")), SystemEvent.id, before, limit)
        return {"items": [{"id": r.id, "at": r.at, "topic": r.topic, "severity": r.severity, "source": r.source, "data": r.data} for r in rows], "next": following}


@router.get("/devices/{device}/readings", tags=["devices"], response_model=list[Series])
def device_readings(device: str, who: Who, shared: Shared, minutes: int = Query(60, ge=1, le=20160), points: int = Query(200, ge=10, le=1000)) -> Any:
    """Stored sensor values. Long periods are summarized as the average, lowest and highest value of each interval."""
    since = now() - dt.timedelta(minutes=minutes)
    with shared.db.session() as s:
        rows = s.execute(select(SensorReading.sensor, SensorReading.unit, SensorReading.quality, SensorReading.at, SensorReading.value).join(Device, Device.id == SensorReading.device_id).join(Node, Node.id == Device.node_id)
                         .where(Device.name == device, Node.local.is_(True), SensorReading.at >= since).order_by(SensorReading.at)).all()
    return compress(rows, points)


# --- Drivers ---

@router.get("/drivers", tags=["drivers"], response_model=list[DriverOut])
async def list_drivers(who: Who, shared: Shared) -> Any:
    """Installed drivers, and why one cannot be used here."""
    return await shared.edge.call(who, "drivers.list")


@router.post("/drivers/rescan", tags=["drivers"], response_model=list[DriverOut])
async def rescan_drivers(who: Admin, shared: Shared) -> Any:
    """Look for new drivers in the driver folders."""
    return await shared.edge.call(who, "drivers.rescan")


@router.post("/drivers/{name}/check", tags=["drivers"], response_model=list[Check])
def check_driver(name: str, who: Admin, shared: Shared) -> Any:
    """Run the conformance suite on a separate copy of the driver. Operations are only run for simulated drivers."""
    from pathlib import Path

    d = shared.edge.shared.call("drivers.get", name=name)
    required = [k for k, spec in d.get("config", {}).items() if spec.get("required")]
    if required:
        raise InvalidArguments("MISSING_PARAM", f"This driver needs settings ({', '.join(required)}). Check it on the command line: yantra drivers test {d['path']} --set {required[0]}=...")
    report = conformance.run(Path(d["path"]), {"speed": 0} if "speed" in d.get("config", {}) else {}, execute=bool(d.get("simulated")))
    return [{"check": c.name, "result": c.result, "message": c.message} for c in report.checks]


# --- Tasks ---

@router.get("/tasks", tags=["tasks"], response_model=TaskPage)
async def list_tasks(who: Who, shared: Shared, device: str = "", state: str = "", owner: str = "", active: bool = False, before: str = "", limit: int = Query(50, ge=1, le=500)) -> Any:
    """Newest first, one page at a time."""
    items = await shared.edge.call(who, "tasks.list", device=device, state=state, owner=owner, active=active, before=before, limit=limit)
    return {"items": items, "next": items[-1]["id"] if len(items) == limit else None}


@router.post("/tasks", tags=["tasks"], response_model=TaskOut, status_code=201)
async def create_task(body: NewTask, who: Who, shared: Shared) -> Any:
    """Create a task without running it. Plan it next, then start it."""
    return await shared.edge.call(who, "tasks.create", device=body.device, capability=body.capability, args=body.args, timeout_ms=int(body.timeout_s * 1000), on_busy=body.on_busy)


@router.post("/tasks/check", tags=["tasks"], response_model=PlanOut)
async def check_task(body: CheckTask, who: Who, shared: Shared) -> Any:
    """Ask the machine whether an operation is possible right now. Nothing moves, and no task is created."""
    return await shared.edge.call(who, "tasks.check", device=body.device, capability=body.capability, args=body.args)


@router.get("/tasks/{task}", tags=["tasks"], response_model=TaskOut)
async def get_task(task: str, who: Who, shared: Shared) -> Any:
    """One task with every change of its state."""
    return await shared.edge.call(who, "tasks.get", task=task)


@router.post("/tasks/{task}/plan", tags=["tasks"], response_model=TaskOut)
async def plan_task(task: str, who: Who, shared: Shared) -> Any:
    """Check the task against the machine and the scene. `plan.valid` tells whether it is possible."""
    return await shared.edge.call(who, "tasks.plan", task=task)


async def _confirm(shared: Any, who: Any, device: str, simulation: bool) -> None:
    d = await shared.edge.call(who, "devices.get", device=device)
    if d["simulated"] != simulation:
        raise SafetyRefused("HARDWARE_NOT_CONFIRMED", f"{device} is {'simulated' if d['simulated'] else 'physical hardware'}, but the request says simulation={str(simulation).lower()}.")


@router.post("/tasks/{task}/start", tags=["tasks"], response_model=TaskOut)
async def start_task(task: str, body: StartTask, who: Who, shared: Shared) -> Any:
    """Start a task that was created. `simulation` has to say what the machine is, and `basis` can insist on the plan that a person saw."""
    t = await shared.edge.call(who, "tasks.get", task=task)
    await _confirm(shared, who, t["device"], body.simulation)
    if body.issued_at is None and not body.simulation:
        raise InvalidArguments("INVALID_REQUEST", "Starting a physical task needs issued_at.")
    return await shared.edge.call(who, "tasks.start", task=task, basis=body.basis, issued_at=body.issued_at or int(time.time() * 1000))


@router.post("/tasks/run", tags=["tasks"], response_model=TaskOut, status_code=201)
async def run_task(body: RunTask, who: Who, shared: Shared) -> Any:
    """Create and start in one step. The task is validated first and refused if it is not possible."""
    await _confirm(shared, who, body.device, body.simulation)
    return await shared.edge.call(who, "tasks.run", device=body.device, capability=body.capability, args=body.args, timeout_ms=int(body.timeout_s * 1000), on_busy=body.on_busy, issued_at=int(time.time() * 1000))


@router.post("/tasks/{task}/steer", tags=["tasks"])
async def steer_task(task: str, body: SteerTask, who: Who, shared: Shared) -> Done:
    """Update what a running task aims for. Repeat it several times a second; the machine stops when the updates stop. The live stream does the same with less effort."""
    await shared.edge.call(who, "tasks.steer", task=task, set_points=body.set_points, issued_at=body.issued_at)
    return Done(done="steered")


@router.post("/tasks/{task}/{action}", tags=["tasks"], response_model=TaskOut)
async def control_task(task: str, action: Literal["cancel", "pause", "resume"], who: Who, shared: Shared) -> Any:
    """Stop, pause or continue a task. Cancelling is a controlled stop, not an emergency stop."""
    return await shared.edge.call(who, f"tasks.{action}", task=task)
