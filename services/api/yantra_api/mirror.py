"""Copies the runtime's journal into the database, and samples sensors and the computer itself.

Nothing is lost when the database is away: events, audit records and tasks are read again from the
journal, starting after the last one that was stored. Sensor samples are kept in a bounded buffer.
"""

from __future__ import annotations

import logging
import platform
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import psutil
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from yantrastack.client import Runtime
from yantrastack.errors import YantraError

from .access import Access
from .db import Database, apply_retention
from .edge import Edge
from .models import Node, Organization
from .store import FINISHED, apply

log = logging.getLogger("yantra.mirror")
Json = dict[str, Any]
PAGE = 500


class Processor:
    """Load of all processors. It is the difference between two moments, so everybody who asks shares one meter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._times, self._at, self._percent = psutil.cpu_times(), time.monotonic(), 0.0

    def percent(self) -> float:
        with self._lock:
            now = time.monotonic()
            if now - self._at < 0.5:
                return self._percent
            old, new = self._times, psutil.cpu_times()
            spent = {name: max(0.0, getattr(new, name) - getattr(old, name)) for name in new._fields if name not in ("guest", "guest_nice")}  # already part of user and nice
            total = sum(spent.values())
            if total > 0:
                self._percent = round(100 * (1 - (spent["idle"] + spent.get("iowait", 0.0)) / total), 1)
            self._times, self._at = new, now
            return self._percent


processor = Processor()


def host(home: Path) -> Json:
    """Measurements of this computer. Traffic of the computer with itself is not network traffic."""
    memory, disk = psutil.virtual_memory(), psutil.disk_usage(str(home))
    network = [n for name, n in psutil.net_io_counters(pernic=True).items() if not re.fullmatch(r"lo\d*", name)]
    return {"cpu_percent": processor.percent(), "memory_used_bytes": memory.total - memory.available, "memory_total_bytes": memory.total, "disk_free_bytes": disk.free, "disk_total_bytes": disk.total,
            "network_sent_bytes": sum(n.bytes_sent for n in network), "network_received_bytes": sum(n.bytes_recv for n in network)}


class Collector:
    """Builds batches from a runtime: everything new since the last call."""

    def __init__(self, runtime: Runtime, event_cursor: int, audit_cursor: int) -> None:
        self.runtime, self.event_cursor, self.audit_cursor = runtime, event_cursor, audit_cursor
        self.open_tasks: set[str] = set()
        self.first = True

    def _after(self, method: str, cursor: int) -> list[Json]:
        out: list[Json] = []
        before: Json = {}
        while rows := self.runtime.call(method, limit=PAGE, **before):
            fresh = [r for r in rows if r["id"] > cursor]
            out += fresh
            if len(fresh) < len(rows) or len(out) >= 20 * PAGE:
                break
            before = {"before": rows[-1]["id"]}
        return out

    def collect(self) -> Json:
        r = self.runtime
        events = self._after("events.recent", self.event_cursor)
        touched = {e["data"].get("task") for e in events if e["topic"].startswith("task.")} | self.open_tasks
        if self.first:
            touched |= {t["id"] for t in r.call("tasks.list", limit=PAGE)}
        tasks = []
        for task in sorted(t for t in touched if t):
            try:
                tasks.append(r.call("tasks.get", task=task))
            except YantraError:  # deleted by the runtime's own retention
                continue
        batch = {"status": r.call("system.status"), "devices": r.call("devices.list"), "drivers": [d for d in r.call("drivers.list") if d["compatible"]], "apps": r.call("apps.list"),
                 "tasks": tasks, "events": events, "audit": self._after("audit.list", self.audit_cursor)}
        return batch

    def stored(self, batch: Json) -> None:
        """The batch is safe. Only now move on."""
        self.first = False
        self.event_cursor = max([self.event_cursor, *(e["id"] for e in batch["events"])])
        self.audit_cursor = max([self.audit_cursor, *(a["id"] for a in batch["audit"])])
        self.open_tasks = {t["id"] for t in batch["tasks"] if t["state"] not in FINISHED}


class Mirror:
    def __init__(self, db: Database, edge: Edge, access: Access, *, every: float = 2.0, sample_every: float = 5.0) -> None:
        self.db, self.edge, self.access, self.every, self.sample_every = db, edge, access, every, sample_every
        self.samples: deque[Json] = deque(maxlen=20000)
        self.telemetry: deque[Json] = deque(maxlen=5000)
        self.behind = ""  # why the database is not up to date, for people to read
        self.node_id = ""
        self._stop, self._wake = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="yantra-mirror", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(10)

    def nudge(self) -> None:
        self._wake.set()

    def _node(self) -> tuple[str, int, int]:
        with self.db.session() as s:
            node = s.scalar(select(Node).where(Node.local.is_(True)))
            if node is None:
                organization: Organization = self.access.organization(s)
                node = Node(organization_id=organization.id, name=platform.node() or "this computer", local=True, platform=f"{platform.system()} {platform.machine()}")
                s.add(node)
                s.flush()
            return node.id, node.event_cursor, node.audit_cursor

    def _run(self) -> None:
        runtime: Runtime | None = None
        collector: Collector | None = None
        next_sample = next_cleaning = 0.0
        while not self._stop.is_set():
            try:
                if not self.node_id:
                    self.node_id = self._node()[0]
                if runtime is None or runtime.closed:
                    runtime = self.edge.open()
                    collector = Collector(runtime, *self._node()[1:])
                    runtime.on("*", lambda e: None if e["topic"] == "task.progress" else self.nudge())
                assert collector is not None
                if time.monotonic() >= next_sample:
                    next_sample = time.monotonic() + self.sample_every
                    self._sample(runtime)
                batch = collector.collect() | {"readings": list(self.samples), "telemetry": list(self.telemetry)}
                with self.db.session() as s:
                    apply(s, s.get_one(Node, self.node_id), batch)
                collector.stored(batch)
                for queue, sent in ((self.samples, batch["readings"]), (self.telemetry, batch["telemetry"])):
                    for _ in range(min(len(sent), len(queue))):
                        queue.popleft()
                self.behind = ""
                if time.monotonic() >= next_cleaning:
                    next_cleaning = time.monotonic() + 3600
                    with self.db.session() as s:
                        apply_retention(s)
                    self.access.clean()
            except YantraError as exc:
                self._late(f"The runtime does not answer: {exc.message}")
            except SQLAlchemyError as exc:
                self._late(f"The database does not answer: {str(exc.__cause__ or exc).splitlines()[0][:200]}")
            except Exception:
                log.exception("The mirror failed and will try again")
                self._late("Unexpected error; see the log of this service")
            self._wake.wait(self.every)
            self._wake.clear()
            self._stop.wait(0.05)  # gathers events that belong together
        if runtime:
            runtime.close()

    def _late(self, why: str) -> None:
        if why != self.behind:
            log.warning("%s", why)
        self.behind = why
        self._stop.wait(1.0)

    def _sample(self, runtime: Runtime) -> None:
        now = int(time.time() * 1000)
        for metric, value in host(self.edge.home).items():
            self.telemetry.append({"metric": metric, "value": float(value), "at": now})
        for device in runtime.call("devices.list"):
            if device["link"] != "online" or "Sensor" not in device["interfaces"]:
                continue
            try:
                sensors = runtime.call("devices.read", device=device["id"], channels=["sensors"], _timeout=5)["channels"].get("sensors", {})
            except YantraError:
                continue
            for name, reading in sensors.items():
                if isinstance(reading.get("value"), (int, float)) and not isinstance(reading["value"], bool):
                    self.samples.append({"device": device["id"], "sensor": name, "value": float(reading["value"]), "unit": reading["unit"], "quality": reading.get("quality", ""), "at": now})
