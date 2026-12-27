"""The runtime with real driver processes: ordinary use and the failures it has to survive."""

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import threading
import time

import psutil
import pytest
import yantrastack as y
from conftest import COMMISSIONING, Daemon, binary, raises
from yantrastack import metres


def target(x: float) -> y.Quantity:
    return metres([x, 0, 0.1], "world")


def finished(runtime, task_id):
    return Daemon.until(lambda: (t := runtime.call("tasks.get", task=task_id))["state"] in ("completed", "failed", "cancelled", "faulted") and t)


# --- Devices and telemetry ---

def test_virtual_board_uses_the_real_firmware(runtime):
    runtime.call("devices.add", device="uno-1", driver="virtual-uno")
    uno = y.Robot.connect("uno-1", runtime)
    assert uno.simulated and uno.info["model"] == "Virtual Uno"
    sensors = uno.read("sensors")["sensors"]
    assert sensors["temperature"]["quality"] == "uncalibrated" and 15 < sensors["temperature"]["value"] < 35
    assert 4.5 < sensors["supply"]["value"] < 5.5
    assert uno.query("digital", pin=7) == {"pin": 7, "high": True}
    with raises("PIN_NOT_OFFERED"):
        uno.query("digital", pin=13)
    result = uno.tasks.identify().run()
    assert result.ok and result.simulated and result.data == {"pulses": 3}
    seen = []
    with uno.subscribe(seen.append, hz=20):
        Daemon.until(lambda: len(seen) >= 5)
    count = len(seen)
    time.sleep(0.2)
    assert len(seen) <= count + 1


def test_unsupported_and_malformed_commands_are_refused(runtime, rig):
    with raises("UNSUPPORTED_CAPABILITY"):
        rig.tasks.fly()
    for args, code in [({"target": y.millimetres([100, 0, 100], "world")}, "UNIT_MISMATCH"), ({"target": metres([0.1, 0, 0.1], "base")}, "FRAME_MISMATCH"),
                       ({"target": target(5)}, "OUT_OF_RANGE"), ({}, "MISSING_PARAM"), ({"target": target(0.1), "pwm": 255}, "UNKNOWN_PARAM")]:
        with raises(code):
            rig.tasks.move(**args).plan()
    assert rig.tasks.move(target=y.millimetres([100, 0, 100], "world").to("m")).plan().valid
    plan = rig.tasks.move(target=target(0.95)).plan()
    assert not plan.valid and plan.issues[0]["code"] == "OUT_OF_REACH"
    with raises("UNKNOWN_DEVICE"):
        y.Robot.connect("nothing", runtime)


@pytest.mark.parametrize(("mode", "code"), [("crash", "DRIVER_EXITED"), ("chatter", "DRIVER_EXITED"), ("incomplete", "INVALID_DESCRIPTOR"),
                                            ("liar", "INVALID_DESCRIPTOR"), ("undeclared", "UNDECLARED_CAPABILITY"), ("pretender", "UNDECLARED_INTERFACE")])
def test_a_bad_driver_cannot_come_online(runtime, mode, code):
    runtime.call("devices.add", device="bad-1", driver="test-rig", config={"mode": mode}, auto_connect=False)
    with raises(code):
        runtime.call("devices.connect", device="bad-1")
    device = runtime.call("devices.get", device="bad-1")
    assert device["link"] == "faulted" and device["fault"]["code"] == code
    assert runtime.call("system.status")["devices"]["online"] == 0


# --- Safety ---

def test_hardware_stays_still_until_every_condition_is_met(runtime, rig):
    move = lambda: rig.tasks.move(target=target(0)).run(simulation=False)  # noqa: E731
    with raises("HARDWARE_NOT_CONFIRMED"):
        rig.tasks.move(target=target(0)).run()
    with raises("PHYSICAL_MOTION_DISABLED"):
        move()
    with raises("PHYSICAL_MOTION_DISABLED"):
        runtime.call("devices.arm", device="rig-1")
    runtime.call("config.set", key="safety.allow_physical_motion", value=True)
    with raises("NOT_COMMISSIONED"):
        move()
    with raises("COMMISSIONING_INCOMPLETE"):
        runtime.call("devices.commission", device="rig-1", record={**COMMISSIONING, "emergency_stop_tested": False})
    runtime.call("devices.commission", device="rig-1", record=COMMISSIONING)
    with raises("NOT_ARMED"):
        move()
    assert runtime.call("tasks.list", state="completed") == []
    runtime.call("devices.arm", device="rig-1", ttl_s=60)
    assert move().ok
    # Turning motion off again disarms at once.
    runtime.call("config.set", key="safety.allow_physical_motion", value=False)
    assert runtime.call("devices.get", device="rig-1")["armed_until"] is None
    outcomes = [a["outcome"] for a in runtime.call("audit.list") if a["action"] == "devices.arm"]
    assert outcomes == ["ok", "PHYSICAL_MOTION_DISABLED"]


def test_calibration_is_required_and_pinned_to_the_commissioning(runtime):
    runtime.call("config.set", key="safety.allow_physical_motion", value=True)
    runtime.call("devices.add", device="raw-1", driver="test-rig", config={"calibrated": False})
    y.Robot.connect("raw-1", runtime)
    runtime.call("devices.commission", device="raw-1", record=COMMISSIONING)
    with raises("NOT_CALIBRATED"):
        runtime.call("devices.arm", device="raw-1")


def test_stale_requests_and_stale_plans_are_refused(runtime, armed):
    task = runtime.call("tasks.create", device=armed.id, capability="arm.move", args={"target": target(0)})
    with raises("STALE_COMMAND"):
        runtime.call("tasks.start", task=task["id"], issued_at=int(time.time() * 1000) - 60000)
    with raises("INVALID_REQUEST"):
        runtime.call("tasks.start", task=task["id"])
    planned = armed.tasks.move(target=target(0))
    assert planned.plan().valid
    assert armed.tasks.move(target=target(0)).run(simulation=False).ok  # changes the scene
    with raises("STALE_PLAN"):
        planned.run(simulation=False)


def test_disarming_stops_motion(runtime, armed):
    task = armed.tasks.move(target=target(0.1)).start(simulation=False)
    runtime.call("devices.disarm", device=armed.id)
    assert task.wait(5).state == "cancelled"
    with raises("NOT_ARMED"):
        armed.tasks.move(target=target(0.1)).run(simulation=False)


# --- Tasks ---

def test_competing_applications_share_one_arm_in_turn(runtime, armed):
    first = armed.tasks.move(target=target(0.1)).start(simulation=False)
    second = armed.tasks.move(target=target(0.2)).start(simulation=False)
    assert (first.status()["state"], second.status()["state"]) == ("running", "queued")
    with raises("RESOURCE_BUSY"):
        armed.tasks.move(target=target(0.3), on_busy="reject").run(simulation=False)
    assert armed.tasks.create("io.read").run(simulation=False).ok  # sensors are not blocked by motion
    assert first.wait(10).ok and second.wait(10).ok
    order = [t["args"]["target"]["value"][0] for t in runtime.call("tasks.list", state="completed", limit=10) if t["capability"] == "arm.move"]
    assert order == [0.2, 0.1]


def test_pause_resume_and_cancel(armed):
    task = armed.tasks.move(target=target(0.1)).start(simulation=False)
    task.pause()
    held = task.status()
    time.sleep(0.3)
    assert held["state"] == "paused" and task.status()["progress"] - held["progress"] <= 0.06
    task.resume()
    task.cancel()
    assert task.wait(5).state == "cancelled"


@pytest.mark.parametrize(("x", "state", "code"), [(0.5, "failed", "SLIPPED"), (0.6, "faulted", "CONNECTION_LOST"), (0.7, "faulted", "DRIVER_BUG"), (0.8, "faulted", "DRIVER_EXITED"), (0.9, "faulted", "RUNAWAY")])
def test_how_a_run_can_go_wrong(runtime, armed, x, state, code):
    result = armed.tasks.move(target=target(x)).run(simulation=False)
    assert (result.state, result.error["code"]) == (state, code)
    again = armed.tasks.move(target=target(0.1))
    if state == "failed":  # the machine is in a known state, so work goes on
        assert again.run(simulation=False).ok
        return
    assert runtime.call("devices.get", device=armed.id)["armed_until"] is None
    with pytest.raises(y.YantraError) as refused:  # until a person has looked at it and armed it again
        again.start(simulation=False)
    assert refused.value.code in ("NOT_ARMED", "DEVICE_OFFLINE")


def test_a_timeout_stops_the_machine_and_a_stuck_driver_is_removed(runtime, armed):
    slow = armed.tasks.move(target=target(0.1), timeout_s=0.2).run(simulation=False)
    assert (slow.state, slow.error["code"]) == ("failed", "TIMEOUT")
    stuck = armed.tasks.hold().start(simulation=False)
    stuck.cancel()
    result = stuck.wait(5)
    assert (result.state, result.error["code"]) == ("faulted", "CANCEL_UNCONFIRMED")
    assert runtime.call("devices.get", device=armed.id)["link"] == "faulted"


def test_unplugging_a_board_is_noticed_and_it_reconnects(runtime):
    runtime.call("devices.add", device="uno-1", driver="virtual-uno")
    uno = y.Robot.connect("uno-1", runtime)
    lost = []
    runtime.on("device.state", lambda e: lost.append(e["data"]["link"]))
    uno.tasks.inject_fault(fault="unplug").run()
    Daemon.until(lambda: "lost" in lost)
    Daemon.until(lambda: runtime.call("devices.get", device="uno-1")["link"] == "online")  # by itself, after a pause
    assert uno.read()["sensors"]


def test_a_frozen_board_is_detected_by_its_missing_heartbeat(runtime):
    runtime.call("devices.add", device="uno-1", driver="virtual-uno", auto_connect=False)
    uno = y.Robot.connect("uno-1", runtime)
    uno.tasks.inject_fault(fault="garbage").run()
    assert uno.read()["sensors"]  # line noise is counted, not fatal
    uno.tasks.inject_fault(fault="hang").run()
    device = Daemon.until(lambda: (d := runtime.call("devices.get", device="uno-1"))["link"] != "online" and d)
    assert device["fault"]["code"] in ("CONNECTION_LOST", "DRIVER_TIMEOUT")


# --- Restarts, storage and access ---

def test_long_planning_is_not_mistaken_for_a_lost_device(daemon, runtime):
    runtime.call("devices.add", device="rig", driver="test-rig", config={"mode": "thinker"}, auto_connect=False)
    runtime.call("devices.connect", device="rig")
    task = runtime.call("tasks.create", device="rig", capability="io.read")
    planning = daemon.connect().submit("tasks.plan", task=task["id"])
    started = time.monotonic()
    while not planning.done():
        before = time.monotonic()
        runtime.call("devices.read", device="rig")
        assert time.monotonic() - before < 0.5, "readings go on while the device plans"
        time.sleep(0.05)
    assert planning.result()["plan"]["valid"] and time.monotonic() - started > 2
    assert runtime.call("devices.get", device="rig")["link"] == "online"


def test_a_check_leaves_nothing_behind(runtime):
    runtime.call("devices.add", device="rig", driver="test-rig", config={}, auto_connect=False)
    rig = y.Robot.connect("rig", runtime)
    assert rig.tasks.move(target=target(0.1)).plan().valid  # allowed on hardware that is not armed: nothing moves
    assert not rig.tasks.move(target=target(0.95)).plan().valid
    assert runtime.call("tasks.list") == [] and runtime.call("system.status")["tasks"]["active"] == 0
    created = runtime.call("tasks.create", device="rig", capability="io.read")
    assert runtime.call("tasks.list", active=True) == [], "a task that was only created is not being worked on"
    assert [t["state"] for t in runtime.call("tasks.list")] == ["created"]
    runtime.call("tasks.cancel", task=created["id"])


def test_losing_the_device_while_planning_gives_the_real_reason(daemon, runtime):
    runtime.call("devices.add", device="rig", driver="test-rig", config={"mode": "thinker"}, auto_connect=False)
    pid = runtime.call("devices.connect", device="rig")["process"]["pid"]
    task = runtime.call("tasks.create", device="rig", capability="io.read")
    planning = daemon.connect().submit("tasks.plan", task=task["id"])
    time.sleep(0.2)
    os.kill(pid, signal.SIGKILL)
    with pytest.raises(y.YantraError) as e:
        planning.result(5)
    assert e.value.code == "DRIVER_EXITED"
    assert runtime.call("tasks.get", task=task["id"])["state"] == "cancelled"


def test_power_loss_never_replays_motion(daemon, runtime, armed):
    moving = armed.tasks.move(target=target(0.1)).start(simulation=False)
    waiting = armed.tasks.move(target=target(0.2)).start(simulation=False)
    ids = moving.id, waiting.id
    daemon.kill()
    daemon.clients.clear()
    daemon.start()
    again = daemon.connect()
    states = {i: again.call("tasks.get", task=i) for i in ids}
    assert (states[ids[0]]["state"], states[ids[0]]["error"]["code"]) == ("faulted", "RUNTIME_RESTARTED")
    assert states[ids[1]]["state"] == "cancelled"
    assert [t["to_state"] for t in states[ids[0]]["transitions"]] == ["created", "validating", "queued", "running", "faulted"]
    Daemon.until(lambda: again.call("devices.get", device="rig-1")["link"] == "online")
    assert again.call("devices.get", device="rig-1")["armed_until"] is None  # must be armed again by a person
    time.sleep(0.3)
    assert again.call("tasks.list", active=True) == [] and again.call("tasks.list", state="completed") == []


def test_no_task_starts_while_the_journal_cannot_be_written(daemon, runtime):
    runtime.call("devices.add", device="uno-1", driver="virtual-uno")
    uno = y.Robot.connect("uno-1", runtime)
    lock = sqlite3.connect(daemon.home / "journal.db", isolation_level=None)
    lock.execute("BEGIN EXCLUSIVE")
    with raises("STORAGE_UNAVAILABLE"):
        uno.tasks.identify().run()
    assert uno.read()["sensors"]  # reading still works
    lock.execute("ROLLBACK")
    assert uno.tasks.identify().run().ok


def test_only_one_runtime_per_home(daemon):
    second = subprocess.run([binary("yantrad"), "--home", daemon.home], capture_output=True, text=True, timeout=10)
    assert second.returncode == 3 and json.loads(second.stderr)["code"] == "ALREADY_RUNNING"
    assert daemon.connect().call("system.status")["version"] == y.__version__


def test_a_stop_during_the_start_is_carried_out(home):
    process = subprocess.Popen([binary("yantrad"), "--home", home], stderr=subprocess.PIPE, text=True)
    Daemon.until((home / "run/yantrad.pid").exists)
    process.terminate()  # before it listens, or just after
    assert process.wait(15) == 0, process.stderr.read()
    process.stderr.close()
    with sqlite3.connect(home / "journal.db") as db:
        assert [t for t, in db.execute("SELECT topic FROM events ORDER BY id")][-1] == "system.stopping"


def test_the_runtime_counts_only_its_own_memory(daemon, runtime):
    runtime.call("devices.add", device="uno-1", driver="virtual-uno")
    y.Robot.connect("uno-1", runtime)
    itself = psutil.Process(daemon.process.pid)
    others = sum(p.memory_info().rss for p in itself.children(recursive=True))
    told = runtime.call("system.status")["memory_bytes"]
    assert 1e6 < told < itself.memory_info().rss + others / 2  # drivers are reported one by one


def test_a_runtime_whose_folder_disappears_lets_go_of_its_devices(daemon, runtime, armed):
    moving = armed.tasks.move(target=target(0.1)).start(simulation=False)
    Daemon.until(lambda: moving.status()["state"] == "running")
    drivers = [p.pid for p in psutil.Process(daemon.process.pid).children()]
    gone = daemon.home.with_name(daemon.home.name + "-moved")
    daemon.home.rename(gone)
    daemon.home.mkdir()
    try:
        successor = Daemon(daemon.home).start()  # somebody starts anew at the usual place
        assert daemon.process.wait(10) == 1 and "HOME_LOST" in (gone / "stderr").read_text()
        Daemon.until(lambda: not any(psutil.pid_exists(p) for p in drivers))
        assert successor.connect().call("system.status")["version"] == y.__version__  # its files were left alone
        with sqlite3.connect(gone / "journal.db") as journal:
            assert journal.execute("SELECT state FROM tasks WHERE id=?", [moving.id]).fetchone()[0] in ("cancelled", "faulted")
        successor.stop()
    finally:
        shutil.rmtree(gone, ignore_errors=True)


def test_sessions_are_authenticated_and_roles_enforced(daemon, runtime):
    with raises("UNAUTHENTICATED"):
        daemon.connect(token="0" * 64)
    viewer = daemon.connect(act_as=("user:vera", "viewer"))
    assert viewer.call("devices.list") == []
    for method, params in [("config.set", {"key": "safety.arm_ttl_s", "value": 10}), ("devices.add", {"device": "x-1", "driver": "virtual-uno"}), ("system.stop", {}), ("devices.arm", {"device": "x"})]:
        with raises("PERMISSION_DENIED"):
            viewer.call(method, **params)
    with raises("UNKNOWN_METHOD"):
        runtime.call("does.not.exist")
    mode = (daemon.home / "run/admin.token").stat().st_mode & 0o777
    assert mode == 0o600 and (daemon.home / "run/yantrad.sock").stat().st_mode & 0o077 == 0


def test_hostile_input_does_not_disturb_the_runtime(daemon, runtime):
    import socket

    for junk in (b"\n\n\n", b"{}\n", b"[1,2]\n", b"\xff\xfe\x00\n", b'{"method":5}\n', b'{"id":1,"method":"devices.list"}\n', b'{"id":1,"method":"session.open","params":[]}\n', b"x" * 100000):
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(daemon.home / "run/yantrad.sock"))
            s.sendall(junk)
    for bad in ({"device": 5}, {"device": None}, {"device": {"a": 1}}, {}):
        with pytest.raises(y.YantraError):
            runtime.call("devices.get", **bad)
    assert runtime.call("system.status")["storage"]["ok"]


def test_many_clients_at_once(daemon, runtime):
    runtime.call("devices.add", device="uno-1", driver="virtual-uno")
    y.Robot.connect("uno-1", runtime)
    failures = []

    def work(n):
        try:
            c = daemon.connect()
            for _ in range(25):
                assert c.call("devices.read", device="uno-1")["channels"]["sensors"]
        except Exception as exc:
            failures.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert not failures


@pytest.mark.parametrize("follow", ["events", "states"])
def test_following_ends_with_an_error_when_the_runtime_is_gone(daemon, runtime, follow):
    """Whoever watches a machine must not take the silence of a dead runtime for a machine that stands still."""
    runtime.call("devices.add", device="rig-1", driver="test-rig")
    y.Robot.connect("rig-1", runtime)
    with raises("RUNTIME_STOPPED"), (runtime.events() if follow == "events" else runtime.states("rig-1", hz=50)) as messages:
        if follow == "events":
            runtime.call("devices.disconnect", device="rig-1")
        assert next(messages)
        daemon.kill()
        for _ in messages:  # what arrived before is still delivered
            pass
    with raises("RUNTIME_STOPPED"), runtime.events():
        pass
