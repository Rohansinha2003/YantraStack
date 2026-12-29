"""Simulated YantraStack robots as ROS 2 robots: topics, TF, velocity commands, actions and discovery."""

import json
import math
import time

import numpy as np
import pytest
from action_msgs.msg import GoalStatus
from conftest import until
from diagnostic_msgs.msg import DiagnosticArray
from geometry_msgs.msg import PointStamped, TwistStamped
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.duration import Duration
from rclpy.qos import DurabilityPolicy, QoSProfile
from sensor_msgs.msg import BatteryState, CameraInfo, Image, Imu, JointState, LaserScan
from yantra_interfaces.action import ExecuteTask, PickAndPlace
from yantra_interfaces.msg import DeviceList, Event, Readings
from yantra_interfaces.srv import CheckTask, ConnectDevice

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
DONE, STOPPED, CANCELED = GoalStatus.STATUS_SUCCEEDED, GoalStatus.STATUS_ABORTED, GoalStatus.STATUS_CANCELED


@pytest.fixture(scope="module")
def rover(world):
    robot = world.device("sim-rover-01", "sim-mobile", model="rover")
    program = world.launch("yantra_bridge", "robot.launch.py", device="sim-rover-01", robot="rover")
    yield robot
    world.end(program)


@pytest.fixture(scope="module")
def arm(world):
    robot = world.device("sim-arm-01", "sim-arm", model="six-axis")
    program = world.launch("yantra_bridge", "robot.launch.py", device="sim-arm-01", robot="six_axis", namespace="arm")
    yield robot
    world.end(program)


def goal(x, y, heading=0.0, frame="map"):
    out = NavigateToPose.Goal()
    out.pose.header.frame_id = frame
    out.pose.pose.position.x, out.pose.pose.position.y = float(x), float(y)
    out.pose.pose.orientation.z, out.pose.pose.orientation.w = math.sin(heading / 2), math.cos(heading / 2)
    return out


def where(robot):
    base = robot.read("base")["base"]
    return (*base["position"]["value"], base["heading"]["value"])


def heading(rotation):
    return 2 * math.atan2(rotation.z, rotation.w)


def test_the_topics_of_a_rover(world, rover):
    odom, scan, imu = world.heard(Odometry, "odom"), world.heard(LaserScan, "scan"), world.heard(Imu, "imu")
    assert (odom.header.frame_id, odom.child_frame_id) == ("odom", "base_footprint")
    assert len(scan.ranges) == 180 and scan.header.frame_id == "lidar" and imu.linear_acceleration.z == pytest.approx(9.8, abs=0.5)
    age = world.node.get_clock().now().nanoseconds - (scan.header.stamp.sec * 10**9 + scan.header.stamp.nanosec)
    assert 0 <= age < 0.5e9, "stamps are on the clock of this computer"
    battery, readings = world.heard(BatteryState, "battery_state"), world.heard(Readings, "readings")
    assert battery.percentage == pytest.approx(rover.read("battery")["battery"]["charge"]["value"] / 100, abs=0.01)
    assert readings.device == "sim-rover-01" and {r.name: r.unit for r in readings.readings}["motor_left"] == "N m"
    wheels = world.heard(JointState, "joint_states")
    assert sorted(wheels.name) == ["wheel_left", "wheel_right"]
    grid = world.heard(OccupancyGrid, "map", LATCHED)
    cells = np.array(grid.data).reshape(grid.info.height, grid.info.width)
    origin = grid.info.origin.position
    column, row = (int((v - o) / grid.info.resolution) for v, o in ((2.6, origin.x), (0.9, origin.y)))
    assert cells[row, column] == 100 and cells[row, column - 20] == 0 and cells[0].min() == 100, "rack 3 and the south wall are on the map"


def test_the_frames_of_a_rover(world, rover):
    x, y, yaw = where(rover)
    at = world.place("map", "base_footprint")
    assert (at.translation.x, at.translation.y) == pytest.approx((x, y), abs=0.002) and heading(at.rotation) == pytest.approx(yaw, abs=0.002)
    assert world.place("base_footprint", "base_link").translation.z == pytest.approx(0.13), "from the description, by robot_state_publisher"
    assert world.place("base_link", "wheel_left").translation.y == pytest.approx(0.2)
    assert world.place("base_footprint", "lidar").translation.z == pytest.approx(0.29)


def test_velocity_commands_move_the_rover_only_while_they_keep_coming(world, rover):
    publisher = world.node.create_publisher(TwistStamped, "cmd_vel", 1)
    until(publisher.get_subscription_count, what="the bridge to listen to cmd_vel")
    begin = where(rover)

    def drive(seconds, speed, sideways=0.0, late=0.0, frame="base_link"):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            message = TwistStamped()
            message.header.stamp = (world.node.get_clock().now() - Duration(seconds=late)).to_msg()
            message.header.frame_id = frame
            message.twist.linear.x, message.twist.linear.y = speed, sideways
            publisher.publish(message)
            time.sleep(0.05)
    drive(1.0, 0.3, sideways=0.1)
    drive(1.0, 0.3, late=2.0)
    drive(0.5, 0.3, frame="map")
    assert math.dist(where(rover)[:2], begin[:2]) < 0.005, "commands that are sideways, old, or in another frame move nothing"
    drive(2.0, 0.3)
    odom = world.heard(Odometry, "odom")
    assert odom.twist.twist.linear.x == pytest.approx(0.3, abs=0.03)
    time.sleep(1.2)  # nobody says stop
    still = where(rover)
    assert 0.35 < math.dist(still[:2], begin[:2]) < 0.85
    time.sleep(0.3)
    assert math.dist(where(rover)[:2], still[:2]) < 0.002
    until(lambda: not rover.refresh()["status"].get("busy") and world.runtime.call("tasks.list", limit=1)[0]["state"] == "completed", what="the following to end by itself")


def test_the_rover_finds_its_own_way_to_a_goal(world, rover):
    client, feedback = world.action(NavigateToPose, "navigate_to_pose"), []
    result = world.do(client, goal(-3.0, -1.2, 1.0), feedback)
    assert result.status == DONE and result.result.error_code == 0
    x, y, yaw = where(rover)
    assert math.dist((x, y), (-3.0, -1.2)) < 0.04 and yaw == pytest.approx(1.0, abs=0.03)
    assert feedback[-1].distance_remaining < feedback[0].distance_remaining and feedback[-1].current_pose.header.frame_id == "map"


@pytest.mark.parametrize(("wrong", "says"), [(goal(1, 1, frame="odom"), "FRAME_MISMATCH"), (goal(2.6, 0.9), "NO_PATH"), (goal(40, 0), "OUT_OF_RANGE")])
def test_goals_that_cannot_be_reached_say_why(world, rover, wrong, says):
    before = where(rover)
    result = world.do(world.action(NavigateToPose, "navigate_to_pose"), wrong)
    assert result.status == STOPPED and result.result.error_code and says in result.result.error_msg
    assert math.dist(before[:2], where(rover)[:2]) < 0.005


def test_a_newer_goal_replaces_the_old_one_and_can_be_cancelled(world, rover):
    client = world.action(NavigateToPose, "navigate_to_pose")
    first = world.send(client, goal(3.9, 1.0)).get_result_async()
    time.sleep(1.0)
    second = world.send(client, goal(-3.0, -2.0))
    old = world.done(first)
    assert old.status == STOPPED and "newer goal" in old.result.error_msg
    time.sleep(1.0)
    world.done(second.cancel_goal_async())
    ended = world.done(second.get_result_async())
    assert ended.status == CANCELED
    still = where(rover)
    time.sleep(0.5)
    assert math.dist(where(rover)[:2], still[:2]) < 0.005


def test_any_capability_can_be_checked_and_run(world, rover):
    check = world.node.create_client(CheckTask, "check_task")
    assert check.wait_for_service(10)

    def ask(capability, arguments):
        return world.done(check.call_async(CheckTask.Request(capability=capability, arguments_json=arguments)))
    fine = ask("base.navigate_to", '{"destination": "station_a"}')
    assert fine.valid and fine.duration.sec > 2 and json.loads(fine.plan_json)["distance"]["unit"] == "m"
    assert (ask("base.navigate_to", '{"destination": "moon"}').error_code, ask("arm.home", "").error_code, ask("base.turn", "{").error_code) == ("UNKNOWN_LOCATION", "UNSUPPORTED_CAPABILITY", "INVALID_JSON")
    client, feedback = world.action(ExecuteTask, "execute_task"), []
    before = where(rover)[2]
    done = world.do(client, ExecuteTask.Goal(capability="base.turn", arguments_json='{"angle": {"value": 1.0, "unit": "rad"}}'), feedback)
    assert done.status == DONE and done.result.state == "completed" and json.loads(done.result.result_json)["angle"]["value"] == pytest.approx(1.0, abs=0.03)
    assert math.remainder(where(rover)[2] - before, 2 * math.pi) == pytest.approx(1.0, abs=0.03)
    assert feedback and feedback[-1].task == done.result.task
    for arguments, code in (('{"angle": 1.0}', "UNIT_REQUIRED"), ("[1]", "INVALID_JSON")):
        refused = world.do(client, ExecuteTask.Goal(capability="base.turn", arguments_json=arguments)).result
        assert refused.error_code and refused.state == "", (code, refused)


def test_the_joints_and_the_tool_of_an_arm(world, arm):
    names = {n for m in world.heard(JointState, "arm/joint_states", count=6) for n in m.name}
    assert names == {"j1", "j2", "j3", "j4", "j5", "j6", "finger_left"}
    arm.tasks.move_joints(j1={"value": 0.6, "unit": "rad"}, j2={"value": -0.3, "unit": "rad"}, j5={"value": 0.8, "unit": "rad"}).run().raise_for_state()
    time.sleep(0.4)
    tool, at = arm.read("tool")["tool"], world.place("world", "tool")
    assert (at.translation.x, at.translation.y, at.translation.z) == pytest.approx(tuple(tool["position"]["value"]), abs=0.001), "the description and the physics model are the same robot"
    q = tool["orientation"]["value"]
    assert abs(q[0] * at.rotation.w + q[1] * at.rotation.x + q[2] * at.rotation.y + q[3] * at.rotation.z) == pytest.approx(1, abs=1e-4)
    fingers = world.place("finger_left", "finger_right").translation
    assert math.hypot(fingers.x, fingers.y, fingers.z) == pytest.approx(tool["gripper"]["value"] + 0.012, abs=0.02), "the mimic joint moves the other finger"
    assert world.place("world", "table").translation.x == pytest.approx(arm.query("frames")["table"]["position"]["value"][0])


def point(frame, x, y, z):
    out = PointStamped()
    out.header.frame_id = frame
    out.point.x, out.point.y, out.point.z = x, y, z
    return out


def test_pick_and_place(world, arm):
    client, feedback = world.action(PickAndPlace, "arm/pick_and_place"), []
    done = world.do(client, PickAndPlace.Goal(object_id="orange_block", destination="shelf_2"), feedback)
    assert done.status == DONE and done.result.success and done.result.position_error < 0.01
    actual = arm.read("objects")["objects"]["orange_block"]
    assert actual["at"] == "shelf_2" and done.result.position.header.frame_id == "world"
    assert (done.result.position.point.x, done.result.position.point.z) == pytest.approx((actual["position"]["value"][0], actual["position"]["value"][2]), abs=0.003)
    assert {f.stage for f in feedback} & {"Lifting", "Carrying"} or len({f.stage for f in feedback}) > 2
    at = arm.read("objects")["objects"]["red_box"]["position"]["value"]
    done = world.do(client, PickAndPlace.Goal(pick=[point("world", *at)], place=[point("world", 0.05, -0.2, at[2])]))
    assert done.result.success, done.result
    assert arm.read("objects")["objects"]["red_box"]["position"]["value"][:2] == pytest.approx([0.05, -0.2], abs=0.01)
    for wrong, code in ((PickAndPlace.Goal(pick=[point("table", 0.0, 0.0, 0.0)], destination="shelf_1"), "FRAME_MISMATCH"), (PickAndPlace.Goal(object_id="red_box"), ""), (PickAndPlace.Goal(object_id="unicorn", destination="shelf_1"), "UNKNOWN_OBJECT")):
        refused = world.do(client, wrong)
        assert refused.status == STOPPED and not refused.result.success and refused.result.message and math.isnan(refused.result.position_error)
        assert not code or refused.result.error_code == code, refused.result


def test_pictures_fit_their_camera_frame(world, arm):
    """A box of known position is where the picture, the camera model and TF say it is."""
    picture, info, depth = (world.heard(kind, f"arm/overview/{topic}") for kind, topic in ((Image, "image_raw"), (CameraInfo, "camera_info"), (Image, "depth/image_raw")))
    assert picture.encoding == "bgr8" and depth.encoding == "32FC1" and info.header.frame_id == picture.header.frame_id == "overview_optical_frame"
    pixels = np.frombuffer(bytes(picture.data), np.uint8).reshape(picture.height, picture.width, 3).astype(int)
    metres = np.frombuffer(bytes(depth.data), np.float32).reshape(depth.height, depth.width)
    t = world.place("overview_optical_frame", "world")
    q = np.array([t.rotation.w, t.rotation.x, t.rotation.y, t.rotation.z])
    p = np.array(arm.read("objects")["objects"]["red_box"]["position"]["value"])
    w, v = q[0], q[1:]
    seen = p + 2 * np.cross(v, np.cross(v, p) + w * p) + np.array([t.translation.x, t.translation.y, t.translation.z])
    u, v, w = np.array(info.k).reshape(3, 3) @ seen
    blue, green, red = pixels[int(v / w), int(u / w)]
    assert red > 1.5 * max(green, blue) and metres[int(v / w), int(u / w)] == pytest.approx(w, abs=0.05)


def test_an_ordinary_camera_has_pictures_and_no_place(world):
    world.device("eye-1", "painted-camera")
    program = world.launch("yantra_bridge", "robot.launch.py", device="eye-1", namespace="eye")
    try:
        picture, info = world.heard(Image, "eye/main/image_raw"), world.heard(CameraInfo, "eye/main/camera_info")
        assert picture.encoding == "bgr8" and (picture.width, picture.height) == (info.width, info.height) and max(picture.data) > 200
        assert not any(info.k), "zeros mean that it is not calibrated"
    finally:
        world.end(program)


def test_walking_robots_have_all_their_links_in_the_right_place(world):
    robot = world.device("sim-quadruped-01", "sim-mobile", model="quadruped")
    program = world.launch("yantra_bridge", "robot.launch.py", device="sim-quadruped-01", robot="quadruped", namespace="dog", frame_prefix="dog/")
    try:
        robot.tasks.turn(angle={"value": 0.7, "unit": "rad"}).run().raise_for_state()
        time.sleep(0.5)
        bodies = robot.query("scene")["moving"]
        for link in ("front_left_foot", "rear_right_shank"):
            at, pose = world.place("map", f"dog/{link}").translation, robot.read("poses")["poses"]["bodies"][bodies.index(link)]
            assert (at.x, at.y, at.z) == pytest.approx(tuple(pose[:3]), abs=0.004), link
    finally:
        world.end(program)


def test_when_the_bridge_ends_the_robot_stops(world, rover):
    program = world.launch("yantra_bridge", "robot.launch.py", device="sim-rover-01", namespace="other", navigate=True)
    moving = world.send(world.action(NavigateToPose, "other/navigate_to_pose"), goal(3.9, 1.0))
    assert moving.accepted
    until(lambda: rover.read("base")["base"]["speed"]["value"] > 0.3, what="the rover to move")
    world.end(program)
    until(lambda: rover.read("base")["base"]["speed"]["value"] == 0, 5, "the rover to stop")
    last = next(t for t in world.runtime.call("tasks.list", device="sim-rover-01", limit=5) if t["capability"] == "base.navigate_to")
    assert last["state"] == "cancelled"
    assert "the program that started it has gone" in [t["reason"] for t in world.runtime.call("tasks.get", task=last["id"])["transitions"]]


def test_physical_devices_do_not_move_without_being_asked_twice(world):
    rig = world.device("rig-1", "test-rig")
    assert not rig.simulated
    motion = next(c for c in rig.capabilities() if rig.describe(c)["physical_motion"])
    codes = []
    for hardware in (False, True):
        program = world.launch("yantra_bridge", "robot.launch.py", device="rig-1", namespace=f"rig{int(hardware)}", hardware=hardware)
        client = world.action(ExecuteTask, f"rig{int(hardware)}/execute_task")
        arguments = {k: {"value": 1, "unit": v["unit"], **({"frame": v["frame"]} if "frame" in v else {})} if "unit" in v else 1 for k, v in rig.describe(motion)["params"].items() if v.get("required")}
        codes.append(world.do(client, ExecuteTask.Goal(capability=motion, arguments_json=json.dumps(arguments))).result.error_code)
        world.end(program)
    assert codes == ["HARDWARE_NOT_CONFIRMED", "PHYSICAL_MOTION_DISABLED"], codes


def test_discovery(world, rover):
    program = world.start("ros2", "run", "yantra_bridge", "yantra_discovery")
    try:
        found = {d.id: d for d in world.heard(DeviceList, "yantra/devices", LATCHED).devices}
        assert found["sim-rover-01"].simulated and "base.navigate_to" in found["sim-rover-01"].capabilities and found["sim-rover-01"].link == "online"
        world.runtime.call("devices.add", device="uno-9", driver="virtual-uno", auto_connect=False)
        events = []
        world.node.create_subscription(Event, "yantra/events", events.append, 50)
        connect = world.node.create_client(ConnectDevice, "yantra/connect_device")
        assert connect.wait_for_service(10)
        assert world.done(connect.call_async(ConnectDevice.Request(device="uno-9", connect=True))).success
        until(lambda: any(e.topic == "device.state" and e.device == "uno-9" for e in events), what="an event")
        nobody = world.done(connect.call_async(ConnectDevice.Request(device="nobody", connect=True)))
        assert not nobody.success and nobody.error_code == "UNKNOWN_DEVICE"
        until(lambda: any(s.hardware_id == "uno-9" and s.level == b"\0" for s in world.heard(DiagnosticArray, "/diagnostics").status), what="healthy diagnostics")
    finally:
        world.end(program)
