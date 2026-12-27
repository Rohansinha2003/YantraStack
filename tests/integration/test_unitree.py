"""The driver for Unitree's walking robots against a stand-in built from the maker's own library. No robot has been involved.

Needs the maker's library: drivers/humanoids/unitree/setup.sh
"""

import itertools
import json
import math
import os
import subprocess
import sys
import time

import pytest
import yantrastack as y
from conftest import COMMISSIONING, ROOT, Daemon, raises
from yantrastack import conformance

FOLDER, PYTHON = ROOT / "drivers/humanoids/unitree", ROOT / ".tools/unitree-venv/bin/python"
LOOPBACK = "lo0" if sys.platform == "darwin" else "lo"
pytestmark = pytest.mark.skipif(not PYTHON.exists(), reason="Unitree's library is not installed (drivers/humanoids/unitree/setup.sh)")
# Every robot in these tests gets a DDS domain of its own. The ports of the domains up to 101 are below those that a
# computer hands out to other programs, so they are free.
WORKER = int(os.environ.get("PYTEST_XDIST_WORKER", "gw0")[2:]) % 8
DOMAINS = itertools.cycle(range(20 + WORKER * 10, 30 + WORKER * 10))


class StandIn:
    def __init__(self, model):
        self.model, self.domain = model, next(DOMAINS)
        self.process = subprocess.Popen([PYTHON, ROOT / "tests/standins/unitree.py", model, LOOPBACK, str(self.domain)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        assert self.process.stdout.readline() == "ready\n"

    def set(self, **change):
        self.process.stdin.write(json.dumps(change) + "\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def settings(self, **more):
        return {"model": self.model, "network": LOOPBACK, "domain_id": self.domain, "max_speed": {"value": 0.8, "unit": "m/s"}, "max_turn_rate": {"value": 1.2, "unit": "rad/s"}, "calibration": "2026-12-01", **more}


@pytest.fixture
def robot(request):
    r = StandIn(getattr(request, "param", "G1"))
    yield r
    r.process.kill()
    r.process.wait()


@pytest.fixture
def walker(runtime, robot):
    runtime.call("devices.add", device="legs", driver="unitree", config=robot.settings())
    legs = y.Robot.connect("legs", runtime)
    runtime.call("config.set", key="safety.allow_physical_motion", value=True)
    runtime.call("config.set", key="runtime.cancel_grace_ms", value=3000)  # as usual; the other tests are in more of a hurry
    runtime.call("devices.commission", device="legs", record=COMMISSIONING)
    runtime.call("devices.arm", device="legs", ttl_s=120)
    return legs


def metres(v):
    return y.Quantity(v, "m")


both = pytest.mark.parametrize("robot", ["G1", "Go2"], indirect=True)


@both
def test_it_keeps_the_promises_of_every_driver(robot):
    report = conformance.run(FOLDER, robot.settings())
    assert report.passed, [(c.name, c.message) for c in report.checks if c.result == "fail"]
    assert not {7105, 7106, 1008} & set(robot.set()["seen"]), "looking at it moves nothing"


@both
def test_walking_and_turning(robot, walker):
    done = walker.tasks.drive(distance=metres(1.2)).run(simulation=False)
    now = robot.set()
    assert done.ok and done.data["distance"]["value"] == pytest.approx(1.2, abs=0.12) and now["x"] == pytest.approx(1.2, abs=0.12) and abs(now["speed"]) < 0.02
    assert 0.5 < now["top"] <= 0.81, "as fast as allowed, and no faster"
    done = walker.tasks.turn(angle=y.Quantity(-1.5, "rad")).run(simulation=False)
    assert done.ok and robot.set()["heading"] == pytest.approx(-1.5, abs=0.15)
    if robot.model == "Go2":
        assert {1002, 1008, 1003} <= set(now["seen"]), "it stands ready before the first step"


def test_what_the_two_report(robot, walker):
    now = Daemon.until(lambda: "joints" in (s := walker.read()) and s)
    assert not walker.simulated and walker.interfaces == ["Device", "HumanoidRobot", "IMU", "Sensor"] and len(now["joints"]) == 29
    assert now["body"]["balanced"] is True and now["imu"]["acceleration"]["value"][2] == pytest.approx(9.81, abs=0.01) and now["sensors"]["controller_state"]["value"] == 500


@pytest.mark.parametrize("robot", ["Go2"], indirect=True)
def test_the_quadruped_is_no_humanoid(robot, walker):
    now = Daemon.until(lambda: "joints" in (s := walker.read()) and s)
    assert walker.interfaces == ["Device", "IMU", "Sensor"] and len(now["joints"]) == 12 and now["sensors"]["battery"] == {"value": 77, "unit": "%"}
    assert "body.wave" not in walker.capabilities()
    robot.set(mode=5)
    plan = Daemon.until(lambda: not (p := walker.tasks.drive(distance=metres(1)).plan()).valid and p)
    assert plan.issues[0]["code"] == "NOT_READY" and "lying down" in plan.issues[0]["message"]


def test_it_never_changes_the_state_of_the_robot(robot, walker):
    robot.set(fsm=1)
    plan = Daemon.until(lambda: not (p := walker.tasks.drive(distance=metres(1)).plan()).valid and p)
    assert plan.issues[0]["code"] == "NOT_READY" and "remote control" in plan.issues[0]["message"]
    with raises("NOT_READY"):
        walker.tasks.wave().run(simulation=False)
    assert set(robot.set()["seen"]) == {7001}, "it only asks"


def test_waving(robot, walker):
    done = walker.tasks.wave().run(simulation=False)
    assert done.ok and 1 < done.data["duration"]["value"] < 3


def test_a_robot_that_agrees_but_does_not_move(robot, walker):
    robot.set(ignore=True)
    done = walker.tasks.drive(distance=metres(1)).run(simulation=False)
    assert done.state == "failed" and done.error["code"] == "DID_NOT_MOVE"
    assert walker.tasks.wave().run(simulation=False).error["code"] == "DID_NOT_MOVE"


def walking(robot, walker, distance=3.0):
    task = walker.tasks.drive(distance=metres(distance))
    task.start(simulation=False)
    Daemon.until(lambda: robot.set()["speed"] > 0.5, 5)
    return task


def test_cancelling_stops_the_walk(robot, walker):
    task = walking(robot, walker)
    task.cancel()
    assert task.wait(6).state == "cancelled" and abs(robot.set()["speed"]) < 0.05 and robot.set()["x"] < 2.5


def test_steering_stops_with_the_updates(robot, walker):
    task = walker.tasks.follow_velocity(linger=y.Quantity(1, "s"))
    task.start(simulation=False)
    for _ in range(25):
        task.steer(speed=y.Quantity(0.4, "m/s"), turn_rate=y.Quantity(0.3, "rad/s"))
        time.sleep(0.05)
    assert robot.set()["speed"] == pytest.approx(0.4, abs=0.05)
    done = task.wait(8)
    now = robot.set()
    assert done.ok and abs(now["speed"]) < 0.02 and now["heading"] > 0.15


def test_a_fall(robot, walker):
    task = walking(robot, walker)
    robot.set(tilt=math.pi / 2)
    done = task.wait(5)
    assert done.state == "faulted" and done.error["code"] == "FELL_OVER"
    robot.set(tilt=0)  # somebody has picked it up
    Daemon.until(lambda: walker.tasks.drive(distance=metres(1)).plan().valid)
    with raises("NOT_ARMED"):
        walker.tasks.drive(distance=metres(1)).run(simulation=False)


def test_silence(robot, walker):
    task = walking(robot, walker)
    robot.set(mute=True)
    done = task.wait(5)
    assert done.state == "faulted" and done.error["code"] == "CONNECTION_LOST"
    Daemon.until(lambda: abs(robot.set()["speed"]) < 0.02, 2)  # one command is valid for half a second


def test_a_robot_that_walks_on(robot, walker):
    task = walking(robot, walker)
    robot.set(coast=True, ignore=True)
    task.cancel()
    done = task.wait(8)
    assert done.state == "faulted" and done.error["code"] == "DID_NOT_STOP"


def test_nobody_there(runtime):
    runtime.call("devices.add", device="legs", driver="unitree", auto_connect=False,
                 config={"model": "G1", "network": LOOPBACK, "domain_id": next(DOMAINS), "max_speed": {"value": 0.8, "unit": "m/s"}, "max_turn_rate": {"value": 1.2, "unit": "rad/s"}})
    with raises("NOT_REACHABLE"):
        runtime.call("devices.connect", device="legs")
    runtime.call("devices.add", device="legs-2", driver="unitree", auto_connect=False,
                 config={"model": "G1", "network": "nosuch0", "domain_id": next(DOMAINS), "max_speed": {"value": 0.8, "unit": "m/s"}, "max_turn_rate": {"value": 1.2, "unit": "rad/s"}})
    with raises("NO_NETWORK"):
        runtime.call("devices.connect", device="legs-2")
