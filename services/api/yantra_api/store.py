"""Writes a batch of runtime state into the relational database.

The computer itself and fleet members produce the same batches (see mirror.py and fleet.py), so
there is one place that decides how the journal of a machine becomes rows.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from .models import (
    Application,
    ApplicationInstallation,
    AuditLog,
    Device,
    Driver,
    FirmwareVersion,
    Node,
    Robot,
    SensorReading,
    SimulationSession,
    SystemEvent,
    Task,
    TaskExecution,
    Telemetry,
    now,
)

Json = dict[str, Any]
KINDS = {"HumanoidRobot": "humanoid", "RoboticArm": "arm", "MobileBase": "mobile_base"}  # the first that fits
FINISHED = ("completed", "failed", "cancelled", "faulted")


def moment(ms: int | None) -> dt.datetime | None:
    return None if ms is None else dt.datetime.fromtimestamp(ms / 1000, dt.UTC)


def at(ms: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(ms / 1000, dt.UTC)


def apply(s: Session, node: Node, batch: Json) -> None:
    """Everything in one transaction, given by the caller. Applying the same batch twice changes nothing."""
    node.last_seen_at = now()
    if "status" in batch:
        node.runtime_version = batch["status"]["version"]
    drivers = {d["name"]: _driver(s, d) for d in batch.get("drivers", []) if d.get("version")}
    if "devices" in batch:
        _devices(s, node, batch["devices"], drivers)
    if "apps" in batch:
        _applications(s, node, batch["apps"])
    ids = {name: key for name, key in s.execute(select(Device.name, Device.id).where(Device.node_id == node.id))}
    for t in batch.get("tasks", []):
        _task(s, node, t, ids.get(t["device"]))
    _append(s, node, SystemEvent, batch.get("events", []), "event_cursor", lambda e: {"topic": e["topic"], "severity": e["severity"], "source": e["source"][:200], "data": e["data"]})
    _append(s, node, AuditLog, batch.get("audit", []), "audit_cursor", lambda a: {"actor": a["actor"][:200], "action": a["action"], "target": a["target"][:200], "outcome": a["outcome"], "details": a["details"]})
    if readings := [{"device_id": ids[r["device"]], "sensor": r["sensor"], "value": r["value"], "unit": r["unit"], "quality": r.get("quality", ""), "at": at(r["at"])} for r in batch.get("readings", []) if r["device"] in ids]:
        s.execute(insert(SensorReading), readings)
    if samples := [{"node_id": node.id, "metric": m["metric"], "value": m["value"], "at": at(m["at"])} for m in batch.get("telemetry", [])]:
        s.execute(insert(Telemetry), samples)


def _driver(s: Session, d: Json) -> Driver:
    row = s.scalar(select(Driver).where(Driver.name == d["name"], Driver.version == d["version"]))
    if row is None:
        manifest = {k: v for k, v in d.items() if k not in ("devices", "path", "compatible", "problems")}
        row = Driver(name=d["name"], version=d["version"], publisher=d.get("publisher", ""), simulated=bool(d.get("simulated")), manifest=manifest)
        s.add(row)
        s.flush()
    return row


def firmware_version(s: Session, board: str, version: str, sha256: str | None = None, signed_by: str | None = None) -> FirmwareVersion:
    row = s.scalar(select(FirmwareVersion).where(FirmwareVersion.board == board, FirmwareVersion.version == version))
    if row is None:
        row = FirmwareVersion(board=board, version=version)
        s.add(row)
    if sha256:
        row.sha256, row.signed_by = sha256, signed_by
    s.flush()
    return row


def _devices(s: Session, node: Node, devices: list[Json], drivers: dict[str, Driver]) -> None:
    known = {d.name: d for d in s.scalars(select(Device).where(Device.node_id == node.id))}
    for d in devices:
        row = known.pop(d["id"], None)
        if row is None:
            row = Device(node_id=node.id, name=d["id"], simulated=d["simulated"])
            s.add(row)
        x = d["descriptor"] or {}
        row.removed_at, row.simulated, row.link, row.health = None, d["simulated"], d["link"], (d["status"] or {}).get("health", "") if d["link"] == "online" else ""
        row.last_seen_at = moment(d["last_seen_at"]) or row.last_seen_at
        row.capabilities, row.armed_until = d.get("capabilities", []), moment(d.get("armed_until"))
        if driver := drivers.get(d["driver"]):
            row.driver_id = driver.id
        if x:
            row.manufacturer, row.model, row.hardware_revision, row.serial, row.descriptor = x["manufacturer"], x["model"], x["hardware_revision"], x.get("serial"), x
            if x["firmware_version"] not in ("none", "unknown", ""):
                row.firmware_id = firmware_version(s, x["hardware_revision"], x["firmware_version"]).id
        s.flush()
        kind = next((k for i, k in KINDS.items() if i in d["interfaces"]), None)
        if kind == "mobile_base" and any(c["name"] == "body.stand" for c in d.get("capabilities", [])):  # it stands, so it has legs
            kind = "quadruped"
        if kind and x:
            robot = s.scalar(select(Robot).where(Robot.device_id == row.id)) or Robot(device_id=row.id, kind=kind)
            commissioning = d.get("commissioning") or {}
            robot.kind, robot.frames, robot.limits = kind, x["frames"], x.get("limits", {})
            robot.calibration_status, robot.calibration_revision = x["calibration"]["status"], x["calibration"].get("revision", "")
            robot.commissioned_by, robot.commissioned_at = commissioning.get("approved_by"), moment(commissioning.get("at"))
            s.add(robot)
        if d["simulated"]:
            _simulation(s, row, d)
    for gone in known.values():
        if gone.removed_at is None:
            gone.removed_at, gone.link, gone.health = now(), "offline", ""
            _end_simulation(s, gone)


def _simulation(s: Session, row: Device, d: Json) -> None:
    session = s.scalar(select(SimulationSession).where(SimulationSession.device_id == row.id, SimulationSession.ended_at.is_(None)))
    if d["link"] == "online" and session is None and d["descriptor"]:
        s.add(SimulationSession(device_id=row.id, engine=d["descriptor"]["protocol"][:100], model=d["descriptor"]["model"], settings=d["config"], started_at=now()))
    elif d["link"] in ("offline", "faulted") and session is not None:
        session.ended_at = now()


def _end_simulation(s: Session, row: Device) -> None:
    for session in s.scalars(select(SimulationSession).where(SimulationSession.device_id == row.id, SimulationSession.ended_at.is_(None))):
        session.ended_at = now()


def _applications(s: Session, node: Node, apps: list[Json]) -> None:
    current = {i.application_id: i for i in s.scalars(select(ApplicationInstallation).where(ApplicationInstallation.node_id == node.id, ApplicationInstallation.removed_at.is_(None)))}
    for a in apps:
        m = a["manifest"]
        row = s.scalar(select(Application).where(Application.name == a["name"], Application.version == a["version"]))
        if row is None:
            row = Application(name=a["name"], version=a["version"], title=m.get("title", a["name"]), publisher=m.get("publisher", ""), description=m.get("description", ""), manifest=m, signed_by=m.get("signed_by"))
            s.add(row)
            s.flush()
        installed = current.pop(row.id, None)
        if installed is None:
            installed = ApplicationInstallation(application_id=row.id, node_id=node.id, installed_at=moment(a.get("installed_at")) or now())
            s.add(installed)
        installed.state = a.get("state", "stopped")
    for gone in current.values():
        gone.removed_at = now()


def _task(s: Session, node: Node, t: Json, device_id: int | None) -> None:
    row = s.get(Task, t["id"])
    if row is None:
        row = Task(id=t["id"], node_id=node.id, device_id=device_id, device_name=t["device"], capability=t["capability"], owner=t["owner"], state=t["state"], simulated=t["simulated"],
                   priority=t.get("priority", 0), args=t["args"], created_at=at(t["created_at"]))
        s.add(row)
    elif row.node_id != node.id or (row.finished_at and row.state in FINISHED):
        return  # somebody else's task, or already complete
    row.state, row.finished_at = t["state"], moment(t["finished_at"])
    if t.get("started_at") or t.get("error"):
        run = row.execution
        if run is None:
            run = TaskExecution(task=row, started_at=at(t.get("started_at") or t["created_at"]))
            s.add(run)
        error = t.get("error") or {}
        run.finished_at, run.outcome = moment(t["finished_at"]), t["state"] if t["state"] in FINISHED else None
        run.error_code, run.error_message, run.result = error.get("code"), error.get("message"), t.get("result") if isinstance(t.get("result"), dict) else None
        run.transitions = t.get("transitions", [])


def _append(s: Session, node: Node, model: Any, rows: list[Json], cursor: str, convert: Any) -> None:
    """Rows of a numbered log. The cursor on the node makes repeats harmless."""
    after = getattr(node, cursor)
    fresh = sorted((r for r in rows if r["id"] > after), key=lambda r: r["id"])
    if fresh:
        s.execute(insert(model), [{"node_id": node.id, "source_id": r["id"], "at": at(r["at"]), **convert(r)} for r in fresh])
        setattr(node, cursor, fresh[-1]["id"])
