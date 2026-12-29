<!-- Written by scripts/docs.py. Change the source instead. -->

# Python SDK

`pip install -e .` in a copy of the project, or the Python of an installed release. It needs nothing but Python 3.12 to talk to the runtime on the same computer.

```python
"""Puts the orange block on the second shelf, with any arm."""
# For: RoboticArm

from yantrastack import App

app = App()
robot = app.robot()
task = robot.tasks.pick_and_place(object_id="orange_block", destination="shelf_2")
app.on_stop(task.cancel)

plan = task.plan()  # checks reach, limits and collisions; nothing moves
if not plan.valid:
    raise SystemExit(f"{robot.id} cannot do this: {plan.reason}")
app.log(f"This should take {plan.duration_s:.1f} s")

result = task.run(simulation=robot.simulated)
app.log(str(result))
```

More examples: [examples/console](../../examples/console/), [examples/apps](../../examples/apps/).

## Robot

Any device: an arm, a mobile base, or a board with one sensor.

|  |  |
|---|---|
| `Robot(runtime: Runtime, info: Json)` |  |
| `connect(device: str, runtime: Runtime \| None = None) -> Robot` | A registered device by its name. Connects it first if necessary. |
| `discover(runtime: Runtime \| None = None) -> list[Json]` | Registered devices, and boards and cameras that are not in use yet. |
| `simulated` | Whether it is a simulation and not hardware. |
| `info` | What the device says about itself: vendor, model, versions, calibration and frames. |
| `interfaces` | What kind of device this is, such as RoboticArm, Camera or Battery. |
| `driver` | The name of its driver. |
| `config` | The settings with which it was registered. |
| `refresh() -> Json` | Fetch the newest description of the device. |
| `status() -> Json` | Connection, health, fault, and until when it is armed. |
| `capabilities() -> list[str]` | The names of the operations it offers. |
| `describe(capability: str) -> Json` | One operation with its parameters, units and limits. |
| `read(*channels: str) -> Json` | Current state, for example `robot.read("sensors")`. |
| `query(what: str, /, **params: Any) -> Any` | Something larger or rarer than the state, for example `robot.query("camera")` or `robot.query("locations")`. |
| `subscribe(listener: Callable[[Json], None], hz: float = 5) -> Subscription` | Call `listener` with the current state, up to `hz` times a second. |
| `lease(ttl_s: int = 60, resource: str = "motion") -> None` | Keep other applications off this robot between tasks. |
| `release(resource: str = "motion") -> None` | Give it back before the time of the lease is over. |

## Robot.tasks

Builds tasks from the robot's capabilities: `arm.pick_and_place` is `tasks.pick_and_place`.

|  |  |
|---|---|
| `Tasks(robot: Robot)` |  |
| `create(capability: str, *, timeout_s: float = 60, priority: int = 0, on_busy: str = "queue", while_connected: bool = False, **args: Any) -> Task` | With `while_connected`, the task is cancelled when this program ends or its connection breaks. |

## Task

One operation on one robot. Nothing is sent until it is planned or run.

|  |  |
|---|---|
| `Task(robot: Robot, capability: str, args: Json, *, timeout_s: float = 60, priority: int = 0, on_busy: str = "queue", while_connected: bool = False)` |  |
| `create() -> str` | Enter this task in the runtime without starting it, and return its number. `start` and `run` do this by themselves. |
| `plan() -> Plan` | Ask the device to check this task without moving anything. A task that was only planned leaves no trace. |
| `start(*, simulation: bool = True) -> Task` | Start without waiting. Hardware must be confirmed with `simulation=False`. |
| `run(*, simulation: bool = True, on_progress: Callable[[float, str], None] \| None = None) -> Result` | Start and wait for the end. Refusals raise; a run that fails is returned as a Result. |
| `arun(*, simulation: bool = True) -> Result` | `run` for asyncio. |
| `wait(timeout_s: float \| None = None) -> Result` | Wait for the end of a task that was started. After `timeout_s` it raises TimeoutError, and the task goes on. |
| `steer(**set_points: Any) -> None` | Update what a running task aims for, for example `task.steer(speed=Quantity(0.3, "m/s"), turn_rate=Quantity(0, "rad/s"))`. Only for capabilities that declare `steering`. Repeat it several times a second, even when nothing changes: the device stops as soon as the updates stop. |
| `status() -> Json` | The task as the runtime sees it: state, stage, progress, and every change of its state. |
| `cancel() -> None` | Ask for a controlled stop and return at once; `wait` tells when it is over. This is not an emergency stop. |
| `pause() -> None` | Hold the task, if the operation can pause. |
| `resume() -> None` | Let a paused task go on. |

## Plan

What the device intends to do. `basis` identifies the scene and calibration it relies on.

|  |  |
|---|---|
| `reason` | All problems in one sentence, or an empty text. |
| `valid: bool` | Whether the device can do it as things are now. |
| `issues: list[Json]` | Code and message of each problem. |
| `duration_s: float \| None` | How long it should take, if the device can tell. |
| `basis: str` | A start with this plan is refused if the scene has changed since. |
| `data: Json` | Everything the device answered, such as the path. |

## Result

How a task ended.

|  |  |
|---|---|
| `ok` | Whether it completed. |
| `raise_for_state() -> Result` | Raise the error of a task that did not complete. Otherwise return this result. |
| `from_json(task: Json) -> Result` | From a task as the runtime describes it. |
| `task_id: str` |  |
| `state: str` | Completed, failed, cancelled or faulted. |
| `simulated: bool` | Whether it happened in a simulation. |
| `data: Any` | What the operation returned. |
| `error: Json \| None` | Code, message and details if it did not complete. |
| `duration_s: float \| None` | From start to end. |

## App

What an installed application gets from the runtime: `args`, its robot, the folder `data_dir`, and the wish to stop.

|  |  |
|---|---|
| `App()` |  |
| `runtime` | The session of this run. It has the permissions that the manifest asks for. |
| `robot(device: str \| None = None) -> Robot` | The robot this application was started with. |
| `log(message: str, **fields: Any) -> None` | Write a line into the log of the application, as JSON if there are fields. |
| `on_stop(fn: Callable[[], None]) -> Callable[[], None]` | Call `fn` when the application is asked to stop, for example `app.on_stop(task.cancel)`. |
| `sleep(seconds: float) -> bool` | Wait, and return False as soon as the application is asked to stop. |

## Runtime

A session with yantrad. Safe to use from several threads.

|  |  |
|---|---|
| `Runtime(socket_path: str \| os.PathLike[str] \| None = None, token: str \| None = None, *, act_as: tuple[str, str] \| None = None)` |  |
| `submit(method: str, **params: Any) -> Future[Any]` | Send a request and return its future. |
| `call(method: str, _timeout: float \| None = 60, **params: Any) -> Any` | Send a request and wait for its answer. Raises the error that the runtime reports. |
| `acall(method: str, **params: Any) -> Any` | `call` for asyncio. |
| `on(topic: str, listener: Listener) -> Subscription` | Call `listener` for every event whose topic matches, for example `task.*`. |
| `watch(device: str, listener: Listener, hz: float = 5) -> Subscription` | Call `listener` with the device's state, up to `hz` times a second. |
| `events(topic: str = "*") -> Iterator[Iterator[Json]]` | Iterate over events: `with runtime.events("task.*") as events: for e in events: ...` Raises `ConnectionFailed` when the runtime stops, so that nobody waits for events that cannot come. |
| `states(device: str, hz: float = 5) -> Iterator[Iterator[Json]]` | Iterate over the state of a device as it changes, up to `hz` times a second. Ends like `events`. |
| `closed` | Whether the connection has ended. |
| `close() -> None` | End the session. |

## Subscription

A stream of events or telemetry. Close it, or use it in a `with` block.

|  |  |
|---|---|
| `Subscription(runtime: Runtime, stream: int)` |  |
| `close() -> None` | End the stream. |

## Quantity

A value with its unit, and for positions the frame in which it is measured.

|  |  |
|---|---|
| `to(unit: str) -> Quantity` | Convert explicitly, for example `millimetres([300, 0, 20], "world").to("m")`. |
| `to_json() -> dict[str, Any]` | As it is sent and stored. |
| `value: float \| tuple[float, ...]` |  |
| `unit: str` | Such as m, rad or m/s. |
| `frame: str \| None` | Such as world or map. |

## Units

`metres(value, frame="")`, `millimetres(value, frame="")`, `radians(value)` and `degrees(value)` make a `Quantity`. Nothing converts on its own; `quantity.to("m")` does it where you can see it.

## Errors

Every error has `code`, `message` and `details`. Match on the class or the code, never on the text.

| Class | Meaning |
|---|---|
| `YantraError` |  |
| `ConnectionFailed` | The runtime cannot be reached. |
| `PermissionDenied` | This session may not do that. |
| `InvalidArguments` | An argument is missing, out of range, or in the wrong unit or frame. |
| `DeviceUnavailable` | The device is unknown, offline or faulted. |
| `ResourceBusy` | Another task or application owns the machine. |
| `SafetyRefused` | Physical motion is not allowed right now. |
| `TaskRefused` | The device cannot do this task, for example because the target is out of reach. |

Which class a code belongs to:

| Class | Codes |
|---|---|
| `ConnectionFailed` | `RUNTIME_STOPPED`, `RUNTIME_UNREACHABLE`, `UNAUTHENTICATED` |
| `DeviceUnavailable` | `CONNECTION_LOST`, `DEVICE_OFFLINE`, `DISCONNECTED`, `DRIVER_EXITED`, `DRIVER_TIMEOUT`, `INCOMPATIBLE_DEVICE`, `INCOMPATIBLE_DRIVER`, `UNKNOWN_DEVICE` |
| `InvalidArguments` | `CHOOSE_ONE`, `FRAME_MISMATCH`, `INVALID_REQUEST`, `MISSING_PARAM`, `NOT_ALLOWED`, `OUT_OF_RANGE`, `TYPE_MISMATCH`, `UNIT_MISMATCH`, `UNIT_REQUIRED`, `UNKNOWN_PARAM`, `UNSUPPORTED_CAPABILITY` |
| `PermissionDenied` | `PERMISSION_DENIED`, `PERMISSION_NOT_GRANTABLE` |
| `ResourceBusy` | `RESOURCE_BUSY`, `RESOURCE_LEASED` |
| `SafetyRefused` | `CALIBRATION_CHANGED`, `HARDWARE_NOT_CONFIRMED`, `NOT_ARMED`, `NOT_CALIBRATED`, `NOT_COMMISSIONED`, `PHYSICAL_MOTION_DISABLED`, `STALE_COMMAND`, `STALE_PLAN` |
| `TaskRefused` | `COLLISION`, `INVALID_PLAN`, `JOINT_LIMIT`, `LOCATION_OCCUPIED`, `NO_PATH`, `OUTSIDE_WORKSPACE`, `OUT_OF_REACH`, `UNKNOWN_LOCATION`, `UNKNOWN_OBJECT` |

## Writing drivers

`yantrastack.driver`, described with an example in [driver development](../driver-development.md).

### Driver

Base class. Override what the device needs; the defaults suit a simple board.

Three kinds of threads call it. `validate_command` and `query` may take long and share one
thread. Each operation has a thread of its own. Everything else must answer at once, because
the runtime treats a device that is silent for too long as lost.

|  |  |
|---|---|
| `initialize(device_id: str, config: Json) -> Json` | Store the configuration and return the device descriptor. Do not touch hardware yet. |
| `descriptor() -> Json` | What the device is: `manufacturer`, `model`, versions, `simulated`, `frames`, `units`, `limits` and `calibration`. Every driver needs it. |
| `connect() -> Json \| None` | Open the device. Return any descriptor fields read from it, such as its firmware version. |
| `disconnect() -> None` | Release the device. |
| `discover_capabilities() -> list[Json]` | The operations of this device. By default all methods that are marked with `capability`. |
| `get_status() -> Json` | Health and connection. The runtime asks for it all the time, also while an operation runs. |
| `read_state(channels: list[str] \| None = None) -> Json` | Return `{"channels": {...}}`. Reading must not change the device. |
| `query(name: str, params: Json) -> Any` | Answer a question about something larger or rarer than the state, such as a picture. |
| `validate_command(capability: str, args: Json) -> Json` | Check a command without acting on it. Return `{"valid": bool, "issues": [...], "basis": str}`. |
| `execute(run: Execution) -> Any` | Run a marked operation. Return its result, or raise TaskFailed. |
| `cancel(run: Execution) -> None` | Bring an operation to a controlled stop. By default `run.check()` and `run.sleep()` end it. |
| `pause(run: Execution) -> None` | Hold an operation that can pause. By default this clears `run.running`. |
| `resume(run: Execution) -> None` | Let it go on. |
| `shutdown() -> None` | The runtime ends this driver. Leave the device at rest. |
| `emit(name: str, data: Any = None, severity: str = "info") -> None` | Report an event, such as a pressed button. |
| `report_lost(reason: str) -> None` | Say that contact with the device has been lost. The runtime ends what runs on it. |

### Execution

Handed to a running operation.

|  |  |
|---|---|
| `progress(fraction: float, stage: str = "") -> None` | Call as often as you like. It reports each new stage, and otherwise ten times a second. |
| `steer(set_points: Json, life_s: float) -> None` | Called by the kit when new set-points arrive. |
| `wanted() -> Json \| None` | The newest set-points of an operation that is steered. None once they are too old: bring the device to a stop then. |
| `check() -> None` | Call this often. It stops a cancelled operation. |
| `sleep(seconds: float) -> None` | Wait, and stop at once when the operation is cancelled. |
| `task: str` |  |
| `capability: str` |  |
| `args: Json` | Checked against the declared parameters. |
| `basis: str` | What the plan relied on. |
| `cancelled: threading.Event` | Set when it has to stop. |
| `running: threading.Event` | Cleared while it is paused. |
| `updates: int` | How many set-points have arrived. |

### capability

```python
capability(name: str, *, motion: bool, params: Json | None = None, exclusive: Sequence[str] = (), one_of: Sequence[Sequence[str]] = (), pausable: bool = False, steering: Json | None = None, steering_timeout_ms: int = 300, description: str = "") -> Callable[[Callable[..., Any]], Callable[..., Any]]
```

Declare an operation. `motion` states whether it can move hardware.

`steering` names parameters that the sender keeps updating while the operation runs. The operation
reads them with `run.wanted()`, which returns None when no update has come for `steering_timeout_ms`.

### value

```python
value(channel_value: Any, unit: str, frame: str | None = None, **extra: Any) -> Json
```

A measured or commanded quantity as it appears in device state.

### refuse

```python
refuse(code: str, message: str, **details: Any) -> Json
```

The answer to a command that cannot be carried out.

### serve

```python
serve(driver: Driver | Callable[[Json], Driver]) -> None
```

Run the driver until the runtime ends it. The last line of every driver.
