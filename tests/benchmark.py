"""Measures how fast YantraStack is on this computer. Takes about a minute.

    make benchmark

It uses the release build, simulated machines and the test rig, and never a real device. The results are printed and
written to build/benchmarks/latest.json, together with the computer they were measured on. Numbers from another
computer, or while something else is running, say nothing about this one.
"""

from __future__ import annotations

import contextlib
import json
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import conftest
import psutil
import yantrastack as y
from conftest import COMMISSIONING, ROOT, Daemon

rows: list[dict[str, Any]] = []


def record(name: str, samples: list[float], unit: str = "ms", *, note: str = "") -> None:
    """Samples in seconds for ms, otherwise as they are."""
    values = sorted(s * 1000 if unit == "ms" else s for s in samples)
    row = {"what": name, "unit": unit, "samples": len(values), "median": statistics.median(values), "p99": values[min(len(values) - 1, int(len(values) * 0.99))], "worst": values[-1], "note": note}
    rows.append(row)
    shown = f"{row['median']:>10.2f} {unit}" + (f"   99 % below {row['p99']:.2f}, worst {row['worst']:.2f}" if len(values) > 9 else "")
    print(f"{name:<62}{shown}" + (f"   ({note})" if note else ""), flush=True)


def timed(call: Callable[[], Any], times: int) -> list[float]:
    out = []
    for _ in range(times):
        start = time.perf_counter()
        call()
        out.append(time.perf_counter() - start)
    return out


@contextlib.contextmanager
def runtime(**config: Any) -> Iterator[tuple[Daemon, y.Runtime]]:
    home = Path(tempfile.mkdtemp(prefix="yb-", dir="/tmp"))
    daemon = Daemon(home, {"runtime.heartbeat_ms": 1000, **config}).start()
    try:
        yield daemon, daemon.connect()
    finally:
        daemon.stop()
        shutil.rmtree(home, ignore_errors=True)


def core() -> None:
    starts = []
    for _ in range(10):
        home = Path(tempfile.mkdtemp(prefix="yb-", dir="/tmp"))
        begun = time.perf_counter()
        d = Daemon(home)
        d.start()
        starts.append(time.perf_counter() - begun)
        d.stop()
        shutil.rmtree(home, ignore_errors=True)
    record("Start of the runtime until it answers", starts, note="looked every 20 ms")

    with runtime() as (_, r):
        r.call("devices.add", device="rig-1", driver="test-rig")
        rig = y.Robot.connect("rig-1", r)
        r.call("config.set", key="safety.allow_physical_motion", value=True)
        r.call("devices.commission", device="rig-1", record=COMMISSIONING)
        r.call("devices.arm", device="rig-1", ttl_s=600)
        record("A question to the runtime (system.status)", timed(lambda: r.call("system.status"), 2000))
        target = {"target": {"value": [0, 0, 0.5], "unit": "m", "frame": "world"}}

        def check() -> None:
            answer = r.call("tasks.check", device="rig-1", capability="arm.move", args=target, simulation=False)
            assert answer["valid"], answer

        record("Checking a task, with the answer of the driver (tasks.check)", timed(check, 500))
        speed = {"speed": {"value": 0.1, "unit": "m/s"}, "turn_rate": {"value": 0.0, "unit": "rad/s"}}

        def follow() -> str:
            task = r.call("tasks.create", device="rig-1", capability="base.follow_velocity", args={}, simulation=False)
            r.call("tasks.start", task=task["id"], issued_at=int(time.time() * 1000))
            Daemon.until(lambda: r.call("tasks.get", task=task["id"])["state"] == "running")
            return str(task["id"])

        steered = follow()
        record("One steering command until the runtime has accepted it", timed(lambda: r.call("tasks.steer", task=steered, set_points=speed, issued_at=int(time.time() * 1000)), 500))
        r.call("tasks.cancel", task=steered)
        r.call("tasks.wait", task=steered)
        stops = []
        for _ in range(40):
            running = follow()
            begun = time.perf_counter()
            r.call("tasks.cancel", task=running)
            r.call("tasks.wait", task=running)
            stops.append(time.perf_counter() - begun)
        record("From cancelling a task until its driver has ended it", stops, note="the test rig has no mass to brake")
        with contextlib.suppress(y.YantraError):
            rig.runtime.call("devices.disarm", device="rig-1")
        r.call("devices.add", device="uno-1", driver="virtual-uno")
        y.Robot.connect("uno-1", r)
        reads = timed(lambda: r.call("devices.read", device="uno-1"), 300)
        record("Reading the last state of a board", reads)
        record("Memory of the runtime with two devices", [r.call("system.status")["memory_bytes"] / 1e6], "MB")


def tasks() -> None:
    with runtime() as (_, r):
        r.call("devices.add", device="arm", driver="sim-arm", config={"model": "scara", "speed": 0})
        arm = y.Robot.connect("arm", r)

        def one() -> None:
            done = arm.tasks.create("gripper.open").run(simulation=True)
            assert done.ok, done

        record("A whole task that does almost nothing, written to disk", timed(one, 150), note="created, checked, started and ended, each step safe against a power cut")
        for model in ("six-axis", "scara", "gantry"):
            name = f"sim-{model}"
            r.call("devices.add", device=name, driver="sim-arm", config={"model": model, "speed": 0})
            robot = y.Robot.connect(name, r)
            plans, moves, seconds = [], [], []
            for shelf in ("shelf_2", "shelf_1", "shelf_2"):
                task = robot.tasks.pick_and_place(object_id="orange_block", destination=shelf)
                begun = time.perf_counter()
                plan = task.plan()
                plans.append(time.perf_counter() - begun)
                assert plan.valid, plan.issues
                begun = time.perf_counter()
                done = task.run(simulation=True)
                moves.append(time.perf_counter() - begun)
                assert done.ok, done
                seconds.append(plan.duration_s / moves[-1])
            record(f"Planning a pick and place without collisions, {model}", plans)
            record(f"Speed of the simulation compared with real time, {model}", seconds, "x")


def service() -> None:
    from serve import Computer

    computer = Computer([{"device": "uno-1", "driver": "virtual-uno", "config": {}}, {"device": "rover", "driver": "sim-mobile", "config": {}}])
    try:
        import httpx2 as httpx

        computer.runtime.call("devices.connect", device="uno-1")
        computer.runtime.call("devices.connect", device="rover")
        computer.state.access.add_user("bench", "correct horse battery", "admin")
        who = computer.state.access.owner()
        for path, what in (("/api/v1/devices", "all devices"), ("/api/v1/tasks", "the newest tasks"), ("/api/v1/system", "the state of the system")):
            token, _ = computer.state.access.create_token(who, what, "viewer", 1)  # each has its own limit of requests
            with httpx.Client(base_url=computer.url, headers={"authorization": f"Bearer {token}"}) as client:
                assert client.get(path).status_code == 200
                record(f"The API over HTTP: {what}", timed(lambda c=client, p=path: c.get(p).raise_for_status(), 120))
    finally:
        computer.stop()


def seeing() -> None:
    from yantra_ai import vision
    from yantra_ai.classify import classify
    from yantra_ai.models import Registry

    with runtime() as (daemon, r):
        r.call("devices.add", device="arm", driver="sim-arm", config={"model": "six-axis"})
        arm = y.Robot.connect("arm", r)
        record("A camera picture with depth, 640 x 480, from the simulation", timed(lambda: vision.grab(arm), 30))
        frame = vision.grab(arm)
        found = vision.detect(frame)
        assert len(found) >= 4, found
        record("Finding and measuring the objects in it", timed(lambda: vision.detect(frame), 60), note=f"{len(found)} objects")
        registry = Registry(daemon.home)
        if entry := next(iter(registry.list()), None):
            model = registry.load(entry.name)
            record("A second opinion on their shapes from a neural network", timed(lambda: classify(model, frame.bgr, found), 60), note="on the processor")


def computer() -> dict[str, Any]:
    name = platform.processor()
    if sys.platform == "darwin":
        name = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    elif Path("/proc/cpuinfo").exists():
        name = next((line.split(":")[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), name)
    battery = psutil.sensors_battery()
    return {"processor": name, "cores": psutil.cpu_count(), "memory_gb": round(psutil.virtual_memory().total / 2**30), "system": platform.platform(), "python": platform.python_version(),
            "on_battery": bool(battery and not battery.power_plugged), "busy_percent": psutil.cpu_percent(1.0)}


def main() -> None:
    fast = ROOT / "build/release/yantrad"
    if not fast.exists():
        sys.exit("Build the release first: make build")
    conftest.binary = lambda name: ROOT / "build/release" / name
    about = computer()
    print(f"YantraStack {y.__version__} on {about['processor']}, {about['cores']} cores, {about['memory_gb']} GB" + (", on battery" if about["on_battery"] else "") + f". {about['busy_percent']:.0f} % busy before the start.\n")
    begun = time.monotonic()
    for part in (core, tasks, service, seeing):
        part()
    assert threading.active_count() < 50
    out = ROOT / "build/benchmarks/latest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"schema": "yantra.benchmark/v1", "version": y.__version__, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "computer": about, "results": rows}, indent=1) + "\n")
    print(f"\n{time.monotonic() - begun:.0f} s. Written to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
