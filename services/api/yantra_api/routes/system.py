"""The service itself: health, settings, history, logs, backups, updates and metrics."""

from __future__ import annotations

import asyncio
import datetime as dt
import ipaddress
import platform
import socket
import tempfile
import time
from pathlib import Path
from typing import Any

import psutil
from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy import select
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from yantrastack import __version__, backup, machine, updates
from yantrastack.cli import service
from yantrastack.errors import ConnectionFailed, YantraError
from yantrastack.paths import is_checkout

from ..access import AccessError
from ..db import page, retention
from ..mirror import host
from ..models import AuditLog, Configuration, Node, SystemEvent, Telemetry, now
from ..schemas import (
    AuditPage,
    BackupOut,
    Check,
    Done,
    EventPage,
    Health,
    NetworkOut,
    Retention,
    Series,
    Setting,
    SettingOut,
    StorageOut,
    SystemOut,
    UpdatesOut,
    UpdateStarted,
)
from ..web import Admin, Who
from .common import Shared
from .series import compress

router = APIRouter(prefix="/api/v1", tags=["system"])
public = APIRouter(tags=["system"])
UNITS = {"cpu_percent": "%", "memory_used_bytes": "B", "memory_total_bytes": "B", "disk_free_bytes": "B", "disk_total_bytes": "B", "network_sent_bytes": "B", "network_received_bytes": "B"}


async def save(request: Request, folder: Path, suffix: str) -> Path:
    """Write an upload to a private file, piece by piece."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=folder, suffix=suffix, delete=False) as f:
        async for chunk in request.stream():
            f.write(chunk)
        path = Path(f.name)
    if path.stat().st_size == 0:
        path.unlink()
        raise YantraError("INVALID_REQUEST", "The file is empty.")
    return path


@public.get("/healthz")
def health(shared: Shared) -> Health:
    """For monitoring. Says nothing about the robots, and needs no sign-in."""
    runtime, database = service.is_running(shared.settings.home), shared.db.healthy()
    return Health(ok=runtime and database, runtime=runtime, database=database)


@router.get("/system", response_model=SystemOut)
async def get_system(who: Who, shared: Shared) -> Any:
    """Versions, the load of this computer, and whether the runtime and the database work."""
    try:
        runtime = await shared.edge.call(who, "system.status")
    except ConnectionFailed:
        runtime = None
    return {"version": __version__, "runtime": runtime, "host": await run_in_threadpool(host, shared.settings.home),
            "platform": {"system": platform.system(), "release": platform.release(), "machine": platform.machine(), "name": platform.node(), "python": platform.python_version()},
            "database": {"engine": shared.db.engine.dialect.name, "behind": shared.mirror.behind}, "studio": shared.settings.studio is not None}


@router.post("/system/start")
async def start_runtime(who: Admin, shared: Shared) -> Done:
    """Start the runtime if it is not running."""
    await run_in_threadpool(service.start, shared.settings.home)
    return Done(done="running")


@router.post("/system/restart")
def restart_runtime(who: Admin, shared: Shared) -> Done:
    """Stop the runtime and start it again. Applications end, machines are disconnected, and nothing that ran is repeated. Refused while a task is running."""
    home = shared.settings.home
    _idle(shared)
    service.stop(home, api=False)
    shared.edge.close()
    service.start(home)
    note(shared, who, "system.restart", "runtime")
    return Done(done="restarted")


def _idle(shared: Any) -> None:
    if service.is_running(shared.settings.home) and shared.edge.shared.call("system.status")["tasks"]["active"]:
        raise YantraError("TASKS_RUNNING", "A task is running or waiting. Finish or cancel it first.")


@router.get("/system/network", response_model=NetworkOut)
def get_network(request: Request, who: Who) -> Any:
    """The network interfaces of this computer, and where this service can be reached."""
    addresses, states, found = psutil.net_if_addrs(), psutil.net_if_stats(), []
    for name, entries in addresses.items():
        usable = [ip for e in entries if e.family in (socket.AF_INET, socket.AF_INET6) and not (ip := ipaddress.ip_address(e.address.split("%")[0])).is_loopback and not ip.is_link_local]
        if usable:
            state = states.get(name)
            found.append({"name": name, "up": bool(state and state.isup), "addresses": [str(ip) for ip in usable], "speed_mbps": (state and state.speed) or None})
    server = request.scope.get("server") or ("127.0.0.1", 0)
    return {"name": platform.node(), "address": str(request.base_url).rstrip("/"), "only_this_computer": server[0] in ("127.0.0.1", "::1"), "interfaces": found}


# What the folders and files of the YantraStack home are for.
PARTS = {"history": ("journal.db", "central.db"), "logs": ("logs", "crash"), "applications": ("apps", "app-data", "console", "registry"), "models": ("models", "firmware", "drivers", "ai"), "backups": ("backups",)}


@router.get("/system/storage", response_model=StorageOut)
def get_storage(who: Who, shared: Shared) -> Any:
    """What takes up space, and for how long records are kept."""
    home, sizes = shared.settings.home, dict.fromkeys([*PARTS, "other"], 0)
    for entry in home.iterdir():
        part = next((p for p, names in PARTS.items() if entry.name.startswith(names)), "other")
        for file in entry.rglob("*") if entry.is_dir() else [entry]:
            try:
                sizes[part] += file.lstat().st_size
            except OSError:
                continue  # it has just been deleted
    disk = psutil.disk_usage(str(home))
    with shared.db.session() as s:
        return {"folder": str(home), "parts": [{"name": n, "bytes": b} for n, b in sizes.items()], "disk_free_bytes": disk.free, "disk_total_bytes": disk.total, "retention_days": retention(s)}


@router.put("/system/storage/retention")
def set_retention(body: Retention, who: Admin, shared: Shared) -> Done:
    """How many days records are kept. Older ones are deleted within an hour."""
    with shared.db.session() as s:
        row = s.scalar(select(Configuration).where(Configuration.scope == "service", Configuration.key == "retention"))
        if row is None:
            s.add(Configuration(scope="service", key="retention", value=body.model_dump(), updated_by=who.actor))
        else:
            row.value, row.updated_at, row.updated_by = body.model_dump(), now(), who.actor
    note(shared, who, "retention.set", "records", body.model_dump())
    return Done(done="saved")


@router.get("/system/doctor", response_model=list[Check])
def run_doctor(who: Who, shared: Shared) -> Any:
    """Checks of the installation, each with a result and a message."""
    return service.doctor(shared.settings.home)


@router.get("/system/report")
def download_report(who: Admin, shared: Shared) -> FileResponse:
    """A ZIP file with logs, settings and device states, without keys and tokens."""
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as f:
        path = Path(f.name)
    service.report(shared.settings.home, path)
    return FileResponse(path, media_type="application/zip", filename=f"yantra-report-{dt.date.today().isoformat()}.zip", background=BackgroundTask(path.unlink))


@router.get("/system/telemetry", response_model=list[Series])
def get_telemetry(who: Who, shared: Shared, minutes: int = Query(60, ge=1, le=20160), points: int = Query(200, ge=10, le=1000)) -> Any:
    """Processor, memory, disk and network of this computer over time."""
    with shared.db.session() as s:
        rows = s.execute(select(Telemetry.metric, Telemetry.at, Telemetry.value).join(Node, Node.id == Telemetry.node_id).where(Node.local.is_(True), Telemetry.at >= now() - dt.timedelta(minutes=minutes)).order_by(Telemetry.at)).all()
    return compress([(name, UNITS.get(name, ""), "", at, value) for name, at, value in rows], points)


# --- Settings ---

@router.get("/settings", response_model=list[SettingOut])
async def list_settings(who: Who, shared: Shared) -> Any:
    """Settings of the runtime with value, default, limits and meaning."""
    return await shared.edge.call(who, "config.list")


@router.put("/settings/{key}")
async def change_setting(key: str, body: Setting, who: Admin, shared: Shared) -> dict[str, Any]:
    """`restart_required` in the list says whether it takes effect at the next start."""
    return dict(await shared.edge.call(who, "config.set", key=key, value=body.value))


@router.get("/preferences")
def get_preferences(who: Who, shared: Shared) -> dict[str, Any]:
    """What Studio remembers for you, such as the theme."""
    with shared.db.session() as s:
        return {c.key: c.value["value"] for c in s.scalars(select(Configuration).where(Configuration.scope == "user", Configuration.scope_id == who.user_id))}


@router.put("/preferences/{key}")
def set_preference(key: str, body: Setting, who: Who, shared: Shared) -> Done:
    """Remember something for you."""
    if len(key) > 100 or len(str(body.value)) > 20_000:
        raise YantraError("INVALID_REQUEST", "This preference is too long.")
    with shared.db.session() as s:
        row = s.scalar(select(Configuration).where(Configuration.scope == "user", Configuration.scope_id == who.user_id, Configuration.key == key))
        if row is None:
            s.add(Configuration(scope="user", scope_id=who.user_id, key=key, value={"value": body.value}, updated_by=who.actor))
        else:
            row.value, row.updated_at = {"value": body.value}, now()
    return Done(done="saved")


# --- History ---

@router.get("/events", response_model=EventPage)
def list_events(who: Who, shared: Shared, topic: str = "", severity: str = "", source: str = "", before: int | None = None, limit: int = Query(50, ge=1, le=500)) -> Any:
    """What happened on this computer. Events of other computers are found under `fleet`."""
    statement = select(SystemEvent).join(Node, Node.id == SystemEvent.node_id).where(Node.local.is_(True))
    if topic:
        statement = statement.where(SystemEvent.topic.like(topic.replace("%", "").replace("*", "%")))
    if severity:
        statement = statement.where(SystemEvent.severity.in_(severity.split(",")))
    if source:
        statement = statement.where(SystemEvent.source == source)
    with shared.db.session() as s:
        rows, following = page(s, statement, SystemEvent.id, before, limit)
        return {"items": [{"id": r.id, "at": r.at, "topic": r.topic, "severity": r.severity, "source": r.source, "data": r.data} for r in rows], "next": following}


@router.get("/audit", response_model=AuditPage)
def list_audit(who: Admin, shared: Shared, actor: str = "", before: int | None = None, limit: int = Query(50, ge=1, le=500)) -> Any:
    """Who did what on this computer: settings, arming, users, installations."""
    statement = select(AuditLog).outerjoin(Node, Node.id == AuditLog.node_id).where(AuditLog.node_id.is_(None) | Node.local.is_(True))
    if actor:
        statement = statement.where(AuditLog.actor == actor)
    with shared.db.session() as s:
        rows, following = page(s, statement, AuditLog.id, before, limit)
        return {"items": [{"id": r.id, "at": r.at, "actor": r.actor, "action": r.action, "target": r.target, "outcome": r.outcome, "details": r.details} for r in rows], "next": following}


@router.get("/logs")
async def read_logs(who: Who, shared: Shared, limit: int = Query(200, ge=1, le=2000), component: str = "", level: str = "") -> list[dict[str, Any]]:
    """The newest lines of the runtime's log."""
    return list(await shared.edge.call(who, "logs.tail", limit=limit, component=component, level=level))


# --- Backups ---

@router.get("/system/backups", response_model=list[BackupOut])
def list_backups(who: Admin, shared: Shared) -> Any:
    """Backups on this computer, newest first."""
    return backup.listing(shared.settings.home)


@router.post("/system/backups", status_code=201, response_model=BackupOut)
def create_backup(who: Admin, shared: Shared) -> Any:
    """Settings, history, applications and their data in one file, without keys and tokens. The runtime may keep running."""
    path = backup.create(shared.settings.home)
    backup.check(path)
    note(shared, who, "backup.create", path.name)
    return next(b for b in backup.listing(shared.settings.home) if b["name"] == path.name)


@router.get("/system/backups/{name}")
def download_backup(name: str, who: Admin, shared: Shared) -> FileResponse:
    """The file itself."""
    return FileResponse(backup.find(shared.settings.home, name), media_type="application/zip", filename=name)


@router.delete("/system/backups/{name}")
def delete_backup(name: str, who: Admin, shared: Shared) -> Done:
    """This cannot be undone."""
    backup.find(shared.settings.home, name).unlink()
    note(shared, who, "backup.delete", name)
    return Done(done=f"deleted {name}")


@router.post("/system/backups/{name}/restore")
def restore_backup(name: str, who: Admin, shared: Shared) -> dict[str, Any]:
    """Stop the runtime, put the backup back, and start again. Refused while a task is running."""
    home = shared.settings.home
    path = backup.find(home, name)
    backup.check(path)
    _idle(shared)
    shared.mirror.stop()
    try:
        service.stop(home, api=False)
        shared.edge.close()
        shared.db.close()
        done = backup.restore(home, path)
    finally:
        shared.db.upgrade()
        shared.access._checked.clear()
        service.start(home)
        shared.mirror.node_id = ""
        shared.mirror.start()
    note(shared, who, "backup.restore", name)
    return done


def note(shared: Any, who: Any, action: str, target: str, details: dict[str, Any] | None = None) -> None:
    with shared.db.session() as s:
        s.add(AuditLog(actor=who.actor, action=action, target=target[:200], outcome="ok", details=details or {}))


# --- Updates ---

@router.get("/system/updates", response_model=UpdatesOut)
def get_updates(who: Who, shared: Shared) -> Any:
    """The installed version, and the one that can be gone back to. Nothing is downloaded."""
    managed = machine.managed()
    out = {"version": __version__, "source_checkout": is_checkout(), "managed": managed, **({} if is_checkout() else updates.state())}
    return {**out, "last": machine.last_update(), "working": machine.requested(shared.settings.home)} if managed else out


@router.post("/system/updates", response_model=UpdateStarted)
async def install_update(request: Request, who: Admin, shared: Shared) -> Any:
    """Upload a signed release (.yup). On a computer that YantraStack manages, it is installed, started and checked at once,
    and undone if it does not work. Otherwise it is used after the next restart."""
    if is_checkout():
        raise AccessError("SOURCE_CHECKOUT", "This installation runs from a source checkout. Update it with git, then: make build")
    path = await save(request, shared.settings.home / "tmp", ".yup")
    try:
        if machine.managed():
            info, _ = await run_in_threadpool(updates.check, path, machine.SETTINGS)  # the updater checks again, as root
            _no_motion(shared)
            await run_in_threadpool(note, shared, who, "updates.install", info["version"])
            await run_in_threadpool(machine.request_update, shared.settings.home, path)
            return {"version": info["version"], "previous": updates.state()["current"], "working": True}
        done = await run_in_threadpool(updates.install, path)
    finally:
        path.unlink(missing_ok=True)
    await run_in_threadpool(note, shared, who, "updates.install", done["version"])
    return {**done, "working": False}


@router.post("/system/updates/rollback", response_model=UpdateStarted)
def roll_back_update(who: Admin, shared: Shared) -> Any:
    """Go back to the release before."""
    if is_checkout():
        raise AccessError("SOURCE_CHECKOUT", "This installation runs from a source checkout. Use git to go back.")
    if machine.managed():
        there = updates.state()["previous"]
        if not there:
            raise updates.UpdateError("NO_OLDER_VERSION", "There is no previous release to go back to.")
        _no_motion(shared)
        note(shared, who, "updates.rollback", there)
        machine.request_update(shared.settings.home, None)
        return {"version": there, "working": True}
    done = updates.rollback()
    note(shared, who, "updates.rollback", str(done))
    return {**done, "working": False}


def _no_motion(shared: Any) -> None:
    if machine.requested(shared.settings.home):
        raise YantraError("BUSY", "An update is being installed already.")
    if why := machine.busy():
        raise YantraError("BUSY", why)


# --- Metrics ---

@router.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics(who: Who, shared: Shared) -> str:
    """Prometheus text format. Give Prometheus an API token with the role viewer."""
    lines: list[str] = []

    def family(name: str, kind: str, text: str, samples: list[tuple[dict[str, Any], float]]) -> None:
        lines.append(f"# HELP {name} {text}\n# TYPE {name} {kind}")
        for labels, value in samples:
            inside = ",".join(f'{k}="{str(v).translate({92: "\\\\", 34: "\\\"", 10: "\\n"})}"' for k, v in labels.items())
            lines.append(f"{name}{{{inside}}} {value}" if inside else f"{name} {value}")
    try:
        status, devices = await asyncio.gather(shared.edge.call(who, "system.status"), shared.edge.call(who, "devices.list"))
    except ConnectionFailed:
        status, devices = None, []
    family("yantra_runtime_up", "gauge", "Whether the runtime answers.", [({}, int(status is not None))])
    if status:
        family("yantra_runtime_uptime_seconds", "gauge", "Time since the runtime started.", [({}, status["uptime_s"])])
        family("yantra_runtime_memory_bytes", "gauge", "Memory used by the runtime.", [({}, status["memory_bytes"])])
        family("yantra_runtime_cpu_seconds_total", "counter", "Processor time used by the runtime.", [({}, status["cpu_seconds"])])
        family("yantra_tasks_active", "gauge", "Tasks that are waiting or running.", [({}, status["tasks"]["active"])])
        family("yantra_apps_running", "gauge", "Running applications.", [({}, status["apps"]["running"])])
        family("yantra_physical_motion_allowed", "gauge", "Whether commissioned machines may be armed.", [({}, int(status["safety"]["physical_motion_allowed"]))])
        family("yantra_device_online", "gauge", "Whether a device is connected.", [({"device": d["id"], "driver": d["driver"], "simulated": str(d["simulated"]).lower()}, int(d["link"] == "online")) for d in devices])
        family("yantra_device_fault", "gauge", "Whether a device was lost or its driver failed. One that somebody disconnected has no fault.", [({"device": d["id"], "driver": d["driver"], "simulated": str(d["simulated"]).lower()}, int(d["fault"] is not None)) for d in devices])
        family("yantra_device_armed", "gauge", "Whether a machine is armed.", [({"device": d["id"]}, int(d["armed_until"] is not None)) for d in devices if not d["simulated"]])
        family("yantra_driver_memory_bytes", "gauge", "Memory used by the driver process of a device.", [({"device": d["id"]}, d["process"]["memory_bytes"]) for d in devices if d.get("process")])
        counts: dict[tuple[str, str], int] = {}
        for t in await shared.edge.call(who, "tasks.list", limit=500):
            if t["finished_at"] and time.time() * 1000 - t["finished_at"] < 3_600_000:
                counts[(t["state"], str(t["simulated"]).lower())] = counts.get((t["state"], str(t["simulated"]).lower()), 0) + 1
        family("yantra_tasks_finished_last_hour", "gauge", "Tasks that ended in the last hour, at most the newest 500.", [({"state": s, "simulated": sim}, n) for (s, sim), n in sorted(counts.items())])
    for name, value in (await run_in_threadpool(host, shared.settings.home)).items():
        family(f"yantra_host_{name}", "gauge", "Measured on this computer.", [({}, value)])
    family("yantra_database_up", "gauge", "Whether the database receives the history.", [({}, int(not shared.mirror.behind))])
    family("yantra_api_requests_total", "counter", "Requests by route.", [({"method": m, "route": r, "status": s}, n) for (m, r, s), n in sorted(shared.metrics.requests.items())])
    family("yantra_api_request_seconds_total", "counter", "Time spent on requests by route.", [({"method": m, "route": r}, round(n, 6)) for (m, r), n in sorted(shared.metrics.seconds.items())])
    family("yantra_api_streams", "gauge", "Open WebSocket connections.", [({}, shared.metrics.streams)])
    return "\n".join(lines) + "\n"
