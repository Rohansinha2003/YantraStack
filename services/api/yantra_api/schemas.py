"""Shapes of requests and replies, as published in the OpenAPI document."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

Json = dict[str, Any]
Role = Literal["viewer", "operator", "admin"]


class Out(BaseModel):
    """A reply. Fields with a default are always sent, and described as such."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class Open(BaseModel):
    """The runtime may add fields in a newer version. They are passed on."""

    model_config = ConfigDict(extra="allow", json_schema_serialization_defaults_required=True)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Requests ---

class Login(Strict):
    name: str = Field(max_length=64)
    password: str = Field(max_length=1000)


class Code(Strict):
    code: str = Field(max_length=200)


class NewToken(Strict):
    label: str = Field(min_length=1, max_length=100)
    role: Role = "viewer"
    days: int = Field(90, ge=1, le=365)


class NewUser(Strict):
    name: str = Field(max_length=64)
    password: str = Field(max_length=1000)
    role: Role = "viewer"


class ChangeUser(Strict):
    role: Role | None = None
    password: str | None = Field(None, max_length=1000)
    disabled: bool | None = None


class NewPassword(Strict):
    current: str = Field("", max_length=1000, description="Empty if no password was set yet.")
    new: str = Field(max_length=1000)


class Retention(Strict):
    """Days."""

    readings: int = Field(ge=1, le=3650)
    telemetry: int = Field(ge=1, le=3650)
    events: int = Field(ge=1, le=3650)
    tasks: int = Field(ge=1, le=3650)
    audit: int = Field(ge=30, le=3650)


class NewDevice(Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    driver: str
    config: Json = {}
    auto_connect: bool = True


class InstallFirmware(Strict):
    """Writing replaces the program on the board, so the person has to say so."""

    board: str
    version: str
    confirm: Literal[True]


class Arm(Strict):
    ttl_s: int = Field(60, ge=5, le=3600)


class Commissioning(Strict):
    """Statements by a person who has checked the machine. All of them are needed."""

    approved_by: str = Field(min_length=2, max_length=100)
    emergency_stop_tested: Literal[True]
    limits_reviewed: Literal[True]
    risk_assessment_done: Literal[True]
    notes: str = Field("", max_length=2000)


class NewTask(Strict):
    device: str
    capability: str
    args: Json = {}
    timeout_s: float = Field(120, gt=0, le=86400)
    on_busy: Literal["queue", "reject"] = "queue"


class StartTask(Strict):
    simulation: bool = Field(description="True for a simulated device, false for hardware. A mismatch is refused.")
    basis: str = Field("", description="From the plan that was reviewed. The start is refused if the scene has changed since.")
    issued_at: int | None = Field(None, description="When the person pressed start, in ms since 1970. Old requests are refused.")


class SteerTask(Strict):
    set_points: Json = Field(description="As the capability describes under `steering`, for example a speed and a turn rate.")
    issued_at: int = Field(description="When they were decided, in ms since 1970 by the clock of this computer. Set-points older than `steering.timeout_ms` are refused.")


class CheckTask(Strict):
    device: str
    capability: str
    args: Json = {}


class RunTask(NewTask):
    simulation: bool = Field(description="True for a simulated device, false for hardware. A mismatch is refused.")


class Lease(Strict):
    ttl_s: int = Field(60, ge=1, le=3600)


class StartApp(Strict):
    device: str = ""
    args: Json = {}


class InstallApp(Strict):
    version: str | None = None


class Setting(Strict):
    value: Any


class RunCode(Strict):
    code: str = Field(max_length=200_000)
    device: str = ""
    permissions: list[str] = Field(default=["devices.read", "tasks.read", "tasks.run", "tasks.cancel", "resources.lease"], max_length=20)
    args: Json = {}


Provider = Literal["offline", "claude", "local"]


class NewProposal(Strict):
    device: str
    text: str = Field(min_length=1, max_length=2000)
    provider: Provider | Literal[""] = Field("", description="Who interprets the words. Empty for the one chosen in the settings.")


class Decide(Strict):
    simulation: bool = Field(description="True for a simulated device, false for hardware. A mismatch is refused.")


class AiSettings(Strict):
    provider: Provider = "offline"
    claude_model: str = Field("claude-opus-5-6", min_length=1, max_length=100)
    local_url: str = Field("http://127.0.0.1:11434/v1", max_length=300)
    local_model: str = Field("", max_length=200)
    share_picture: bool = Field(False, description="Also send the camera picture to the provider.")


class Secret(Strict):
    secret: str = Field(min_length=8, max_length=1000)


class Benchmark(Strict):
    version: str = ""
    device: Literal["cpu", "gpu"] = "cpu"
    runs: int = Field(200, ge=20, le=2000)


Allow = Literal["watch", "stop", "operate"]


class JoinFleet(Strict):
    """Sent by a computer that wants to be part of this fleet."""

    code: str = Field(max_length=20, description="Shown once, in Studio under Fleet or by `yantra fleet code`.")
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,62}$")
    public_key: str = Field(max_length=100, description="Ed25519, base64. Every later request is signed with its private half.")
    platform: str = Field("", max_length=200)
    version: str = Field("", max_length=40)
    allow: Allow = Field("stop", description="What its owner lets the fleet do there.")


class Permit(Strict):
    allow: Allow


class FleetCommandIn(Strict):
    method: Literal["stop_all", "tasks.cancel", "tasks.run", "apps.start", "apps.stop", "devices.connect", "devices.disconnect", "devices.disarm"]
    params: Json = {}
    lasts_s: int = Field(15, ge=5, le=300, description="If the computer cannot be reached within this time, it is never carried out.")


# --- Replies ---

class Me(Out):
    name: str
    role: Role
    kind: str


class UserOut(Out):
    name: str
    role: Role
    disabled: bool
    has_password: bool
    created_at: dt.datetime
    last_login_at: dt.datetime | None


class TokenOut(Out):
    id: str
    kind: str
    label: str
    role: Role
    created_at: dt.datetime
    expires_at: dt.datetime
    last_used_at: dt.datetime | None
    current: bool


class CreatedToken(Out):
    token: str = Field(description="Shown once. Only a hash is stored.")
    id: str
    label: str
    role: Role


class Param(Open):
    """One argument: of a capability, an application or a driver's settings."""

    type: Literal["number", "integer", "boolean", "string", "vector3", "numbers"]
    unit: str | None = None
    frame: str | None = None
    required: bool = False
    help: str | None = None
    min: float | list[float] | None = None
    max: float | list[float] | None = None
    length: int | None = None
    enum: list[str | float] | None = None
    default: str | float | bool | None = None  # only arguments of applications have one


class Steering(Open):
    """What can be updated while the operation runs. The machine stops when no update has come for `timeout_ms`."""

    params: dict[str, Param]
    timeout_ms: int
    one_of: list[list[str]] = []


class Capability(Open):
    name: str
    description: str
    physical_motion: bool
    exclusive: list[str]
    params: dict[str, Param]
    pausable: bool = False
    one_of: list[list[str]] = []  # exactly one of each group has to be given
    steering: Steering | None = None


class DriverOut(Open):
    name: str
    version: str
    publisher: str
    description: str
    runtime: str
    protocol: int
    simulated: bool
    compatible: bool
    problems: list[str]
    interfaces: list[str]
    capabilities: list[str]
    platforms: list[str] = []
    config: dict[str, Param] = {}
    devices: list[str]
    path: str


class PortMatch(Out):
    driver: str
    name: str


class PortOut(Open):
    """A USB serial port or a camera, the drivers that may fit, and the device that already uses it."""

    kind: Literal["serial", "camera"]
    path: str
    product: str | None = None
    matches: list[PortMatch]
    device: str | None


class Fault(Open):
    code: str
    message: str


class DeviceOut(Open):
    id: str
    driver: str
    driver_version: str | None
    interfaces: list[str]
    simulated: bool
    link: Literal["offline", "starting", "online", "faulted", "reconnecting"] | str
    descriptor: Json | None
    capabilities: list[Capability]
    status: Json | None
    config: Json
    auto_connect: bool
    commissioning: Json | None
    fault: Fault | None
    last_seen_at: int | None
    armed_until: int | None
    armed_by: str | None


class TaskError(Open):
    code: str
    message: str
    details: Json = {}


class Transition(Out):
    seq: int
    from_state: str
    to_state: str
    reason: str
    at: int


class PlanOut(Open):
    """What the device answered. Its driver may add more, such as `tool_path` and `stages`."""

    valid: bool
    issues: list[Json] = Field([], description="Why it is not possible: code, message and the argument it is about.")
    basis: str = Field("", description="Identifies the scene that was looked at. Give it when starting, and a changed scene is refused.")
    duration_s: float | None = None


class TaskOut(Open):
    id: str
    device: str
    capability: str
    owner: str
    state: Literal["created", "validating", "queued", "running", "paused", "completed", "failed", "cancelled", "faulted"]
    simulated: bool
    stage: str
    progress: float
    args: Json
    plan: Json | None
    result: Any | None
    error: TaskError | None
    created_at: int
    started_at: int | None
    finished_at: int | None
    timeout_ms: int
    transitions: list[Transition] | None = Field(None, description="The course of the task. Only when one task is requested.")


class Requires(Open):
    """What a machine must have for an application."""

    capabilities: list[str] = []
    interfaces: list[str] = []


class AppManifest(Open):
    title: str = ""
    description: str = ""
    publisher: str
    permissions: list[str]
    args: dict[str, Param] = {}
    requires: Requires = Requires()
    signed_by: str | None = None


class AppRun(Open):
    id: str
    device: str
    pid: int
    started_at: int
    memory_bytes: int
    memory_limit_bytes: int
    cpu_seconds: float


class AppOut(Open):
    name: str
    version: str
    state: str
    manifest: AppManifest
    installed_at: int
    run: AppRun | None = None


class Exit(Open):
    text: str


class RunDetails(Open):
    device: str | None = None
    exit: Exit | None = None
    peak_memory_bytes: int | None = None


class RunRecord(Open):
    id: str
    version: str
    started_at: int
    finished_at: int | None
    outcome: str | None
    details: RunDetails


class AppDetail(AppOut):
    runs: list[RunRecord]
    versions: list[str] = Field(description="Installed versions, oldest first. An earlier one can be used again.")


class PackageOut(Out):
    name: str
    version: str
    title: str
    description: str
    publisher: str
    permissions: list[str]
    requires: Requires
    source: Literal["bundled", "registry"]
    signed_by: str | None
    installed_version: str | None


class FirmwareOut(Out):
    board: str
    processor: str
    version: str
    sha256: str
    signed_by: str
    source: str


class EventOut(Out):
    id: int
    at: dt.datetime
    topic: str
    severity: str
    source: str
    data: Json


class EventPage(Out):
    items: list[EventOut]
    next: int | None = Field(description="Pass as 'before' to get the next page.")


class AuditOut(Out):
    id: int
    at: dt.datetime
    actor: str
    action: str
    target: str
    outcome: str
    details: Json


class AuditPage(Out):
    items: list[AuditOut]
    next: int | None


class TaskPage(Out):
    items: list[TaskOut]
    next: str | None


class Point(Out):
    at: dt.datetime
    value: float
    low: float
    high: float


class Series(Out):
    name: str
    unit: str
    quality: str = ""
    points: list[Point]


class Health(Out):
    ok: bool
    runtime: bool
    database: bool


class Online(Open):
    online: int
    total: int


class Active(Open):
    active: int


class SafetyState(Open):
    physical_motion_allowed: bool
    armed: list[str] = Field(description="Machines that may move now.")


class RuntimeStatus(Open):
    version: str
    pid: int
    started_at: int
    uptime_s: float
    memory_bytes: int
    cpu_seconds: float
    devices: Online
    tasks: Active
    safety: SafetyState


class HostLoad(Out):
    cpu_percent: float
    memory_used_bytes: int
    memory_total_bytes: int
    disk_free_bytes: int
    disk_total_bytes: int
    network_sent_bytes: int
    network_received_bytes: int


class Platform(Out):
    name: str
    system: str
    release: str
    machine: str
    python: str


class DatabaseState(Out):
    engine: str
    behind: str = Field(description="Why the history is not up to date. Empty when it is.")


class SystemOut(Out):
    version: str
    runtime: RuntimeStatus | None = Field(description="None when the runtime is not running.")
    host: HostLoad
    platform: Platform
    database: DatabaseState
    studio: bool


class Check(Out):
    check: str
    result: Literal["ok", "warn", "fail", "skip"]
    message: str = ""


class SettingOut(Open):
    key: str
    value: Any
    help: str


class Interface(Out):
    name: str
    up: bool
    addresses: list[str]
    speed_mbps: int | None = Field(None, description="As the operating system reports it. Many wireless adapters report nothing.")


class NetworkOut(Out):
    name: str = Field(description="The name of this computer.")
    address: str = Field(description="Where this service was reached for this request.")
    only_this_computer: bool
    interfaces: list[Interface]


class StoragePart(Out):
    name: Literal["history", "logs", "applications", "models", "backups", "other"]
    bytes: int


class StorageOut(Out):
    folder: str
    parts: list[StoragePart]
    disk_free_bytes: int
    disk_total_bytes: int
    retention_days: Retention


class ProviderOut(Out):
    name: Provider
    title: str
    ready: bool
    note: str
    sends: str = Field(description="What leaves this computer.")


class CredentialOut(Out):
    name: str
    title: str
    stored: bool
    stored_by: str | None
    stored_at: dt.datetime | None


class Quantity(Out):
    value: Any
    unit: str
    frame: str = ""


class ObjectOut(Open):
    label: str
    colour: str
    shape: str
    confidence: float = Field(description="How well colour and outline fit, from 0 to 1. Not a probability.")
    box: list[int] = Field(description="x, y, width and height in the picture")
    position: Quantity
    size: Quantity


class SeenObject(ObjectOut):
    model_says: str | None
    model_score: float | None


class SeenOut(Out):
    device: str
    camera: str
    simulated: bool
    depth: bool = Field(description="Whether the camera measures distance. Without it nothing can be located, and no objects are looked for.")
    width: int
    height: int
    image: str = Field(description="JPEG, base64")
    objects: list[SeenObject]
    detect_ms: float
    classify_ms: float | None


class TrackOut(ObjectOut):
    id: int
    hidden_s: float = Field(description="How long it has not been seen. Its position is then an expectation.")
    seen_for_s: float
    velocity: Quantity


class TracksOut(Out):
    device: str
    camera: str
    simulated: bool
    time_s: float
    tracks: list[TrackOut]


class StepOut(Out):
    action: str
    capability: str
    args: Json
    text: str
    object: str
    place: str
    plan: Json | None
    rehearsal: Json | None
    task: str | None
    state: str
    result: Any | None
    error: TaskError | None
    duration_s: float | None
    confirmed: bool | None = Field(description="Whether the camera sees the object at its place afterwards. Null when it cannot tell.")


class ProposalOut(Open):
    id: str
    at: int
    text: str
    device: str
    simulated: bool
    provider: str
    asked_by: str
    state: Literal["ready", "question", "answered", "impossible", "running", "completed", "failed", "rejected", "expired"]
    message: str
    seen: list[Json]
    steps: list[StepOut]
    rehearsed: bool
    approved_by: str
    approved_at: int | None
    finished_at: int | None
    report: str


class ModelOut(Open):
    name: str
    version: str
    title: str
    description: str = ""
    task: str
    labels: list[str] = []
    license: str
    training: Json
    measured: Json = {}
    source: Literal["bundled", "added"]
    signed_by: str | None
    bytes: int


class AiHardware(Out):
    cpu: bool
    gpu: bool
    gpu_provider: str | None
    onnxruntime: str | None


class BenchmarkOut(Out):
    device: str
    provider: str
    runs: int
    first_ms: float
    median_ms: float
    p95_ms: float


class Done(Out):
    done: str


class BackupOut(Out):
    name: str
    size_bytes: int
    created_at: int
    reason: str
    version: str


class LastUpdate(Out):
    version: str | None
    now: str | None
    ok: bool
    error: str | None
    at: int


class UpdatesOut(Out):
    version: str
    source_checkout: bool
    managed: bool  # the system installs, restarts and checks by itself
    working: bool = False
    current: str | None = None
    previous: str | None = None
    last: LastUpdate | None = None


class UpdateStarted(Out):
    version: str | None
    previous: str | None = None
    working: bool


# --- Fleet ---

class Membership(Out):
    """What this computer reports to, if it is a member of another computer's fleet."""

    hub: str
    hub_name: str
    name: str = Field(description="The name of this computer in that fleet.")
    allow: Allow
    connected: bool
    last_contact_at: int | None
    message: str


class FleetOut(Out):
    membership: Membership | None
    certificate: str | None = Field(description="SHA-256 of the certificate of this service. A computer that joins checks it.")
    reachable: bool = Field(description="False if this service only listens for this computer itself.")


class FleetCode(Out):
    code: str
    expires_at: dt.datetime


class NodeOut(Out):
    id: str
    name: str
    local: bool
    platform: str
    version: str
    allow: Allow
    problem: str
    online: bool = Field(description="It reported within the last 20 seconds.")
    last_seen_at: dt.datetime | None
    enrolled_at: dt.datetime


class NodeSummary(NodeOut):
    devices: int
    hardware: int = Field(description="Devices that are not simulated.")
    online_devices: int
    faulted: int
    armed: int
    active_tasks: int


class NodeDevice(Out):
    id: str
    driver: str
    model: str
    manufacturer: str
    simulated: bool
    link: str
    health: str
    armed_until: dt.datetime | None
    capabilities: list[Capability]


class NodeApp(Out):
    name: str
    version: str
    title: str
    state: str


class NodeTask(Out):
    id: str
    device: str
    capability: str
    owner: str
    state: str
    simulated: bool
    created_at: dt.datetime
    finished_at: dt.datetime | None
    error: str | None


class FleetCommandOut(Out):
    id: str
    method: str
    params: Json
    requested_by: str
    state: Literal["waiting", "delivered", "done", "refused", "expired", "unanswered"] = Field(description="'unanswered': it was handed over, and nobody knows whether it was carried out.")
    created_at: dt.datetime
    expires_at: dt.datetime
    finished_at: dt.datetime | None
    result: Json | None


class NodeDetail(Out):
    computer: NodeOut
    devices: list[NodeDevice]
    apps: list[NodeApp]
    tasks: list[NodeTask]
    events: list[EventOut]
    commands: list[FleetCommandOut]
    measurements: dict[str, float]


class Joined(Out):
    node: str
    hub: str
    now: int


# What members send. Devices and tasks have the form that the runtime gives them, so they are checked against its
# description and passed on unchanged.

def _like(model: type[BaseModel]) -> Callable[[list[Json]], list[Json]]:
    def check(rows: list[Json]) -> list[Json]:
        for row in rows:
            model.model_validate(row)
        return rows
    return check


class ReportedStatus(Open):
    version: str = Field(max_length=40)


class ReportedEvent(Strict):
    id: int
    at: int
    topic: str = Field(max_length=64)
    severity: str = Field(max_length=16)
    source: str
    data: Json


class ReportedAudit(Strict):
    id: int
    at: int
    actor: str
    action: str = Field(max_length=64)
    target: str
    outcome: str = Field(max_length=64)
    details: Json


class Measurement(Strict):
    metric: str = Field(max_length=64)
    value: float
    at: int


class FleetReport(Strict):
    allow: Allow
    platform: str = Field(max_length=200)
    problem: str = Field("", max_length=200)
    status: ReportedStatus | None = None
    devices: Annotated[list[Json], AfterValidator(_like(DeviceOut))] | None = Field(None, description="As from `devices`. Only when something changed.")
    drivers: Annotated[list[Json], AfterValidator(_like(DriverOut))] | None = Field(None, description="As from `drivers`. Only when something changed.")
    apps: Annotated[list[Json], AfterValidator(_like(AppOut))] | None = Field(None, description="As from `apps`. Only when something changed.")
    tasks: Annotated[list[Json], AfterValidator(_like(TaskOut))] = Field([], description="As from `tasks`: those that began, changed or ended.")
    events: list[ReportedEvent] = []
    audit: list[ReportedAudit] = []
    telemetry: list[Measurement] = []


class Synced(Out):
    event_cursor: int
    audit_cursor: int
    now: int


class CommandResult(Strict):
    id: str
    state: Literal["done", "refused", "expired"]
    result: Json


class CollectCommands(Strict):
    results: list[CommandResult] = Field([], max_length=50)
    wait_s: float = Field(0, ge=0, le=25)


class CollectedCommand(Out):
    id: str
    method: str
    params: Json
    by: str
    expires_at: int


class CollectedCommands(Out):
    commands: list[CollectedCommand]
    now: int
