"""The driver for Universal Robots against a stand-in controller that speaks what the maker documents. No robot has been involved."""

import math
import os
import signal
import subprocess
import sys
import time

import pytest
import yantrastack as y
from conftest import COMMISSIONING, ROOT, Daemon, raises
from yantrastack import conformance

sys.path.append(str(ROOT / "tests/standins"))
from universal_robots import Controller

FOLDER = ROOT / "drivers/robotic-arms/universal-robots"


def m(v, unit="m", **more):
    return {"value": v, "unit": unit, **more}


def settings(robot, **more):
    return {"address": "127.0.0.1", "ports": ",".join(map(str, robot.ports)), "model": "UR5e", "workspace_min": m([-0.8, -0.8, 0.02], frame="world"), "workspace_max": m([0.8, 0.8, 1.2], frame="world"),
            "max_speed": m(1.0, "m/s"), "max_joint_speed": m(3.0, "rad/s"), "max_silence": m(0.5, "s"), "calibration": "2026-12-01", "places": "tray=0.45,-0.25,0.15; shelf=0.35,0.35,0.4", **more}


@pytest.fixture
def robot():
    r = Controller()
    yield r
    errors = r.errors
    r.close()
    assert not errors


def connect(runtime, robot, **more):
    """Connected, commissioned and armed."""
    runtime.call("devices.add", device="ur-1", driver="universal-robots", config=settings(robot, **more))
    arm = y.Robot.connect("ur-1", runtime)
    Daemon.until(lambda: runtime.call("devices.get", device="ur-1")["link"] == "online", 5)
    runtime.call("config.set", key="safety.allow_physical_motion", value=True)
    runtime.call("devices.commission", device="ur-1", record=COMMISSIONING)
    runtime.call("devices.arm", device="ur-1", ttl_s=120)
    return arm


@pytest.fixture
def arm(runtime, robot):
    return connect(runtime, robot)


def rad(v):
    return y.Quantity(v, "rad")


def at(*p):
    return y.Quantity(p, "m", "world")


def where(robot):
    return robot.report()["actual_TCP_pose"][:3]


def test_it_keeps_the_promises_of_every_driver(robot):
    report = conformance.run(FOLDER, settings(robot))
    assert report.passed, [(c.name, c.message) for c in report.checks if c.result == "fail"]
    assert {c.name for c in report.checks if c.message == "moves hardware"} == {"runs arm.home", "runs arm.move_joints", "runs arm.move_to"}
    assert not robot.programs


def test_what_it_reports(robot, runtime):
    runtime.call("devices.add", device="ur-1", driver="universal-robots", config=settings(robot))
    arm = y.Robot.connect("ur-1", runtime)
    assert not arm.simulated and arm.info["manufacturer"] == "Universal Robots" and arm.info["model"] == "UR5e" and arm.info["firmware_version"] == "5.24.0.1210000"
    now = Daemon.until(lambda: "joints" in (s := arm.read()) and s)
    assert {n: j["value"] for n, j in now["joints"].items()} == pytest.approx({"shoulder_pan": 0.3, "shoulder_lift": -1.4, "elbow": -1.7, "wrist_1": -1.6, "wrist_2": 1.57, "wrist_3": 0.2}, abs=1e-4)
    assert now["tool"]["position"]["value"] == pytest.approx(where(robot), abs=1e-4) and now["sensors"]["temperature_elbow"] == {"value": 33.0, "unit": "degC"}
    scene, frames = arm.query("scene"), arm.query("frames")
    assert scene["moving"] == [b["name"] for b in scene["bodies"] if not b["static"]] and len(now["poses"]["bodies"]) == 6 and frames["tool"]["moves"]
    # The last link ends at the flange, 12 cm before the tool centre point
    assert math.dist(now["poses"]["bodies"][5][:3], now["tool"]["position"]["value"]) == pytest.approx(0.12, abs=0.006)
    assert arm.query("locations")["tray"]["position"]["value"] == [0.45, -0.25, 0.15]


def test_nothing_moves_before_somebody_allows_it(robot, runtime):
    runtime.call("devices.add", device="ur-1", driver="universal-robots", config=settings(robot))
    arm = y.Robot.connect("ur-1", runtime)
    with raises("HARDWARE_NOT_CONFIRMED"):
        arm.tasks.home().run()
    with raises("PHYSICAL_MOTION_DISABLED"):
        arm.tasks.home().run(simulation=False)
    assert not robot.programs


def test_it_goes_where_it_is_told_and_no_faster_than_allowed(robot, runtime):
    arm = connect(runtime, robot, max_speed=m(0.4, "m/s"))
    task = arm.tasks.move_to(target=at(0.45, -0.25, 0.15))
    plan = task.plan()
    assert plan.valid and plan.data["tool_path"]["value"][-1] == pytest.approx([0.45, -0.25, 0.15], abs=1e-3)
    began = time.monotonic()
    done = task.run(simulation=False)
    assert done.ok and done.data["error"]["value"] < 1e-4, "the robot reaches the target with its own measurements, not with the nominal ones"
    assert where(robot) == pytest.approx([0.45, -0.25, 0.15], abs=1e-4)
    assert 0.3 < robot.top_speed < 0.41, robot.top_speed
    assert time.monotonic() - began < plan.data["duration_s"] + 1.5
    program = robot.programs[-1]
    assert 'rtde_set_watchdog("input_int_register_24", 2.000000, "stop")' in program and "get_inverse_kin(p[" in program and not robot.stops


def test_joints_home_and_turning(robot, arm):
    assert arm.tasks.move_joints(wrist_3=rad(1.2), shoulder_pan=rad(-0.4)).run(simulation=False).ok
    assert robot.q.tolist() == pytest.approx([-0.4, -1.4, -1.7, -1.6, 1.57, 1.2], abs=1e-5)
    assert arm.tasks.home().run(simulation=False).ok and robot.q.tolist() == pytest.approx([0, -math.pi / 2, -math.pi / 2, -math.pi / 2, math.pi / 2, 0], abs=1e-5)
    assert arm.tasks.move_to(target=at(0.4, 0.1, 0.3), yaw=rad(1.0)).run(simulation=False).ok
    turned = robot.tool(robot.q)[0]
    assert turned[2][2] == pytest.approx(-1, abs=1e-6) and math.atan2(turned[1][0], turned[0][0]) == pytest.approx(1.0, abs=1e-6)


@pytest.mark.parametrize(("change", "code"), [
    ({"remote": False}, "LOCAL_CONTROL"), ({"mode": 5}, "NOT_READY"), ({"by_hand": True}, "GUIDED_BY_HAND"), ({"safety": 3}, "PROTECTIVE_STOP"), ({"safety": 7}, "EMERGENCY_STOP"),
    ({"runtime_state": 2}, "ROBOT_IN_USE"), ({"offset": [0, 0, 0.05, 0.4, 0, 0], "tool": None}, "WRONG_MODEL")], ids=lambda v: v if isinstance(v, str) else "")
def test_reasons_not_to_move(robot, arm, change, code):
    before = robot.tool(robot.q)
    for name, v in change.items():
        setattr(robot, name, v if v is not None else lambda q: before)  # the last one reports a tool that is not where the measurements say
    checked = Daemon.until(lambda: not (c := arm.tasks.home().plan()).valid and c, 5)
    assert checked.issues[0]["code"] == code
    with raises(code):
        arm.tasks.home().run(simulation=False)
    assert not robot.programs
    Daemon.until(lambda: arm.status()["health"] in ("warning", "fault"), 3)


def test_targets_it_refuses(robot, arm):
    def why(**args):
        plan = arm.tasks.move_to(**args).plan() if "target" in args else arm.tasks.move_joints(**args).plan()
        return None if plan.valid else plan.issues[0]["code"]
    assert why(target=at(0.5, 0.2, 0.3)) is None
    assert why(target=at(0.5, 0.2, -0.1)) == "OUTSIDE_WORKSPACE" and why(target=at(0.79, 0.79, 0.1)) == "OUT_OF_REACH"
    assert why(target=at(0.05, 0.02, 0.5)) == "OUT_OF_REACH", "inside its own column"
    assert why(elbow=rad(0), shoulder_lift=rad(-0.1), wrist_1=rad(0)) == "OUTSIDE_WORKSPACE", "stretched out it leaves the box"
    assert why(elbow=rad(-3.0)) in ("COLLISION", "OUTSIDE_WORKSPACE"), "folded up the wrist hits the upper arm"
    assert not robot.programs


def test_the_robot_has_the_last_word(robot, arm):
    robot.floor = 0.35  # a safety plane that only the controller knows
    done = arm.tasks.move_to(target=at(0.45, -0.25, 0.15)).run(simulation=False)
    assert done.state == "failed" and done.error["code"] == "OUTSIDE_SAFETY_LIMITS" and robot.top_speed < 1e-6


def slow(runtime, robot, **more):
    """A movement of about four seconds, seen moving."""
    arm = connect(runtime, robot, max_joint_speed=m(0.4, "rad/s"), **more)
    task = arm.tasks.move_joints(shoulder_pan=rad(1.9))
    task.start(simulation=False)
    Daemon.until(lambda: robot.pace > 0.3, 5)
    return arm, task


def test_cancelling_brakes_the_arm(robot, runtime):
    arm, task = slow(runtime, robot)
    task.cancel()
    assert task.wait(5).state == "cancelled" and not robot.motion and not robot.qd.any() and 0.3 < robot.q[0] < 1.8
    assert "stopj(2.000000)" in robot.programs[-1] and robot.stops == ["another program"]
    assert arm.tasks.home().run(simulation=False).ok, "and it can go on afterwards"


def test_pausing(robot, runtime):
    _, task = slow(runtime, robot)
    task.pause()
    Daemon.until(lambda: not robot.motion and not robot.current, 3)
    stood = robot.q.copy()
    time.sleep(0.4)
    assert (robot.q == stood).all() and len(robot.programs) == 2
    task.resume()
    assert task.wait(10).ok and robot.q[0] == pytest.approx(1.9, abs=1e-5) and len(robot.programs) == 3


def test_a_protective_stop_is_a_fault_and_nothing_goes_on_by_itself(robot, runtime):
    arm, task = slow(runtime, robot)
    robot.protective_stop()
    done = task.wait(5)
    assert done.state == "faulted" and done.error["code"] == "PROTECTIVE_STOP"
    robot.rest(1)
    stood = robot.q.copy()
    robot.release()
    time.sleep(0.4)
    assert (robot.q == stood).all() and robot.stops[-1] in ("dashboard", "watchdog")
    with raises("NOT_ARMED"):
        arm.tasks.home().run(simulation=False)


def test_the_robot_stops_by_itself_when_the_driver_dies(robot, runtime):
    _, task = slow(runtime, robot, max_silence=m(0.2, "s"))
    drivers = subprocess.run(["pgrep", "-f", str(FOLDER / "driver.py")], capture_output=True, text=True, check=True).stdout.split()
    mine = [p for p in drivers if f"{os.getpid()}" in _parents(int(p))]
    began = time.monotonic()
    for p in mine:
        os.kill(int(p), signal.SIGKILL)
    Daemon.until(lambda: robot.stops, 2)
    assert mine and robot.stops[-1] == "watchdog" and time.monotonic() - began < 0.5
    robot.rest(1)
    assert robot.q[0] < 1.8 and task.wait(5).state == "faulted"


def _parents(pid: int) -> list[str]:
    out = []
    while pid > 1:
        out.append(str(pid))
        pid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, check=False).stdout.strip() or 0)
    return out


def test_a_cut_network_cable(robot, runtime):
    _, task = slow(runtime, robot, max_silence=m(0.2, "s"))
    robot.cut()
    done = task.wait(5)
    assert done.state == "faulted" and done.error["code"] == "CONNECTION_LOST"
    robot.rest(1)
    assert robot.stops[-1] == "watchdog" and robot.q[0] < 1.8
    Daemon.until(lambda: runtime.call("devices.get", device="ur-1")["link"] != "online", 3)


def test_somebody_stops_it_at_the_control_panel(robot, runtime):
    _, task = slow(runtime, robot)
    robot.stop("control panel")
    done = task.wait(5)
    assert done.state == "failed" and done.error["code"] == "PROGRAM_STOPPED" and not robot.motion


def test_only_one_computer_drives_it(robot, runtime):
    robot.claimed["input_int_register_24"] = object()
    runtime.call("devices.add", device="ur-1", driver="universal-robots", config=settings(robot), auto_connect=False)
    with raises("ROBOT_IN_USE"):
        runtime.call("devices.connect", device="ur-1")


def test_controllers_it_does_not_know(runtime):
    old = Controller(version=(3, 15, 8, 106339))
    try:
        runtime.call("devices.add", device="ur-1", driver="universal-robots", config=settings(old), auto_connect=False)
        with raises("UNSUPPORTED_CONTROLLER"):
            runtime.call("devices.connect", device="ur-1")
    finally:
        old.close()
    runtime.call("devices.add", device="ur-2", driver="universal-robots", config=settings(old), auto_connect=False)
    with raises("NOT_REACHABLE"):
        runtime.call("devices.connect", device="ur-2")
