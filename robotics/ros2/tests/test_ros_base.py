"""The driver ros2-base makes a device of any robot that runs ROS 2.

The whole loop runs here: YantraStack -> driver -> Nav2 and cmd_vel -> bridge -> simulated rover. The driver
cannot know that this robot is simulated, so everything that protects hardware is in force.
"""

import json
import math
import os
import subprocess
import time

import pytest
import yantrastack as y
from conftest import ROOT, until
from geometry_msgs.msg import TwistStamped

COMMISSIONING = {"approved_by": "test", "emergency_stop_tested": True, "limits_reviewed": True, "risk_assessment_done": True}
SETTINGS = {"max_speed": {"value": 0.5, "unit": "m/s"}, "max_turn_rate": {"value": 1.0, "unit": "rad/s"}, "radius": {"value": 0.33, "unit": "m"},
            "calibration": "2026-12-26", "places": "station_a=-1.5,0.5,0; dock=-4.2,-2.6,1.5708", "domain_id": int(os.environ["ROS_DOMAIN_ID"])}


@pytest.fixture(scope="module")
def pair(world):
    """The simulated rover, and the same rover as YantraStack sees it through ROS."""
    rover = world.device("sim-rover-01", "sim-mobile", model="rover")
    program = world.launch("yantra_navigation", "navigation.launch.py", device=rover.id)
    until(lambda: "Managed nodes are active" in world.log.read_text(), 90, "Nav2")
    robot = world.device("robot-1", "ros2-base", **SETTINGS)
    yield rover, robot
    world.end(program)


def speed(value, turn):
    return {"speed": {"value": value, "unit": "m/s"}, "turn_rate": {"value": turn, "unit": "rad/s"}}


def where(robot):
    base = robot.read("base")["base"]
    return (*base["position"]["value"][:2], base["heading"]["value"])


def test_it_reports_what_the_robot_publishes(pair):
    rover, robot = pair
    assert not robot.simulated and set(robot.interfaces) == {"Device", "MobileBase", "LiDAR", "IMU", "Battery", "Sensor"}
    assert robot.capabilities() == ["base.follow_velocity", "base.navigate_to"]
    assert robot.describe("base.follow_velocity")["steering"]["params"]["speed"]["max"] == 0.5
    a, b = rover.read(), robot.read()
    assert where(robot) == pytest.approx(where(rover), abs=0.01)
    assert b["battery"]["charge"]["value"] == pytest.approx(a["battery"]["charge"]["value"], abs=0.5)
    assert b["imu"]["acceleration"]["value"][2] == pytest.approx(9.81, abs=0.2)
    near = [(p, q) for p, q in zip(a["lidar"]["ranges"]["value"], b["lidar"]["ranges"]["value"], strict=True) if p is not None and q is not None]
    assert len(near) > 100 and all(p == pytest.approx(q, abs=0.05) for p, q in near)
    assert a["lidar"]["first_angle"] == pytest.approx(b["lidar"]["first_angle"], abs=1e-4)
    one, two = rover.query("map"), robot.query("map")
    assert (one["width"], one["height"]) == (two["width"], two["height"]) and one["rows"][0] == two["rows"][0]
    assert two["origin"]["value"] == pytest.approx(one["origin"]["value"], abs=1e-6)
    assert robot.query("frames")["lidar"]["position"]["value"] == pytest.approx(rover.query("frames")["lidar"]["position"]["value"], abs=0.002)


def test_it_does_not_move_before_a_person_has_released_it(world, pair):
    _, robot = pair
    task = robot.tasks.navigate_to(destination="station_a")
    plan = task.plan()
    assert plan.valid and plan.data["distance"]["value"] > 4, "planning is allowed, and Nav2 did it"
    for allow, commission, code in ((False, False, "PHYSICAL_MOTION_DISABLED"), (True, False, "NOT_COMMISSIONED"), (True, True, "NOT_ARMED")):
        world.runtime.call("config.set", key="safety.allow_physical_motion", value=allow)
        if commission:
            world.runtime.call("devices.commission", device=robot.id, record=COMMISSIONING)
        with pytest.raises(y.YantraError) as refused:
            robot.tasks.navigate_to(destination="station_a").run(simulation=False).raise_for_state()
        assert refused.value.code == code
    assert where(robot) == pytest.approx((-4.2, -2.6, 1.5708), abs=0.02)


@pytest.fixture
def armed(world, pair):
    _, robot = pair
    world.runtime.call("config.set", key="safety.allow_physical_motion", value=True)
    world.runtime.call("devices.commission", device=robot.id, record=COMMISSIONING)
    world.runtime.call("devices.arm", device=robot.id, ttl_s=120)
    yield pair
    world.runtime.call("devices.disarm", device=robot.id)


def test_goals_that_cannot_work_are_refused(pair):
    _, robot = pair
    for args, code in (({"destination": "moon"}, "UNKNOWN_LOCATION"), ({"position": {"value": [2.6, 0.9], "unit": "m", "frame": "map"}}, "NO_PATH"),
                       ({"position": {"value": [40, 0], "unit": "m", "frame": "map"}}, "OUT_OF_WORKSPACE")):
        plan = robot.tasks.navigate_to(**args).plan()
        assert not plan.valid and plan.issues[0]["code"] == code
    with pytest.raises(y.InvalidArguments) as refused:
        robot.tasks.navigate_to(position={"value": [1, 1], "unit": "m", "frame": "odom"}).plan()
    assert refused.value.code == "FRAME_MISMATCH"


def test_nav2_takes_it_to_a_place(armed):
    rover, robot = armed
    done = robot.tasks.create("base.navigate_to", destination="station_a", timeout_s=90).run(simulation=False).raise_for_state()
    assert done.data["error"]["value"] < 0.12 and math.dist(where(rover)[:2], (-1.5, 0.5)) < 0.12
    assert done.data["distance"]["value"] > 4


def test_cancelling_stops_the_robot(armed):
    rover, robot = armed
    task = robot.tasks.create("base.navigate_to", destination="dock", timeout_s=90)
    task.start(simulation=False)
    until(lambda: rover.read("base")["base"]["speed"]["value"] > 0.2, 20, "the robot to drive")
    task.cancel()
    assert task.wait(10).state == "cancelled"
    assert abs(rover.read("base")["base"]["speed"]["value"]) < 0.03


def test_steering_and_what_stops_it(world, armed):
    rover, robot = armed
    sent = []
    listener = world.node.create_subscription(TwistStamped, "cmd_vel", lambda m: sent.append(m.twist.linear.x), 10)
    task = robot.tasks.create("base.follow_velocity", while_connected=True, linger={"value": 0.5, "unit": "s"})
    task.start(simulation=False)
    began = where(rover)
    for _ in range(20):
        task.steer(**speed(-0.2, 0.0))
        time.sleep(0.05)
    assert math.dist(where(rover)[:2], began[:2]) > 0.05, "it follows"
    with pytest.raises(y.YantraError) as refused:
        task.steer(**speed(0.9, 0.0))
    assert refused.value.code == "OUT_OF_RANGE", "faster than this robot may drive"
    done = task.wait(10)  # no more updates
    assert done.state == "completed" and abs(rover.read("base")["base"]["speed"]["value"]) < 0.03
    assert min(sent) == pytest.approx(-0.2, abs=0.01) and sent[-1] == 0
    world.node.destroy_subscription(listener)


def test_a_robot_that_goes_silent_is_lost_and_disarmed(world, armed):
    """The bridge plays the robot here. It is stopped in the middle of a drive."""
    rover, robot = armed
    task = robot.tasks.create("base.navigate_to", destination="dock", timeout_s=90)
    task.start(simulation=False)
    until(lambda: rover.read("base")["base"]["speed"]["value"] > 0.2, 20, "the robot to drive")
    subprocess.run(["pkill", "-STOP", "-f", "lib/yantra_bridge/yantra_robot"], check=True)
    try:
        done = task.wait(20)
        assert done.state == "faulted" and done.error["code"] == "CONNECTION_LOST", done
        state = until(lambda: (d := world.runtime.call("devices.get", device=robot.id))["link"] != "online" and d, 10, "the runtime to notice")
        assert state["armed_until"] is None
        assert abs(rover.read("base")["base"]["speed"]["value"]) < 0.03, "the robot stopped by itself when cmd_vel stopped"
    finally:
        subprocess.run(["pkill", "-CONT", "-f", "lib/yantra_bridge/yantra_robot"], check=True)
    until(lambda: world.runtime.call("devices.get", device=robot.id)["link"] == "online", 40, "the robot to come back")
    assert world.runtime.call("devices.get", device=robot.id)["armed_until"] is None, "nothing goes on by itself"
    assert abs(rover.read("base")["base"]["speed"]["value"]) < 0.03


def test_the_driver_keeps_the_promises_of_the_conformance_suite(pair):
    words = [f"--set={k}={json.dumps(v) if isinstance(v, dict) else v}" for k, v in SETTINGS.items()]
    out = subprocess.run([ROOT / ".venv/bin/yantra", "drivers", "test", ROOT / "drivers/mobile-robots/ros2-base", "--json", *words], capture_output=True, text=True, timeout=120,
                         env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})  # YantraStack's own Python, not that of ROS
    assert out.returncode == 0, out.stdout + out.stderr
    checks = {c["name"]: c["result"] for c in json.loads(out.stdout)["checks"]}
    assert "fail" not in checks.values() and list(checks.values()).count("ok") > 8, checks
