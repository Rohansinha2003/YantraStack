# Writing drivers

A driver connects one kind of machine to YantraStack. It says what the machine is and what it can do, checks requests, and carries them out. It is a program of its own that the runtime starts for each device, so a driver that crashes takes nothing else with it, and adding one changes nothing in the runtime.

```bash
yantra new driver my-gripper        # a complete driver for a device that only exists in memory
yantra drivers test my-gripper      # the conformance suite
yantra drivers install my-gripper
yantra devices add gripper-1 --driver my-gripper --set start=5
yantra tasks run gripper-1 counter.add amount=20
```

Start from this working example and replace it step by step. Run the test after each step.

> A driver runs with your own permissions, not in a sandbox, because it has to reach hardware. Install only drivers that you trust.

## The two files

**`driver.json`** is what the runtime knows before it starts the driver:

```json
{
  "schema": "yantra.driver/v1",
  "name": "my-gripper",
  "version": "0.1.0",
  "publisher": "Your name",
  "description": "The two-finger gripper GR-2 over USB.",
  "runtime": "python",
  "entrypoint": "driver.py",
  "protocol": 1,
  "min_runtime": "0.3.0",
  "platforms": ["linux-arm64", "linux-x86_64"],
  "interfaces": ["Device", "Gripper"],
  "simulated": false,
  "capabilities": ["gripper.open", "gripper.close"],
  "usb": [{"vid": "2341", "pid": "0043", "name": "GR-2"}],
  "config": {
    "port": {"type": "string", "required": true, "help": "Serial port, such as /dev/ttyACM0"},
    "max_force": {"type": "number", "unit": "N", "min": 1, "max": 40, "required": true, "help": "Strongest grip"}
  }
}
```

The driver can offer only what `capabilities` names (`arm.*` is allowed). `config` is checked like the arguments of a task. `usb` lets `yantra discover` suggest the driver. `runtime: native` starts any executable file.

**`driver.py`** does the work:

```python
from yantrastack.driver import ConnectionLost, Driver, DriverError, TaskFailed, capability, refuse, serve, value


class Gripper(Driver):
    def descriptor(self):                       # what it is. No hardware is touched yet
        ...
    def connect(self):                          # open the device, raise DriverError if it does not answer
        ...
    def get_status(self):                       # about once a second
        ...
    def read_state(self, channels=None):        # measurements, without changing anything
        ...
    def validate_command(self, capability, args):
        ...

    @capability("gripper.close", motion=True, exclusive=["motion"], params={"force": {"type": "number", "unit": "N", "min": 1, "max": 40}})
    def close_fingers(self, run, force=10.0):
        """Close the gripper on whatever is between its fingers."""
        ...


if __name__ == "__main__":
    serve(Gripper())
```

## What each method does

| Method | Called | Rules |
|---|---|---|
| `descriptor` | At the start | Manufacturer, model, versions, `simulated`, frames, units, limits, calibration. Write only what you know. `"unknown"` is a good answer |
| `connect` | Once, and after a lost connection | Return what you read from the device, such as its firmware version |
| `get_status` | About once a second, also during a movement | `health` is `ok`, `warning` or `fault`, `connection` is `ok` or `lost`. Answer at once |
| `read_state` | Often | Each measurement is `value(21.5, "degC")`. A sensor that is missing is left out, not reported as zero |
| `query` | When somebody asks | Larger things: a picture, a map, the places it knows |
| `validate_command` | Before each start, and for every `plan()` | Never moves anything. Return `refuse(CODE, "A sentence with the reason.")`, or `{"valid": True, "issues": [], "basis": "..."}` |
| the marked methods | To carry out a task, in a thread of its own | Report progress, react to a cancellation, return the result |
| `disconnect`, `shutdown` | At the end | Leave the device at rest |

The runtime has already checked the types, units, frames and ranges of the arguments. `validate_command` adds what only the driver can know: reach, joint limits, collisions, a missing tool, a wrong mode. `basis` is a text of your choice that changes when the plan is no longer right, for example the number of the scene. If it is different at the start, the runtime refuses with `STALE_PLAN`.

`get_status` and `read_state` must answer at once, because a driver that is silent for 5 seconds is ended and its device counts as lost. `validate_command` and `query` may take longer. Never wait for hardware in the first two: read it in a thread, and return the newest values with their age.

## An operation

```python
@capability("gripper.close", motion=True, exclusive=["motion"], params={"force": {"type": "number", "unit": "N", "min": 1, "max": 40}})
def close_fingers(self, run, force=10.0):
    """Close the gripper on whatever is between its fingers."""
    self.port.send("CLOSE", force)
    try:
        while not self.port.resting():
            run.progress(self.port.fraction(), "Closing")
            run.sleep(0.02)                     # raises Cancelled when somebody stops it
    finally:
        self.port.send("HOLD")                  # whatever happens, it ends in a known state
    if not self.port.holds_something():
        raise TaskFailed("NOTHING_GRIPPED", "There was nothing between the fingers.")
    return {"width": value(self.port.width(), "m")}
```

- `motion=True` if it can move something. Then the rules for physical motion apply, see [safety.md](safety.md). If you are not sure, it is `True`.
- `exclusive` names what the operation needs for itself. Two operations with the same name never run at once.
- A cancelled operation has 3 seconds to come to rest and end. After that the task counts as faulted, because nobody knows what the machine does.
- `pausable=True` if it looks at `run.running` and can hold and go on.
- `steering={...}` for operations whose target is updated while they run. Read it with `run.wanted()`. It returns `None` when the updates stopped, and then the machine must stop.

### How to end

| | Means | The runtime |
|---|---|---|
| return a value | It worked | `completed` |
| `raise TaskFailed(code, message)` | It did not work, and the machine is under control | `failed` |
| `raise ConnectionLost(message)` | The machine does not answer | `faulted`, the device is lost and disarmed |
| `raise ControlLost(code, message)` | It answers, and does not do what it is told | `faulted`, the device is disarmed until a person has looked |
| any other exception | A mistake in the driver | `faulted`, with the traceback in the log |

A message is a sentence for the person in front of the machine: what is wrong, and what to do.

## Interfaces

An interface such as `RoboticArm` or `Battery` promises certain channels, queries and operations in certain units: [the list](reference/interfaces.md). Applications rely on it. Declare every interface whose promises you keep, and no other. A device may always offer more.

Use the names and units of the interfaces, and metres, radians, seconds, kilograms and newtons elsewhere. Convert at the edge of the driver, once, and test that conversion.

## The conformance suite

`yantra drivers test FOLDER` starts the driver as the runtime would and checks the manifest, the descriptor, the promises of its interfaces, that checking a command does not act, that unknown operations and tasks are refused, that its output is clean, and that it ends within 5 seconds. Operations are carried out only if they do not move hardware. The test needs the device to be connected, or something that stands in for it.

A stand-in is worth the work. The two drivers for manufacturers' robots here were written against one: [tests/standins](../tests/standins). It lets you test what you do not want to try on the machine, such as a connection that breaks during a movement.

## A driver for a machine that can hurt somebody

1. **Reading first.** Leave out every operation with `motion=True`, connect the machine, and compare what you read with its own display in several positions.
2. **Let the maker's controller do the control.** Send goals to it. Do not send torques or motor currents, and do not close a control loop over a network or from Python.
3. **The machine must stop by itself when your program is gone.** Use its watchdog or commands with a time limit. Test it by pulling the cable during a slow movement. If the machine has no such means, say so in the driver's README.
4. **Never switch something on or off that a person has to decide**: releasing brakes, confirming a protective stop, standing up.
5. **Limits come from the owner.** Speeds, workspace and payload are required settings without a default. Settings can only be changed by adding the machine again, and then it has to be commissioned again.
6. **Report the calibration** with a `status` and a `revision`. Without `calibrated` the machine cannot be armed.
7. **Write down how far it was tested**: never on a machine, only reading, or with movement, with model and firmware version. [HARDWARE_SUPPORT.md](../HARDWARE_SUPPORT.md) has the words for it.

The driver for [Universal Robots](../drivers/robotic-arms/universal-robots/README.md) shows all of this for an arm, and [Unitree](../drivers/humanoids/unitree/README.md) for robots that walk.

## In another language

The runtime and the driver exchange one JSON-RPC 2.0 message per line over standard input and output. Everything else that the driver prints belongs on standard error.

| From the runtime | Answer |
|---|---|
| `initialize {protocol, device_id, config}` | `{descriptor}` |
| `connect` | `{descriptor}`, with what was read from the device |
| `discover_capabilities` | `{capabilities}` |
| `get_status` | `{health, connection, message}` |
| `read_state {channels}` | `{timestamp_ms, channels}` |
| `query {name, params}` | anything |
| `validate_command {capability, args}` | `{valid, issues, basis}`, and what else the plan has |
| `execute {task, capability, args, basis}` | `{accepted: true}` at once |
| `cancel`, `pause`, `resume` `{task}` | `{}` at once |
| `steer {task, set_points, life_ms}` | none |
| `disconnect`, `shutdown` | `{}` |

The driver sends without being asked: `progress {task, fraction, stage}`, `done {task, outcome, result or error}` with the outcome `completed`, `failed`, `cancelled` or `faulted`, `connection {state: "lost", reason}`, `event {name, data, severity}` and `log {message}`.

An error has the code in `error.data.code`. Standard input is closed when the runtime ends: bring the machine to rest then. The formats are in [packages/schemas](../packages/schemas).
