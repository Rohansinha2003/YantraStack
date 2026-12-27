"""Several computers in one view.

One computer is the hub. Every other one, a member, connects to the hub by itself and is never connected to: it reports
what is new, and it asks whether there is something to do. So members need no open port and may be behind a router.

- A member joins once with a short code. From then on it signs every request with its own key, and it recognises the hub
  by its certificate.
- The owner of the member decides what the hub may do: watch, stop, or operate. Nobody can commission, arm, change
  settings, install or update from afar.
- Every command has an end. The member compares it with the clock of the hub, and one that arrives late is not carried
  out. A command is handed out once and never again.

None of this is an emergency stop. A network can fail at any moment.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import datetime as dt
import hashlib
import http.client
import json
import logging
import os
import platform
import re
import secrets
import socket
import ssl
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.x509 import load_pem_x509_certificate
from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.orm import Session
from yantrastack import __version__
from yantrastack.client import Runtime
from yantrastack.errors import YantraError

from .access import Access, AccessError, Identity, digest, local_access
from .db import Database
from .edge import Edge
from .mirror import Collector, host
from .models import (
    ApplicationInstallation,
    AuditLog,
    Configuration,
    Device,
    Driver,
    FleetCommand,
    Node,
    SystemEvent,
    Task,
    Telemetry,
    now,
)
from .store import FINISHED, apply

log = logging.getLogger("yantra.fleet")
Json = dict[str, Any]

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # nothing that looks like something else
CODE_LIFE = dt.timedelta(minutes=15)
CLOCK_TOLERANCE_MS = 60_000
ONLINE_S = 20
PIECE = 600_000  # bytes of one report; the hub refuses requests over 1 MB
REST_MS = 5000  # how long a machine may take to come to rest before that counts as not stopped
STOP: dict[str, set[str]] = {"tasks.cancel": {"task"}, "apps.stop": {"app"}, "devices.disarm": {"device"}, "stop_all": set()}
MAY: dict[str, dict[str, set[str]]] = {  # what the owner of a member can allow: command -> its parameters
    "watch": {},
    "stop": STOP,
    "operate": {**STOP, "tasks.run": {"device", "capability", "args", "simulation"}, "apps.start": {"app", "device", "args"}, "devices.connect": {"device"}, "devices.disconnect": {"device"}},
}


def to_sign(node: str, moment: int, path: str, body: bytes) -> bytes:
    return "\n".join(["yantra-fleet-v1", node, str(moment), path, hashlib.sha256(body).hexdigest()]).encode()


def ms(moment: dt.datetime | None = None) -> int:
    return int((moment or now()).timestamp() * 1000)


# --- The hub ---

class Hub:
    def __init__(self, db: Database, access: Access) -> None:
        self.db, self.access = db, access
        self._last: dict[tuple[str, str], int] = {}  # member and path -> time of its last request, against repeats
        self._bells: dict[str, asyncio.Event] = {}  # members that are waiting for something to do
        self.closing: Callable[[], bool] = lambda: False  # whether the service is about to end, so that nobody is kept waiting

    def create_code(self, by: str) -> Json:
        """Lets one computer join within the next minutes. Only the hash of the code is stored."""
        code = "".join(secrets.choice(ALPHABET) for _ in range(8))
        ends = now() + CODE_LIFE
        with self.db.session() as s:
            s.execute(delete(Configuration).where(Configuration.scope == "fleet", Configuration.updated_at < now() - CODE_LIFE))
            s.add(Configuration(scope="fleet", key=f"code:{digest(code)}", value={"expires_at": ms(ends)}, updated_by=by))
            s.add(AuditLog(actor=by, action="fleet.code", target="", outcome="ok"))
        return {"code": f"{code[:4]}-{code[4:]}", "expires_at": ends}

    def join(self, code: str, name: str, public_key: str, system: str, version: str, allow: str) -> Json:
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True))
        except ValueError:
            raise AccessError("INVALID_REQUEST", "That is not an Ed25519 public key.") from None
        with self.db.session() as s:
            row = s.scalar(select(Configuration).where(Configuration.scope == "fleet", Configuration.key == f"code:{digest(re.sub('[^A-Z0-9]', '', code.upper()))}"))
            if row is None or row.value["expires_at"] < ms():
                raise AccessError("INVALID_CODE", "This code has expired or was already used. Create a new one on the hub, in Studio under Fleet.")
            organization = self.access.organization(s)
            if s.scalar(select(Node.id).where(Node.organization_id == organization.id, Node.name == name)):
                raise AccessError("NAME_TAKEN", f"There is already a computer called {name} in this fleet. Choose another name.")  # the code can be used again
            used: CursorResult[Any] = s.execute(delete(Configuration).where(Configuration.id == row.id))  # type: ignore[assignment]
            if used.rowcount != 1:
                raise AccessError("INVALID_CODE", "This code was already used. Create a new one on the hub, in Studio under Fleet.")
            node = Node(organization_id=organization.id, name=name, platform=system, runtime_version=version, public_key=public_key, allow=allow, last_seen_at=now())
            s.add(node)
            s.add(AuditLog(actor=row.updated_by, action="fleet.join", target=name, outcome="ok", details={"allow": allow}))
            s.flush()
            return {"node": node.id, "hub": s.scalar(select(Node.name).where(Node.local.is_(True))) or platform.node(), "now": ms()}

    def authenticate(self, node: str, moment: str, signature: str, path: str, body: bytes) -> str:
        with self.db.session() as s:
            row = s.get(Node, node[:32])
            key, revoked, name = (row.public_key, row.revoked, row.name) if row else (None, False, "")
        if not key or not moment.isdigit():
            raise AccessError("NOT_A_MEMBER", "This computer is not a member of the fleet.")
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(base64.b64decode(signature, validate=True), to_sign(node, int(moment), path, body))
        except (InvalidSignature, ValueError):
            raise AccessError("NOT_A_MEMBER", "The signature does not belong to this computer.") from None
        if revoked:
            raise AccessError("REMOVED_FROM_FLEET", f"{name.split(' (removed')[0]} was removed from the fleet.")
        if abs(int(moment) - ms()) > CLOCK_TOLERANCE_MS:
            raise AccessError("CLOCK_OFF", "The clocks of the two computers differ too much.", {"now": ms()})
        if int(moment) <= self._last.get((node, path), 0):
            raise AccessError("REPEATED_REQUEST", "This request was sent before.")
        self._last[(node, path)] = int(moment)
        return node

    def sync(self, node: str, report: Json) -> Json:
        with self.db.session() as s:
            row = s.get_one(Node, node)
            row.allow, row.platform, row.problem = report["allow"], report["platform"], report["problem"]
            apply(s, row, report)
            return {"event_cursor": row.event_cursor, "audit_cursor": row.audit_cursor, "now": ms()}

    # --- Commands ---

    def command(self, who: Identity, node: str, method: str, params: Json, lasts_s: int) -> Json:
        with self.db.session() as s:
            row = self._member(s, node)
            if method not in MAY["operate"]:
                raise AccessError("INVALID_REQUEST", f"{method} cannot be asked of another computer. Possible are {', '.join(MAY['operate'])}.")
            if method not in MAY[row.allow]:
                raise AccessError("PERMISSION_DENIED", f"{row.name} lets the fleet {row.allow} only. Its owner can change that there: yantra fleet allow {'stop' if method in STOP else 'operate'}")
            optional = {"device", "args"} if method == "apps.start" else set()
            if (missing := MAY["operate"][method] - optional - set(params)) or (unknown := set(params) - MAY["operate"][method]):
                raise AccessError("INVALID_REQUEST", f"{method} needs {', '.join(sorted(missing))}." if missing else f"{method} has no parameter {', '.join(sorted(unknown))}.")
            command = FleetCommand(node_id=node, method=method, params=params, requested_by=who.user, requested_role=who.role, expires_at=now() + dt.timedelta(seconds=lasts_s))
            s.add_all([command, AuditLog(actor=who.actor, action=f"fleet.{method}", target=row.name, outcome="ok", details=params)])
            s.flush()
            return describe_command(command)

    def ring(self, node: str) -> None:
        """There is something to do for a member that may be waiting. Call it on the event loop."""
        if bell := self._bells.get(node):
            bell.set()

    async def collect(self, node: str, results: list[Json], wait_s: float) -> Json:
        """Answers as soon as there is something to do, so that a stop does not wait for the next question."""
        bell = self._bells[node] = asyncio.Event()  # before looking, so that nothing falls in between
        found = await asyncio.to_thread(self._hand_out, node, results)
        ends = time.monotonic() + wait_s
        while not found and time.monotonic() < ends and not self.closing():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(bell.wait(), 1)  # the command line writes to the database and cannot ring
            bell.clear()
            found = await asyncio.to_thread(self._hand_out, node, [])
        return {"commands": found, "now": ms()}

    def _hand_out(self, node: str, results: list[Json]) -> list[Json]:
        with self.db.session() as s:
            for r in results:
                command = s.get(FleetCommand, r["id"])
                if command and command.node_id == node and command.state == "delivered":
                    command.state, command.result, command.finished_at = r["state"], r["result"], now()
            waiting = select(FleetCommand).where(FleetCommand.node_id == node, FleetCommand.state == "waiting").order_by(FleetCommand.created_at).limit(20).with_for_update()
            out = []
            for command in s.scalars(waiting):
                if command.expires_at < now():
                    command.state, command.finished_at = "expired", now()
                    continue
                command.state = "delivered"  # stored before it is sent, so that it can never be sent twice
                out.append({"id": command.id, "method": command.method, "params": command.params, "by": command.requested_by, "expires_at": ms(command.expires_at)})
            return out

    # --- For people ---

    def _member(self, s: Session, node: str) -> Node:
        row: Node | None = s.get(Node, node)
        if row is None or row.revoked:
            raise AccessError("UNKNOWN_NODE", "There is no such computer in this fleet.")
        if row.local:
            raise AccessError("INVALID_REQUEST", "This is the hub itself. Use its own pages.")
        return row

    def nodes(self) -> list[Json]:
        with self.db.session() as s:
            names = ("devices", "hardware", "online_devices", "faulted", "armed")
            counts: dict[str, dict[str, int]] = {}
            for node, simulated, link, armed in s.execute(select(Device.node_id, Device.simulated, Device.link, Device.armed_until).where(Device.removed_at.is_(None))):
                c = counts.setdefault(node, dict.fromkeys(names, 0))
                for name, yes in zip(names, (True, not simulated, link == "online", link == "faulted", armed is not None and armed > now()), strict=True):
                    c[name] += yes
            active = {node: count for node, count in s.execute(select(Task.node_id, func.count()).where(Task.state.not_in(FINISHED)).group_by(Task.node_id))}
            rows = s.scalars(select(Node).where(Node.revoked.is_(False)).order_by(Node.local.desc(), Node.name))
            return [describe_node(n) | counts.get(n.id, dict.fromkeys(names, 0)) | {"active_tasks": active.get(n.id, 0)} for n in rows]

    def node(self, node: str) -> Json:
        """Everything the page about one member shows: its state now, and the newest records."""
        with self.db.session() as s:
            row = self._member(s, node)
            devices = s.execute(select(Device, Driver.name).outerjoin(Driver, Driver.id == Device.driver_id).where(Device.node_id == node, Device.removed_at.is_(None)).order_by(Device.name))
            apps = s.scalars(select(ApplicationInstallation).where(ApplicationInstallation.node_id == node, ApplicationInstallation.removed_at.is_(None)))
            tasks = s.scalars(select(Task).where(Task.node_id == node).order_by(Task.state.in_(FINISHED), Task.created_at.desc()).limit(20))
            events = s.scalars(select(SystemEvent).where(SystemEvent.node_id == node).order_by(SystemEvent.source_id.desc()).limit(20))
            commands = s.scalars(select(FleetCommand).where(FleetCommand.node_id == node).order_by(FleetCommand.created_at.desc()).limit(20))
            newest = select(func.max(Telemetry.id)).where(Telemetry.node_id == node, Telemetry.at > now() - dt.timedelta(minutes=10)).group_by(Telemetry.metric)
            return {
                "computer": describe_node(row),
                "devices": [{"id": d.name, "driver": driver or "", "model": d.model, "manufacturer": d.manufacturer, "simulated": d.simulated, "link": d.link, "health": d.health, "armed_until": d.armed_until, "capabilities": d.capabilities} for d, driver in devices],
                "apps": sorted(({"name": a.application.name, "version": a.application.version, "title": a.application.title, "state": a.state} for a in apps), key=lambda a: a["title"]),
                "tasks": [{"id": t.id, "device": t.device_name, "capability": t.capability, "owner": t.owner, "state": t.state, "simulated": t.simulated, "created_at": t.created_at, "finished_at": t.finished_at,
                           "error": t.execution.error_message if t.execution else None} for t in tasks],
                "events": [{"id": e.id, "at": e.at, "topic": e.topic, "severity": e.severity, "source": e.source, "data": e.data} for e in events],
                "commands": [describe_command(c) for c in commands],
                "measurements": {t.metric: t.value for t in s.scalars(select(Telemetry).where(Telemetry.id.in_(newest)))},
            }

    def remove(self, node: str, by: str) -> str:
        """Its key is no longer accepted. Its history stays, and its name is free again."""
        with self.db.session() as s:
            row = self._member(s, node)
            name = row.name
            row.revoked, row.name = True, f"{name} (removed {ms()})"
            s.execute(update(FleetCommand).where(FleetCommand.node_id == node, FleetCommand.state == "waiting").values(state="expired", finished_at=now()))
            s.add(AuditLog(actor=by, action="fleet.remove", target=name, outcome="ok"))
            return name


def describe_node(n: Node) -> Json:
    online = n.last_seen_at is not None and (now() - n.last_seen_at).total_seconds() < ONLINE_S
    return {"id": n.id, "name": n.name, "local": n.local, "platform": n.platform, "version": n.runtime_version, "allow": n.allow, "problem": n.problem, "online": online, "last_seen_at": n.last_seen_at, "enrolled_at": n.enrolled_at}


def describe_command(c: FleetCommand) -> Json:
    state = c.state
    if state == "waiting" and c.expires_at < now():
        state = "expired"
    elif state == "delivered" and (now() - c.expires_at).total_seconds() > 60:
        state = "unanswered"  # it was handed over, and nobody knows what became of it
    return {"id": c.id, "method": c.method, "params": c.params, "requested_by": c.requested_by, "state": state, "created_at": c.created_at, "expires_at": c.expires_at, "finished_at": c.finished_at, "result": c.result}


# --- The connection from a member to its hub ---

def fingerprint(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def own_certificate(file: Path | None) -> str | None:
    """How this service can be recognised, for people who let another computer join."""
    try:
        return fingerprint(load_pem_x509_certificate(file.read_bytes()).public_bytes(serialization.Encoding.DER)) if file else None
    except (OSError, ValueError):
        return None


def certificate_of(address: str) -> str:
    """Empty if a public authority vouches for the name. Otherwise a person has to compare it with what the hub shows."""
    url = urlsplit(address)
    context = ssl.create_default_context()
    for _ in range(2):
        try:
            with socket.create_connection((url.hostname or "", url.port or 443), 10) as plain, context.wrap_socket(plain, server_hostname=url.hostname) as secure:
                return "" if context.check_hostname else fingerprint(secure.getpeercert(True) or b"")
        except ssl.SSLCertVerificationError:
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        except OSError as exc:
            raise AccessError("HUB_UNREACHABLE", f"{url.hostname} does not answer: {exc}") from None
    raise AssertionError


class Link:
    """Signed requests to the hub. It is known by its certificate, or by its name if a public authority vouches for that."""

    def __init__(self, hub: str, certificate: str = "", node: str = "", key: Ed25519PrivateKey | None = None) -> None:
        url = urlsplit(hub)
        self.secure = url.scheme == "https"
        self.host, self.port = url.hostname or "", url.port or (443 if self.secure else 80)
        self.certificate, self.node, self.key = certificate, node, key
        if not self.host or (not self.secure and self.host not in ("127.0.0.1", "localhost", "::1")):
            raise AccessError("INVALID_REQUEST", "The address of the hub has to look like https://NAME")
        self._correction, self._last = 0, 0  # this clock against that of the hub, and the time of the last request

    def _connect(self, seconds: float) -> http.client.HTTPConnection:
        if not self.secure:
            return http.client.HTTPConnection(self.host, self.port, timeout=seconds)
        context = ssl.create_default_context()
        if self.certificate:
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        connection = http.client.HTTPSConnection(self.host, self.port, timeout=seconds, context=context)
        connection.connect()
        if self.certificate and fingerprint(cast(ssl.SSLSocket, connection.sock).getpeercert(True) or b"") != self.certificate:
            connection.close()  # before anything was sent
            raise AccessError("WRONG_HUB", f"{self.host} shows another certificate than expected. If the hub got a new one, leave the fleet and join again.")
        return connection

    def _headers(self, path: str, body: bytes) -> dict[str, str]:
        if self.key is None:
            return {"Content-Type": "application/json"}
        self._last = max(self._last + 1, ms() + self._correction)  # the hub takes every time only once
        signature = base64.b64encode(self.key.sign(to_sign(self.node, self._last, path, body))).decode()
        return {"Content-Type": "application/json", "X-Yantra-Node": self.node, "X-Yantra-Time": str(self._last), "X-Yantra-Signature": signature}

    def post(self, path: str, content: Json, seconds: float = 20) -> Json:
        body = json.dumps(content, separators=(",", ":")).encode()
        for attempt in (1, 2):
            try:
                connection = self._connect(seconds)
                try:
                    connection.request("POST", path, body, self._headers(path, body))
                    answer = connection.getresponse()
                    reply = json.loads(answer.read(8 << 20))
                finally:
                    connection.close()
            except (OSError, http.client.HTTPException, ValueError) as exc:
                raise AccessError("HUB_UNREACHABLE", f"{self.host} does not answer: {exc or type(exc).__name__}") from None
            if answer.status < 400:
                return dict(reply)
            error = reply.get("error", {}) if isinstance(reply, dict) else {}
            if error.get("code") == "CLOCK_OFF" and attempt == 1:  # small computers have no clock battery, and the certificate has shown who says so
                self._correction, self._last = int(error["details"]["now"]) - ms(), 0
                continue
            raise AccessError(error.get("code", "HTTP_ERROR"), error.get("message", f"The hub answered {answer.status}"), error.get("details"))
        raise AssertionError


# --- A member ---

class Settings:
    """What a member knows about its hub: fleet.json, and its own key in keys/fleet.pem."""

    def __init__(self, home: Path) -> None:
        self.path, self.key_path, self.state_path = home / "fleet.json", home / "keys" / "fleet.pem", home / "run" / "fleet.json"

    def load(self) -> Json | None:
        try:
            found = json.loads(self.path.read_text())
            return found if isinstance(found, dict) and found.get("node") and found.get("allow") in MAY else None
        except (OSError, ValueError):
            return None

    def key(self) -> Ed25519PrivateKey:
        if not self.key_path.exists():
            write(self.key_path, Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        key = serialization.load_pem_private_key(self.key_path.read_bytes(), None)
        assert isinstance(key, Ed25519PrivateKey)
        return key

    def state(self) -> Json:
        try:
            return dict(json.loads(self.state_path.read_text()))
        except (OSError, ValueError):
            return {"connected": False, "last_contact_at": None, "message": "No contact with the hub yet"}

    def forget(self) -> None:
        for path in (self.path, self.key_path, self.state_path):
            path.unlink(missing_ok=True)


def write(path: Path, content: Json | bytes) -> None:
    """Only for the owner, and never half written."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    new = path.with_name(f".{path.name}.{threading.get_ident()}")
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(content if isinstance(content, bytes) else json.dumps(content, indent=2).encode() + b"\n")
    new.replace(path)


class Member:
    """Reports to the hub, and does what the hub asks as far as the owner of this computer allows it."""

    def __init__(self, home: Path, edge: Edge, *, every: float = 5.0, wait_s: float = 20) -> None:
        self.settings, self.edge, self.every, self.wait_s = Settings(home), edge, every, wait_s
        self.telemetry: deque[Json] = deque(maxlen=5000)
        self._ahead: float | None = None  # how far the clock of the hub is ahead of time.monotonic() at most, in ms
        self._said: tuple[bool, str, float] = (False, "", 0)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        self._stop.clear()
        works: list[tuple[str, Callable[[Json, Link], None]]] = [("fleet-report", self._report), ("fleet-commands", self._listen)]
        self._threads = [threading.Thread(target=self._forever, args=(work,), name=name, daemon=True) for name, work in works]
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._threads:
            self._threads[0].join(3)  # the other one may be waiting for the hub; it ends with the process

    def _forever(self, work: Callable[[Json, Link], None]) -> None:
        settings: Json | None = None
        link: Link | None = None
        pause = 1.0
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                if (current := self.settings.load()) != settings or link is None:
                    settings = current
                    link = Link(current["hub"], current["certificate"], current["node"], self.settings.key()) if current else None
                if settings and link:
                    work(settings, link)
                    pause = 1.0
            except YantraError as exc:
                self._say(False, exc.message)
                if exc.code == "REMOVED_FROM_FLEET" and self.settings.load() == settings:  # it may be the answer to a membership before this one
                    log.warning("%s This computer no longer reports to %s.", exc.message, settings and settings["hub"])
                    self.settings.forget()
            except Exception:
                log.exception("The connection to the hub failed and will be tried again")
                self._say(False, "Unexpected error; see the log of this service")
            if time.monotonic() - started > 60:  # it worked for a while
                pause = 1.0
            self._stop.wait(pause)
            pause = min(pause * 2, 30) if settings else 1.0

    def _say(self, connected: bool, message: str = "") -> None:
        """For people on this computer. Written when it changes and once a minute, because memory cards wear out."""
        if (connected, message) == self._said[:2] and time.monotonic() - self._said[2] < 60:
            return
        self._said = connected, message, time.monotonic()
        with contextlib.suppress(OSError):
            write(self.settings.state_path, {"connected": connected, "last_contact_at": ms() if connected else self.settings.state().get("last_contact_at"), "message": message})

    # --- Reporting ---

    def _report(self, settings: Json, link: Link) -> None:
        head = {"allow": settings["allow"], "platform": f"{platform.system()} {platform.machine()}", "problem": ""}
        cursors = self._send(link, head)  # the hub knows how far it has read
        runtime: Runtime | None = None
        collector: Collector | None = None
        sent: dict[str, str] = {}
        try:
            while not self._stop.is_set() and self.settings.load() == settings:
                at = ms()
                self.telemetry.extend({"metric": m, "value": float(v), "at": at} for m, v in host(self.edge.home).items())
                collected: Json = {}
                head["problem"] = ""
                try:
                    if runtime is None or collector is None or runtime.closed:
                        runtime = self.edge.open()
                        collector = Collector(runtime, *cursors)
                    collected = collector.collect()
                except YantraError as exc:
                    head["problem"] = exc.message[:200]
                marks: dict[str, str] = {name: _mark(collected[name]) for name in ("devices", "drivers", "apps") if name in collected}
                samples = list(self.telemetry)
                for piece in pieces(head, {name: part for name, part in collected.items() if marks.get(name, "new") != sent.get(name)} | {"telemetry": samples}):
                    cursors = self._send(link, piece)
                sent |= marks
                if collector and collected:
                    collector.stored(collected)
                for _ in samples:
                    self.telemetry.popleft()
                self._stop.wait(self.every)
        finally:
            if runtime:
                runtime.close()

    def _send(self, link: Link, report: Json) -> tuple[int, int]:
        asked = time.monotonic()
        reply = link.post("/api/v1/fleet/sync", report)
        self._ahead = reply["now"] - asked * 1000  # it wrote its time after we asked, so this errs towards late
        self._say(True)
        return reply["event_cursor"], reply["audit_cursor"]

    # --- Commands ---

    def _listen(self, settings: Json, link: Link) -> None:
        results: list[Json] = []
        while not self._stop.is_set() and (results or self.settings.load() == settings):
            if self._ahead is None or settings["allow"] == "watch":
                self._stop.wait(0.5)
                continue
            reply = link.post("/api/v1/fleet/commands", {"results": results, "wait_s": 0 if results else self.wait_s}, seconds=self.wait_s + 15)
            results = [self._carry_out(c, settings) for c in reply["commands"]]

    def _carry_out(self, command: Json, settings: Json) -> Json:
        method, params = command["method"], command["params"]
        try:
            if self._ahead is None or time.monotonic() * 1000 + self._ahead > command["expires_at"]:
                return {"id": command["id"], "state": "expired", "result": {"message": "It arrived too late and was not carried out."}}
            allowed = MAY[settings["allow"]] if self.settings.load() == settings else {}
            if method not in allowed or not set(params) <= allowed[method]:
                raise AccessError("PERMISSION_DENIED", "The owner of this computer does not allow this from the fleet.")
            who = Identity(f"{command['by']}@{settings['hub_name']}"[:100], "operator", "fleet", "", "", "")
            runtime = self.edge.open(who)
            try:
                special = {"stop_all": lambda: _stop_all(runtime), "tasks.cancel": lambda: _cancel(runtime, params), "tasks.run": lambda: _run_task(runtime, params)}
                done = special[method]() if method in special else runtime.call(method, **params)
            finally:
                runtime.close()
            return {"id": command["id"], "state": "done", "result": {k: done[k] for k in ("id", "name", "state", "link", "stopped") if k in done}}
        except YantraError as exc:
            return {"id": command["id"], "state": "refused", "result": {"code": exc.code, "message": exc.message[:500]}}
        except Exception as exc:
            log.exception("A command of the hub failed")
            return {"id": command["id"], "state": "refused", "result": {"code": "INTERNAL", "message": type(exc).__name__}}


def _run_task(runtime: Runtime, params: Json) -> Json:
    """The runtime checks everything itself: limits, workspace, and for hardware that a person has armed it here."""
    device = runtime.call("devices.get", device=params["device"])
    if params["simulation"] is not device["simulated"]:
        raise AccessError("HARDWARE_NOT_CONFIRMED", f"{device['id']} is {'simulated' if device['simulated'] else 'physical hardware'}, but the request says the opposite.")
    return dict(runtime.call("tasks.run", device=device["id"], capability=params["capability"], args=params["args"], issued_at=ms()))


def _cancel(runtime: Runtime, params: Json) -> Json:
    """A machine needs a moment to come to rest, and only then is the task over."""
    runtime.call("tasks.cancel", **params)
    return dict(runtime.call("tasks.wait", task=params["task"], timeout_ms=REST_MS))


def _stop_all(runtime: Runtime) -> Json:
    """Everything that moves or could start a movement, each on its own, so that one failure does not keep the others."""
    apps, tasks, devices = runtime.call("apps.list"), runtime.call("tasks.list", active=True, limit=500), runtime.call("devices.list")
    stopped, failed = [], []
    for method, key, names in (("tasks.cancel", "task", [t["id"] for t in tasks]), ("apps.stop", "app", [a["name"] for a in apps if a["state"] == "running"]), ("devices.disarm", "device", [d["id"] for d in devices if d["armed_until"]])):
        for name in names:
            try:
                runtime.call(method, **{key: name})
                stopped.append(name)
            except YantraError as exc:
                if exc.code != "TASK_NOT_ACTIVE":  # it has just ended by itself
                    failed.append(f"{name}: {exc.message}")
    ends = time.monotonic() + REST_MS / 1000
    for t in tasks:
        if t["id"] in stopped and runtime.call("tasks.wait", task=t["id"], timeout_ms=max(1, int((ends - time.monotonic()) * 1000)))["state"] not in FINISHED:
            stopped.remove(t["id"])
            failed.append(f"{t['capability']} on {t['device']} has not come to rest")
    if failed:
        raise AccessError("NOT_ALL_STOPPED", f"Stopped {len(stopped)}, but not {'; '.join(failed)}")
    return {"stopped": stopped}


def pieces(head: Json, report: Json) -> Iterator[Json]:
    """Parts of a report that fit into one request each. Numbered records go oldest first, because the hub remembers the last one."""
    rows = {name: sorted(report.get(name, []), key=lambda r: r.get("id", "")) for name in ("tasks", "events", "audit", "telemetry")}
    piece = {**head, **{name: part for name, part in report.items() if name not in rows}}
    size = len(json.dumps(piece))
    for name, records in rows.items():
        for record in records:
            length = len(json.dumps(record)) + 1
            if length > PIECE:
                log.warning("A record in %s is too large to be reported", name)
                continue
            if size + length > PIECE:
                yield piece
                piece, size = dict(head), 0
            piece.setdefault(name, []).append(record)
            size += length
    yield piece


def _mark(rows: list[Json]) -> str:
    """Changes when there is something to tell, but not with every measurement."""
    quiet = [{k: v for k, v in row.items() if k not in ("last_seen_at", "status", "process", "run", "runs")} | {"health": (row.get("status") or {}).get("health")} for row in rows]
    return hashlib.sha256(json.dumps(quiet, sort_keys=True).encode()).hexdigest()


# --- For the command line and the routes ---

def join(home: Path, hub: str, code: str, name: str, allow: str, certificate: str = "") -> Json:
    settings = Settings(home)
    if known := settings.load():
        raise AccessError("ALREADY_A_MEMBER", f"This computer already reports to {known['hub']}. Leave that fleet first: yantra fleet leave")
    hub, certificate = hub.rstrip("/"), re.sub("[^0-9a-f]", "", certificate.lower())
    public = settings.key().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    reply = Link(hub, certificate).post("/api/v1/fleet/join", {"code": code, "name": name, "public_key": base64.b64encode(public).decode(), "platform": f"{platform.system()} {platform.machine()}", "version": __version__, "allow": allow})
    write(settings.path, {"schema": "yantra.fleet/v1", "hub": hub, "hub_name": reply["hub"], "certificate": certificate, "node": reply["node"], "name": name, "allow": allow})
    return membership(home) or {}


def permit(home: Path, allow: str) -> Json:
    settings = Settings(home)
    if (known := settings.load()) is None:
        raise AccessError("NOT_IN_A_FLEET", "This computer does not belong to a fleet.")
    write(settings.path, {**known, "allow": allow})
    return membership(home) or {}


def leave(home: Path) -> Json:
    """Works without the hub, too. The hub is told if it can be reached."""
    settings = Settings(home)
    if (known := settings.load()) is None:
        raise AccessError("NOT_IN_A_FLEET", "This computer does not belong to a fleet.")
    told = True
    try:
        Link(known["hub"], known["certificate"], known["node"], settings.key()).post("/api/v1/fleet/leave", {})
    except YantraError:
        told = False
    settings.forget()
    return {"left": known["hub"], "hub_was_told": told}


def membership(home: Path) -> Json | None:
    settings = Settings(home)
    known = settings.load()
    return {k: known[k] for k in ("hub", "hub_name", "name", "allow")} | settings.state() if known else None


@contextmanager
def local_hub(home: Path) -> Iterator[Hub]:
    """For the command line, which runs as the owner of the folder. The service sees what it writes within a second."""
    access = local_access(home)
    try:
        yield Hub(access.db, access)
    finally:
        access.db.close()


def ask(home: Path, name: str, method: str, params: Json, wait_s: int = 15) -> Json:
    """Ask a member, and wait for its answer."""
    with local_hub(home) as hub:
        node = next((n["id"] for n in hub.nodes() if n["name"] == name and not n["local"]), None)
        if node is None:
            raise AccessError("UNKNOWN_NODE", f"There is no computer called {name} in this fleet. See: yantra fleet list")
        sent = hub.command(Identity("local", "admin", "local", "", "", ""), node, method, params, wait_s)
        ends = time.monotonic() + wait_s + 2
        while True:
            now_ = next(c for c in hub.node(node)["commands"] if c["id"] == sent["id"])
            if now_["state"] not in ("waiting", "delivered") or time.monotonic() > ends:
                return now_
            time.sleep(0.2)
