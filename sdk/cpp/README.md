# YantraStack for C++

Runs the same application on different robots, from C++20. It talks to `yantrad` on the same computer over its Unix socket. The only dependency is the JSON header that comes with it.

```cpp
#include <yantra/yantra.hpp>

auto robot = yantra::Robot::connect("sim-arm-01");
auto task = robot.task("arm.pick_and_place", {{"object_id", "orange_block"}, {"destination", "shelf_2"}});

const auto plan = task.plan();  // nothing moves
if (plan.valid) {
  const auto result = task.run({.simulation = true});
  std::puts(result.state.c_str());  // completed, failed, cancelled or faulted
}
```

## Build and use

`make build` compiles the library, its examples and its tests. To use it in another project:

```sh
cmake -S sdk/cpp -B build/cpp && cmake --build build/cpp && cmake --install build/cpp --prefix /opt/yantra
```

```cmake
find_package(YantraSDK 0.3 REQUIRED)       # with -DCMAKE_PREFIX_PATH=/opt/yantra
target_link_libraries(my_app PRIVATE yantra::sdk)
```

## What there is

| You want to | Use |
|---|---|
| Open a robot, an arm, a rover or a board | `yantra::Robot::connect(id)` |
| Know what it can do | `robot.capabilities()`, `robot.describe("arm.move_to")` |
| Read its state | `robot.read({"sensors"})`, `robot.query("locations")` |
| Follow its state | `auto s = robot.watch(listener, hz)`. It ends when `s` is destroyed |
| Move it | `robot.task(capability, args)`, then `plan()` and `run()` |
| Stop a task | `task.cancel()`, also from a listener |
| Keep others off it | `robot.lease(seconds)`, `robot.release()` |
| Follow events | `runtime.on("task.*", listener)` |
| Write an installed application | `yantra::App`, with `runtime: native` in `yantra.yaml` |

A `Runtime` may be used from several threads. Listeners run on one background thread, in order.

## Good to know

- **Keep the reply before you loop over a part of it.** In C++20, `for (auto& x : robot.read().at("sensors").items())` reads freed memory, because the reply is a temporary. Write `const auto state = robot.read();` first.
- Quantities carry their unit: `yantra::metres({0.1, 0, 0.2}, "world")`. A wrong unit is refused. `yantra::convert` converts on purpose.
- Errors are thrown as `yantra::Error` with a `code`, or as one of its classes such as `SafetyRefused`. A task that starts and then fails does not throw. Look at `result.state`, or call `result.raise()`.
- `run()` refuses hardware unless `simulation` is false. `cancel()` is a controlled stop and does not replace an emergency stop.
