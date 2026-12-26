"""Steering a running task with a stream of set-points: fresh ones move the machine, and silence stops it."""

import itertools
import math
import threading
import time

import numpy as np
import pytest
import yantrastack as y
from conftest import raises
from yantra_sim.arm import ArmDriver
from yantra_sim.humanoid import HumanoidDriver
from yantra_sim.mobile import RoverDriver
from yantra_sim.planning import Tracker
from yantra_sim.quadruped import QuadrupedDriver
from yantrastack import Quantity as Q
from yantrastack.driver import Execution, TaskFailed


def velocity(speed, turn=0.0):
    return {"speed": Q(speed, "m/s"), "turn_rate": Q(turn, "rad/s")}


@pytest.fixture
def rover(runtime):
    runtime.call("devices.add", device="rover-1", driver="sim-mobile", config={"model": "rover"})
    return y.Robot.connect("rover-1", runtime)


def stage(task, wanted):
    until = time.monotonic() + 10
    while task.status()["stage"] != wanted:
        assert time.monotonic() < until, task.status()
        time.sleep(0.02)


def test_a_rover_follows_updates_and_stops_when_they_stop(rover):
    rover.tasks.navigate_to(position=Q([-2, -1.5], "m", "map"), heading=Q(0, "rad")).run().raise_for_state()
    task = rover.tasks.follow_velocity(linger=Q(0.6, "s")).start()
    stage(task, "Waiting for set-points")
    begin, sent = time.monotonic(), 0
    while time.monotonic() - begin < 2.5:
        task.steer(**velocity(0.4))
        sent += 1
        time.sleep(0.05)
    moving = rover.read("base")["base"]
    assert moving["speed"]["value"] == pytest.approx(0.4, abs=0.02)
    time.sleep(1.0)  # nobody stops it; the updates just end
    after = rover.read("base")["base"]
    assert after["speed"]["value"] == 0
    # It keeps its speed until the last update is void (300 ms), and then brakes at 0.7 m/s^2.
    assert math.dist(after["position"]["value"], moving["position"]["value"]) < 0.4 * 0.3 + 0.4**2 / (2 * 0.7) + 0.05
    result = task.wait()
    assert result.ok and result.data["updates"] == sent
    assert 0.8 < result.data["distance"]["value"] < 1.15


def test_only_fresh_and_correct_updates_from_the_right_sender_count(daemon, runtime, rover):
    task = rover.tasks.follow_velocity()
    with raises("TASK_NOT_ACTIVE"):
        task.steer(**velocity(0))
    number = task.start().id
    now = int(time.time() * 1000)

    def steer(client=runtime, **changed):
        return client.call("tasks.steer", **{"task": number, "set_points": velocity(0), "issued_at": int(time.time() * 1000)} | changed)
    steer()
    with raises("STALE_COMMAND"):
        steer(issued_at=now - 1000)
    with raises("STALE_COMMAND"):  # the sender's clock is wrong
        steer(issued_at=now + 60_000)
    with raises("UNIT_MISMATCH"):
        steer(set_points={"speed": Q(1, "km/h"), "turn_rate": Q(0, "rad/s")})
    with raises("OUT_OF_RANGE"):
        steer(set_points=velocity(5))
    with raises("MISSING_PARAM"):
        steer(set_points={"speed": Q(0, "m/s")})
    with raises("PERMISSION_DENIED"):
        steer(daemon.connect(act_as=("somebody", "viewer")))
    task.cancel()
    assert task.wait().state == "cancelled"
    with raises("TASK_NOT_ACTIVE"):
        steer()
    ordinary = rover.tasks.drive(distance=Q(0.5, "m")).start()
    with raises("NOT_STEERABLE"):
        steer(task=ordinary.id)
    ordinary.cancel()
    ordinary.wait()


@pytest.mark.parametrize("daemon", [{"runtime.cancel_grace_ms": 3000}], indirect=True)
def test_a_task_can_end_with_the_program_that_started_it(daemon, runtime, rover):
    other = y.Robot.connect("rover-1", daemon.connect())
    tied, free = (other.tasks.create("base.turn", angle=Q(3, "rad"), while_connected=w).start().id for w in (True, False))
    time.sleep(0.3)
    other.runtime.close()
    ended = runtime.call("tasks.wait", task=tied, timeout_ms=5000)
    assert ended["state"] == "cancelled" and runtime.call("tasks.get", task=tied)["transitions"][-1]["reason"] == "the program that started it has gone"
    daemon.until(lambda: runtime.call("tasks.get", task=free)["state"] == "running")
    runtime.call("tasks.cancel", task=free)


@pytest.mark.parametrize("daemon", [{"runtime.cancel_grace_ms": 3000}], indirect=True)
def test_every_way_of_driving_brakes_at_once_when_cancelled(rover):
    for task in (rover.tasks.follow_velocity(), rover.tasks.drive(distance=Q(1, "m")), rover.tasks.turn(angle=Q(3, "rad")), rover.tasks.navigate_to(destination="station_a")):
        task.start()
        time.sleep(0.5)
        begin = time.monotonic()
        task.cancel()
        assert task.wait().state == "cancelled"
        assert time.monotonic() - begin < 0.8 / 0.7 + 0.2  # from full speed


def feed(driver, capability, points, hz=50, life=0.25, **args):
    """Runs an operation in the driver itself while ``points`` arrive, and returns what it was like meanwhile."""
    run = Execution("t", capability, args)
    outcome: dict = {}

    def work():
        try:
            outcome["result"] = driver.execute(run)
        except TaskFailed as exc:
            outcome["error"] = exc
    thread = threading.Thread(target=work)
    thread.start()
    begin = time.perf_counter()
    for i, point in enumerate(points):
        if not thread.is_alive():
            break
        run.steer(point() if callable(point) else point, life)
        time.sleep(max(0, begin + (i + 1) / hz - time.perf_counter()))
    thread.join(30)
    assert not thread.is_alive()
    return outcome


def plain(speed, turn=0.0):
    return {k: v.to_json() for k, v in velocity(speed, turn).items()}


@pytest.fixture(params=[(RoverDriver, 0.5), (QuadrupedDriver, 0.5), (HumanoidDriver, 0.25)], ids=["wheels", "four legs", "two legs"])
def walker(request):
    cls, speed = request.param
    d = cls()
    d.initialize("t", {})
    d.connect()
    yield d, speed
    d.disconnect()


def test_wheels_and_legs_follow_a_curve_and_stop_at_a_wall(walker):
    d, speed = walker
    limits = next(c for c in d.discover_capabilities() if c["name"] == "base.follow_velocity")["steering"]["params"]
    assert limits["speed"]["max"] == d.max_speed and limits["turn_rate"]["min"] == -d.max_turn
    turn = d.max_turn / 4
    linger = Q(0.5, "s").to_json()
    d.execute(Execution("turn", "base.turn", {"angle": Q(math.remainder(0 - d.pose()[2], 2 * math.pi), "rad").to_json()}))
    outcome = feed(d, "base.follow_velocity", [plain(speed, turn)] * 150, linger=linger)["result"]
    assert outcome["turned"]["value"] == pytest.approx(turn * 3.0, rel=0.25)
    assert outcome["distance"]["value"] == pytest.approx(speed * 3.0, rel=0.25)
    # Now towards the nearest wall, for longer than the way takes.
    x, _, yaw = d.pose()
    west = math.remainder(math.pi - yaw, 2 * math.pi)
    d.execute(Execution("west", "base.turn", {"angle": Q(west, "rad").to_json()}))
    d.e.speed = 4
    free = d.clearance(1)
    outcome = feed(d, "base.follow_velocity", [plain(speed)] * int(50 * (free / speed + 6) / 4 + 50), linger=linger)["result"]
    assert 0.0 < d.clearance(1) < 0.25
    assert abs(d.pose()[0] - x) > 0.3


@pytest.fixture(params=["six-axis", "scara", "gantry"])
def arm(request):
    d = ArmDriver()
    d.initialize("t", {"model": request.param})
    d.connect()
    yield d
    d.disconnect()


def joints(d, q):
    return {j: {"value": float(v), "unit": d.joint_unit(j)} for j, v in zip(d.joints, q, strict=True)}


def test_arms_follow_joint_positions_closely(arm):
    size = np.array([0.02 if arm.joint_unit(j) == "m" else 0.2 for j in arm.joints])
    toward = np.sign((arm.planner.low + arm.planner.high) / 2 - arm.home) * size
    path = [arm.home + toward * (1 - math.cos(math.pi * i / 100)) / 2 for i in range(200)]
    seen: list = []

    def point(q):
        def now():
            seen.append((q, arm.read_state(["joints"])["channels"]["joints"]))
            return joints(arm, q)
        return now
    outcome = feed(arm, "arm.follow_joints", [point(q) for q in path], linger=Q(0.5, "s").to_json())
    assert "error" not in outcome, outcome["error"]
    fastest = toward * math.pi / 4  # per second
    for q, state in seen:
        measured = np.array([state[j]["value"] for j in arm.joints])
        assert (np.abs(measured - q) <= np.abs(fastest) * 0.12 + size * 0.02).all()  # trails by less than 120 ms
    assert np.allclose([v["value"] for v in outcome["result"]["joints"].values()], path[-1], atol=0.004)


def test_arms_refuse_jumps_and_stop_before_a_collision():
    d = ArmDriver()
    d.initialize("t", {"model": "six-axis"})
    d.connect()
    try:
        jump = d.home.copy()
        jump[0] += 1.0
        assert feed(d, "arm.follow_joints", [joints(d, jump)])["error"].code == "STEP_TOO_LARGE"
        # Lower the shoulder until the arm would reach the table.
        down = [d.home + np.array([0, 0.006 * i, 0, 0, 0, 0]) for i in range(400)]
        error = feed(d, "arm.follow_joints", [joints(d, q) for q in down if (q < d.planner.high).all()])["error"]
        assert error.code == "COLLISION" and "would touch" in error.message
        with d.e.lock:
            assert not d.unexpected_contact(set())  # it really stopped before it
    finally:
        d.disconnect()


def test_the_tracker_never_passes_its_newest_target():
    speeds = np.array([1.5, 0.4])
    t = Tracker(np.zeros(2), speeds)
    farthest = np.zeros(2)
    for i in itertools.count():
        t.target = np.array([0.3, 0.1]) if i > 100 else np.array([0.003, 0.001]) * i
        farthest = np.maximum(farthest, t.advance(0.002))
        assert (np.abs(t.velocity) <= speeds + 1e-9).all()
        if i > 100 and t.resting:
            break
        assert i < 2000
    assert (farthest <= np.array([0.3, 0.1]) + 1e-3).all()
    assert np.allclose(t.q, [0.3, 0.1], atol=1e-3)
