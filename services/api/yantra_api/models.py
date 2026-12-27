"""The relational schema. Works on SQLite (one computer, offline) and PostgreSQL (central server).

The runtime's own journal stays the source of truth for a machine. These tables hold copies of it
from one or many computers, plus what the journal does not know: people, organizations, packages,
readings over time.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


class Utc(TypeDecorator[dt.datetime]):
    """Always UTC and always aware, also on SQLite, which stores no time zone."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: dt.datetime | None, dialect: Dialect) -> dt.datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Times need a time zone.")
        return value.astimezone(dt.UTC)

    def process_result_value(self, value: dt.datetime | None, dialect: Dialect) -> dt.datetime | None:
        return None if value is None else value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value.astimezone(dt.UTC)


Big = BigInteger().with_variant(Integer, "sqlite")  # SQLite only counts up on INTEGER keys


def now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def new_id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={"ix": "ix_%(table_name)s_%(column_0_N_name)s", "uq": "uq_%(table_name)s_%(column_0_N_name)s", "ck": "ck_%(table_name)s_%(constraint_name)s",
                                           "fk": "fk_%(table_name)s_%(column_0_N_name)s", "pk": "pk_%(table_name)s"})
    type_annotation_map = {dt.datetime: Utc, dict[str, Any]: JSON, list[Any]: JSON, str: String(200)}  # noqa: RUF012


# --- People and access ---

class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[dt.datetime] = mapped_column(default=now)
    users: Mapped[list[User]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    nodes: Mapped[list[Node]] = relationship(back_populates="organization", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("organization_id", "name"), CheckConstraint("role IN ('admin', 'operator', 'viewer')", name="role"))
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(64))
    password_hash: Mapped[str | None] = mapped_column(String(300))  # none: signs in with a one-time code only
    role: Mapped[str] = mapped_column(String(16), default="viewer")
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(default=now)
    last_login_at: Mapped[dt.datetime | None]
    organization: Mapped[Organization] = relationship(back_populates="users")
    sessions: Mapped[list[AccessToken]] = relationship(back_populates="user", cascade="all, delete-orphan")


class AccessToken(Base):
    """A browser session, an API token, or a one-time sign-in code. Only hashes are stored."""

    __tablename__ = "access_tokens"
    __table_args__ = (Index(None, "user_id"), Index(None, "expires_at"), CheckConstraint("kind IN ('session', 'api', 'code')", name="kind"))
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(default="")
    role: Mapped[str] = mapped_column(String(16))  # never above the user's own role
    created_at: Mapped[dt.datetime] = mapped_column(default=now)
    expires_at: Mapped[dt.datetime]
    last_used_at: Mapped[dt.datetime | None]
    user: Mapped[User] = relationship(back_populates="sessions")


class Permission(Base):
    """What each role may do. The runtime enforces the same list; this copy is for people to read."""

    __tablename__ = "permissions"
    __table_args__ = (UniqueConstraint("role", "action"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    role: Mapped[str] = mapped_column(String(16))
    action: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")


class Credential(Base):
    """A secret for an outside service, encrypted with a key that is not in the database."""

    __tablename__ = "credentials"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    ciphertext: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str]
    created_at: Mapped[dt.datetime] = mapped_column(default=now)


# --- Computers, drivers and devices ---

class Node(Base):
    """A computer running yantrad: this one, or a member of the fleet."""

    __tablename__ = "nodes"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    local: Mapped[bool] = mapped_column(Boolean, default=False)
    platform: Mapped[str] = mapped_column(default="")
    runtime_version: Mapped[str] = mapped_column(String(40), default="")
    public_key: Mapped[str | None] = mapped_column(String(100))  # fleet members sign their requests
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    allow: Mapped[str] = mapped_column(String(16), default="stop")  # what its owner lets the fleet do there
    problem: Mapped[str] = mapped_column(default="")  # why its report is not complete
    enrolled_at: Mapped[dt.datetime] = mapped_column(default=now)
    last_seen_at: Mapped[dt.datetime | None]
    event_cursor: Mapped[int] = mapped_column(Big, default=0)  # last journal event copied
    audit_cursor: Mapped[int] = mapped_column(Big, default=0)
    organization: Mapped[Organization] = relationship(back_populates="nodes")
    devices: Mapped[list[Device]] = relationship(back_populates="node", cascade="all, delete-orphan")


class Driver(Base):
    __tablename__ = "drivers"
    __table_args__ = (UniqueConstraint("name", "version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(40))
    publisher: Mapped[str] = mapped_column(default="")
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    manifest: Mapped[dict[str, Any]]
    first_seen_at: Mapped[dt.datetime] = mapped_column(default=now)


class FirmwareVersion(Base):
    __tablename__ = "firmware_versions"
    __table_args__ = (UniqueConstraint("board", "version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    board: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(40))
    sha256: Mapped[str | None] = mapped_column(String(64))  # known for packages, not for boards that only report a version
    signed_by: Mapped[str | None]
    first_seen_at: Mapped[dt.datetime] = mapped_column(default=now)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (UniqueConstraint("node_id", "name"), Index(None, "driver_id"), Index(None, "firmware_id"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    node_id: Mapped[str] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(64))  # its ID on that computer, such as sim-arm-01
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("drivers.id", ondelete="SET NULL"))
    firmware_id: Mapped[int | None] = mapped_column(ForeignKey("firmware_versions.id", ondelete="SET NULL"))
    simulated: Mapped[bool] = mapped_column(Boolean)
    manufacturer: Mapped[str] = mapped_column(default="")
    model: Mapped[str] = mapped_column(default="")
    hardware_revision: Mapped[str] = mapped_column(default="")
    serial: Mapped[str | None]
    link: Mapped[str] = mapped_column(String(16), default="offline")
    health: Mapped[str] = mapped_column(String(16), default="")
    descriptor: Mapped[dict[str, Any] | None]
    capabilities: Mapped[list[Any]] = mapped_column(default=list)
    armed_until: Mapped[dt.datetime | None]
    created_at: Mapped[dt.datetime] = mapped_column(default=now)
    last_seen_at: Mapped[dt.datetime | None]
    removed_at: Mapped[dt.datetime | None]
    node: Mapped[Node] = relationship(back_populates="devices")
    robot: Mapped[Robot | None] = relationship(back_populates="device", cascade="all, delete-orphan")


class Robot(Base):
    """The part of a device that moves: arms, mobile bases and humanoids."""

    __tablename__ = "robots"
    __table_args__ = (CheckConstraint("kind IN ('arm', 'mobile_base', 'humanoid', 'quadruped', 'other')", name="kind"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), unique=True)
    kind: Mapped[str] = mapped_column(String(20))
    frames: Mapped[list[Any]] = mapped_column(default=list)
    limits: Mapped[dict[str, Any]] = mapped_column(default=dict)
    calibration_status: Mapped[str] = mapped_column(String(20), default="uncalibrated")
    calibration_revision: Mapped[str] = mapped_column(String(100), default="")
    commissioned_by: Mapped[str | None]
    commissioned_at: Mapped[dt.datetime | None]
    device: Mapped[Device] = relationship(back_populates="robot")


# --- Applications ---

class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("name", "version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(default="")
    publisher: Mapped[str] = mapped_column(default="")
    description: Mapped[str] = mapped_column(Text, default="")
    manifest: Mapped[dict[str, Any]]
    package_sha256: Mapped[str | None] = mapped_column(String(64))
    signed_by: Mapped[str | None]
    created_at: Mapped[dt.datetime] = mapped_column(default=now)


class ApplicationInstallation(Base):
    __tablename__ = "application_installations"
    __table_args__ = (Index(None, "node_id", "application_id"), Index(None, "application_id"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    node_id: Mapped[str] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"))
    state: Mapped[str] = mapped_column(String(16), default="stopped")
    installed_at: Mapped[dt.datetime] = mapped_column(default=now)
    removed_at: Mapped[dt.datetime | None]
    application: Mapped[Application] = relationship()


# --- Work ---

class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (Index(None, "node_id", "created_at"), Index(None, "device_id", "created_at"), Index(None, "state"),
                      CheckConstraint("state IN ('created', 'validating', 'queued', 'running', 'paused', 'completed', 'failed', 'cancelled', 'faulted')", name="state"))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # given by the runtime
    node_id: Mapped[str] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"))
    device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id", ondelete="SET NULL"))
    device_name: Mapped[str] = mapped_column(String(64))
    capability: Mapped[str] = mapped_column(String(100))
    owner: Mapped[str]
    state: Mapped[str] = mapped_column(String(16))
    simulated: Mapped[bool] = mapped_column(Boolean)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    args: Mapped[dict[str, Any]]
    created_at: Mapped[dt.datetime]
    finished_at: Mapped[dt.datetime | None]
    execution: Mapped[TaskExecution | None] = relationship(back_populates="task", cascade="all, delete-orphan")


class TaskExecution(Base):
    """What happened when a task ran. A task runs once; running it again is a new task."""

    __tablename__ = "task_executions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), unique=True)
    started_at: Mapped[dt.datetime]
    finished_at: Mapped[dt.datetime | None]
    outcome: Mapped[str | None] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(64), index=True)
    error_message: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict[str, Any] | None]
    transitions: Mapped[list[Any]] = mapped_column(default=list)
    task: Mapped[Task] = relationship(back_populates="execution")


# --- Measurements and history ---

class SensorReading(Base):
    __tablename__ = "sensor_readings"
    __table_args__ = (Index(None, "device_id", "sensor", "at"), Index(None, "at"))
    id: Mapped[int] = mapped_column(Big, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    sensor: Mapped[str] = mapped_column(String(64))
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(20))
    quality: Mapped[str] = mapped_column(String(30), default="")
    at: Mapped[dt.datetime]


class Telemetry(Base):
    """Measurements of the computer and the services themselves."""

    __tablename__ = "telemetry"
    __table_args__ = (Index(None, "node_id", "metric", "at"), Index(None, "at"))
    id: Mapped[int] = mapped_column(Big, primary_key=True)
    node_id: Mapped[str] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"))
    metric: Mapped[str] = mapped_column(String(64))
    value: Mapped[float] = mapped_column(Float)
    at: Mapped[dt.datetime]


class SystemEvent(Base):
    __tablename__ = "system_events"
    __table_args__ = (UniqueConstraint("node_id", "source_id"), Index(None, "topic", "at"), Index(None, "at"), Index(None, "source", "at"))
    id: Mapped[int] = mapped_column(Big, primary_key=True)
    node_id: Mapped[str] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"))
    source_id: Mapped[int] = mapped_column(Big)  # its number in that computer's journal
    topic: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16))
    source: Mapped[str]
    data: Mapped[dict[str, Any]]
    at: Mapped[dt.datetime]


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (UniqueConstraint("node_id", "source_id"), Index(None, "at"), Index(None, "actor", "at"))
    id: Mapped[int] = mapped_column(Big, primary_key=True)
    node_id: Mapped[str | None] = mapped_column(ForeignKey("nodes.id", ondelete="SET NULL"))
    source_id: Mapped[int | None] = mapped_column(Big)  # none for actions of this service, such as adding a user
    actor: Mapped[str]
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str]
    outcome: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict[str, Any]] = mapped_column(default=dict)
    at: Mapped[dt.datetime] = mapped_column(default=now)


class Configuration(Base):
    """Settings that belong to people or to this service. The runtime keeps its own settings itself."""

    __tablename__ = "configurations"
    __table_args__ = (UniqueConstraint("scope", "scope_id", "key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope: Mapped[str] = mapped_column(String(16))  # user, device, node or service
    scope_id: Mapped[str] = mapped_column(String(64), default="")
    key: Mapped[str] = mapped_column(String(100))
    value: Mapped[dict[str, Any]]
    updated_by: Mapped[str]
    updated_at: Mapped[dt.datetime] = mapped_column(default=now)


class AiModel(Base):
    __tablename__ = "ai_models"
    __table_args__ = (UniqueConstraint("name", "version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(40))
    task: Mapped[str] = mapped_column(String(64))
    format: Mapped[str] = mapped_column(String(20))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Big)
    license: Mapped[str] = mapped_column(default="")
    manifest: Mapped[dict[str, Any]]
    created_at: Mapped[dt.datetime] = mapped_column(default=now)


class SimulationSession(Base):
    """The time during which a simulated device was connected."""

    __tablename__ = "simulation_sessions"
    __table_args__ = (Index(None, "device_id", "started_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    engine: Mapped[str] = mapped_column(String(100))
    model: Mapped[str]
    settings: Mapped[dict[str, Any]]
    started_at: Mapped[dt.datetime]
    ended_at: Mapped[dt.datetime | None]


class FleetCommand(Base):
    """Something a fleet member is asked to do. It collects its commands itself; nothing is pushed."""

    __tablename__ = "fleet_commands"
    __table_args__ = (Index(None, "node_id", "state"), CheckConstraint("state IN ('waiting', 'delivered', 'done', 'refused', 'expired')", name="state"))
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    node_id: Mapped[str] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"))
    method: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict[str, Any]]
    requested_by: Mapped[str]
    requested_role: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), default="waiting")
    created_at: Mapped[dt.datetime] = mapped_column(default=now)
    expires_at: Mapped[dt.datetime]  # a command that arrives late is never carried out
    finished_at: Mapped[dt.datetime | None]
    result: Mapped[dict[str, Any] | None]
