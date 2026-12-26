# YantraStack for TypeScript

Runs the same application on different robots, from Node 22 or a browser. It talks to the YantraStack service (`yantra studio` starts it) and has no dependencies.

```ts
import { Yantra } from "@yantrastack/sdk";

const yantra = new Yantra({ url: "http://127.0.0.1:8787", token: process.env.YANTRA_TOKEN });
const robot = await yantra.connect("sim-arm-01");

const task = robot.tasks.pickAndPlace({ object_id: "orange_block", destination: "shelf_2" });
const plan = await task.plan();          // nothing moves
if (plan.valid) {
  const result = await task.run({ simulation: true, onProgress: (p, stage) => console.log(p, stage) });
  console.log(result.state);             // completed, failed, cancelled or faulted
}
yantra.close();
```

Make a token in Studio under Settings, Access. In a page that Studio's service delivers, leave `url` and `token` out: the session cookie is used.

## Install

The package is not on npm yet. In this repository it is a workspace: `npm install`, then `npm run build -w sdk/typescript`.

## What there is

| You want to | Use |
|---|---|
| Find devices | `yantra.discover()` |
| Open a robot, an arm, a rover or a board | `yantra.connect(id)` |
| Know what it can do | `robot.capabilities`, `robot.describe("arm.move_to")` |
| Read its state once | `robot.read("sensors")`, `robot.query("locations")` |
| Follow its state | `robot.watch(listener, { hz, channels })` |
| Move it | `robot.tasks.<action>(args)`, then `.plan()` and `.run()` |
| Stop a task | `task.cancel()`, or an `AbortSignal` in `run({ signal })` |
| Keep others off it | `robot.lease(seconds)`, `robot.release()` |
| Follow events | `yantra.stream.subscribe({ what: "events", topic: "task.*" }, listener)` |
| Call any other operation of the API | `yantra.get("/api/v1/...")` and so on, with types from the API's description |

`tasks.pickAndPlace` and `tasks.pick_and_place` are the same. A name that the robot does not offer throws `UNSUPPORTED_CAPABILITY`.

## Units

Quantities carry their unit and, for positions, their frame. Nothing is converted for you. A wrong unit is refused.

```ts
import { convert, metres, millimetres } from "@yantrastack/sdk";

robot.tasks.create("arm.move_to", { target: metres([0.1, 0, 0.2], "world") });
convert(millimetres([100, 0, 200], "world"), "m");  // on purpose
```

## Errors

Every error is a `YantraError` with a `code`. The classes are `ConnectionFailed`, `PermissionDenied`, `InvalidArguments`, `DeviceUnavailable`, `ResourceBusy`, `SafetyRefused` and `TaskRefused`. A task that starts and then fails does not throw. Look at `result.state` and `result.error`.

## Physical machines

`run()` refuses hardware unless you pass `simulation: false`. The machine must also be commissioned and armed. `cancel()` is a controlled stop. It does not replace an emergency stop.

## Tests

`npm test -w sdk/typescript` starts a private YantraStack with simulated devices and runs against it.
