"""What the ROS bridge publishes, checked against the simulated robots themselves. Needs no ROS."""

import base64
import math
import sys
import time
from types import SimpleNamespace as N

import cv2
import mujoco
import numpy as np
import pytest
from conftest import ROOT
from yantra_sim import urdf
from yantra_sim.arm import ArmDriver
from yantrastack.driver import Execution

sys.path.insert(0, str(ROOT / "robotics/ros2/src/yantra_bridge"))
from yantra_bridge import conversions as c


@pytest.fixture(scope="module", params=["rover", "quadruped", "humanoid"])
def walker(request):
    d = urdf.mobile(request.param)
    d.initialize(request.param, {"speed": 0})
    d.connect()
    args = {"position": {"value": [-3.4, -1.6], "unit": "m", "frame": "map"}, "heading": {"value": 2.1, "unit": "rad"}}
    d.execute(Execution("t", "base.navigate_to", args, d.validate_command("base.navigate_to", args)["basis"]))
    with d.e.lock:  # as if the wheels had slipped a lot
        d.odometry = np.array([3.0, 0.4, -1.2])
    yield d
    d.disconnect()


@pytest.fixture(scope="module")
def arm():
    d = ArmDriver()
    d.initialize("arm", {"speed": 0})
    d.connect()
    yield d
    d.disconnect()


def chain(frames, child):
    """Position and orientation of a frame in the root of the tree."""
    p, q = np.zeros(3), (1.0, 0.0, 0.0, 0.0)
    while child in frames:
        t = frames[child]["transform"]
        move, turn = [t["translation"][k] for k in "xyz"], [t["rotation"][k] for k in "wxyz"]
        p, q = np.array(move) + c.rotate(turn, p), c.multiply(turn, q)
        child = frames[child]["header"]["frame_id"]
    return child, p, q


def same_turn(a, b):
    return abs(abs(float(np.dot(a, b))) - 1) < 1e-4


def test_quaternions_agree_with_the_physics_engine():
    random = np.random.default_rng(1)
    for _ in range(300):
        a, b = (v / np.linalg.norm(v) for v in random.normal(size=(2, 4)))
        m, back, product, turned, v = np.zeros(9), np.zeros(4), np.zeros(4), np.zeros(3), random.normal(size=3)
        mujoco.mju_quat2Mat(m, a)
        mujoco.mju_mat2Quat(back, m)
        assert same_turn(c.from_matrix(m), back)
        mujoco.mju_mulQuat(product, a, b)
        assert c.multiply(a, b) == pytest.approx(product)
        mujoco.mju_rotVecQuat(turned, v, a)
        assert c.rotate(a, v) == pytest.approx(turned)
    for m in ([1, 0, 0, 0, -1, 0, 0, 0, -1], [-1, 0, 0, 0, 1, 0, 0, 0, -1], [-1, 0, 0, 0, -1, 0, 0, 0, 1]):  # half turns are the hard case
        mujoco.mju_mat2Quat(back, np.array(m, float))
        assert same_turn(c.from_matrix(m), back)


def test_the_frames_of_a_robot_lead_to_where_it_is(walker):
    state = walker.read_state()["channels"]
    frames = walker.query("frames", {})
    tree = {t["child_frame_id"]: t for t in [*c.moving_frames(state), *c.fixed_frames(frames)]}
    root, p, q = chain(tree, "base_footprint")
    x, y, yaw = walker.pose()  # walking robots sway by a millimetre while they stand
    assert root == "world" and p == pytest.approx((x, y, 0), abs=0.002) and same_turn(q, c.upright(yaw)), "world -> map -> odom -> base_footprint corrects the drift"
    assert tree["odom"]["header"]["frame_id"] == "map" and tree["base_footprint"]["header"]["frame_id"] == "odom"
    _, p, _ = chain(tree, "lidar")
    ex, ey, _ = walker.eye()
    assert p == pytest.approx((ex, ey, walker.lidar_at[1]), abs=0.002)
    if "body" in state:
        _, p, q = chain(tree, "base_link")
        assert p == pytest.approx(walker.e.data.xpos[walker.trunk_id], abs=0.002) and same_turn(q, walker.e.data.xquat[walker.trunk_id])
    # With a description, the bridge leaves the links that robot_state_publisher places alone, except for the root.
    links = c.described_links(urdf.export_mobile(walker.e.model, "rover" if walker.trunk == "chassis" else "legs"))
    again = {t["child_frame_id"] for t in [*c.moving_frames(state, links), *c.fixed_frames(frames, links)]}
    assert not again & links and ("base_link" in again) == ("body" in state) and "base_footprint" in again
    assert "odom" not in {t["child_frame_id"] for t in c.moving_frames(state, links, localize=False)}


def test_the_scan_the_map_and_the_motion(walker):
    state = walker.read_state()["channels"]
    scan = c.laser_scan(state, 0.05)
    assert len(scan["ranges"]) == 180 and scan["angle_max"] == pytest.approx(math.pi - math.pi / 90, abs=1e-3)
    assert all(r == math.inf or 0 < r <= 8 for r in scan["ranges"])
    grid = c.occupancy_grid(walker.query("map", {}))
    info, cells = grid["info"], np.array(grid["data"]).reshape(grid["info"]["height"], grid["info"]["width"])
    assert set(np.unique(cells)) == {0, 100}
    # The end of every beam that hits a shelf or a wall lies in or beside an occupied cell. That needs scan, frames and map to agree.
    x, y, yaw = walker.eye()
    hits = [(x + r * math.cos(yaw + a), y + r * math.sin(yaw + a)) for r, a in zip(scan["ranges"], np.arange(180) * scan["angle_increment"] + scan["angle_min"], strict=True) if r < 8]
    on = 0
    for hx, hy in hits:
        i, j = (hx - info["origin"]["position"]["x"]) / info["resolution"], (hy - info["origin"]["position"]["y"]) / info["resolution"]
        near = cells[max(0, int(j) - 1):int(j) + 2, max(0, int(i) - 1):int(i) + 2]
        on += near.size > 0 and near.max() == 100
    assert len(hits) > 50 and on / len(hits) > 0.9, f"{on} of {len(hits)}"
    odometry = c.odometry(state)
    assert odometry["pose"]["pose"]["position"] == pytest.approx(c.xyz((3.0, 0.4, 0)), abs=0.01) and odometry["child_frame_id"] == "base_footprint"
    for _ in range(150):  # a robot that has just arrived on its legs still shifts its weight
        imu = c.imu(walker.read_state()["channels"])
        if abs(imu["linear_acceleration"]["z"] - 9.8) < 1.5:
            break
        time.sleep(0.02)
    assert imu["orientation_covariance"][0] == -1 and imu["linear_acceleration"]["z"] == pytest.approx(9.8, abs=1.5) and imu["header"]["frame_id"] == ("base_footprint" if walker.trunk == "chassis" else "base_link")


def test_the_battery(walker):
    state = walker.read_state()["channels"]
    battery = c.battery_state(state)
    assert battery["percentage"] == pytest.approx(0.92, abs=0.01) and battery["power_supply_status"] == c.DISCHARGING and battery["current"] < 0 and math.isnan(battery["temperature"])
    state["battery"] |= {"power": {"value": -100, "unit": "W"}, "charging": True}
    battery = c.battery_state(state)
    assert battery["current"] > 0 and battery["power_supply_status"] == c.CHARGING
    assert math.isnan(c.battery_state({"battery": {"charge": {"value": 50, "unit": "%"}, "charging": False}})["voltage"])


def test_joints_and_the_gripper_of_an_arm(arm):
    state = arm.read_state()["channels"]
    joints, finger = c.joint_states(state, ("finger_left", 0.072, -2.0))
    assert joints["name"] == ["j1", "j2", "j3", "j4", "j5", "j6"] and len(joints["velocity"]) == 6
    assert finger["position"] == [pytest.approx(float(arm.e.data.joint("finger_left").qpos[0]), abs=1e-4)]
    (only,) = c.joint_states({"joints": {"a": {"value": 1, "unit": "rad"}}, "encoders": {}}, None, {"left": "wheel"})
    assert only["velocity"] == [], "unknown speeds are left out, not written as zero"
    with pytest.raises(c.Refused, match="radians or metres"):
        list(c.joint_states({"joints": {"a": {"value": 90, "unit": "deg"}}}))
    names = {t["child_frame_id"] for t in [*c.moving_frames(state), *c.fixed_frames(arm.query("frames", {}))]}
    assert names == {"tool", "table"}
    assert {r["name"]: r["unit"] for r in c.readings(state)}["gripper_force"] == "N"


def test_things_appear_in_the_picture_where_the_camera_frame_says(arm):
    """Projects known objects with the published frame and intrinsics, and finds their colours there."""
    for camera in ("overview", "top"):
        shot = arm.query("camera", {"name": camera, "depth": True})
        info, frame = c.camera_info(shot, "eye"), c.camera_transform(shot, "eye")
        picture = cv2.imdecode(np.frombuffer(base64.b64decode(shot["image"]), np.uint8), cv2.IMREAD_COLOR).astype(int)
        depth = cv2.imdecode(np.frombuffer(base64.b64decode(shot["depth"]), np.uint8), cv2.IMREAD_UNCHANGED) / 10000
        t, q = ([frame["transform"][k][a] for a in axes] for k, axes in (("translation", "xyz"), ("rotation", "wxyz")))
        k = np.array(info["k"]).reshape(3, 3)
        for name, channel in (("red_box", 2), ("blue_block", 0)):
            p, _ = c.seen_from(t, q, arm.objects()[name]["position"]["value"], (1, 0, 0, 0))
            u, v, w = k @ np.array(p)
            assert w > 0.3, "in front of the camera, which looks along z"
            pixel = picture[int(v / w), int(u / w)]
            assert pixel[channel] == pixel.max() and pixel[channel] > 1.5 * np.sort(pixel)[1], (camera, name, pixel)
            assert depth[int(v / w), int(u / w)] == pytest.approx(w, abs=0.04), "depth is measured along z, as ROS expects"
    with pytest.raises(c.Refused, match="unknown way"):
        c.camera_transform(shot | {"convention": "z forward"}, "eye")


def test_a_device_with_other_units_is_not_misread(walker):
    state = walker.read_state()["channels"]
    state["odometry"]["position"]["unit"] = "mm"
    with pytest.raises(c.Refused) as caught:
        c.odometry(state)
    assert caught.value.code == "UNIT_MISMATCH"
    state["base"]["position"]["frame"] = "room"
    state["odometry"]["position"]["unit"] = "m"
    with pytest.raises(c.Refused) as caught:
        list(c.moving_frames(state))
    assert caught.value.code == "FRAME_MISMATCH"
    with pytest.raises(c.Refused, match="reported nothing"):
        c.read(None, "m")


def test_the_scanner_fails_and_gps_heights(walker):
    assert c.laser_scan({"lidar": {"available": False}}) is None
    fix = {"latitude": {"value": 47.1, "unit": "deg"}, "longitude": {"value": 8.2, "unit": "deg"}, "altitude": {"value": 440, "unit": "m"}, "accuracy": {"value": 3, "unit": "m"}}
    out = c.nav_sat_fix({"gps": fix})
    assert math.isnan(out["altitude"]) and out["position_covariance"][0] == 9, "a height over an unknown surface is not published as one over the ellipsoid"


def twist(vx=0.0, vy=0.0, vz=0.0, rx=0.0, ry=0.0, rz=0.0):
    return N(linear=N(x=vx, y=vy, z=vz), angular=N(x=rx, y=ry, z=rz))


def pose(frame="map", x=1.0, y=2.0, z=0.0, q=(1, 0, 0, 0)):
    return N(header=N(frame_id=frame), pose=N(position=N(x=x, y=y, z=z), orientation=N(w=q[0], x=q[1], y=q[2], z=q[3])))


def test_velocity_commands():
    assert c.set_points(twist(0.3, rz=-0.5)) == {"speed": {"value": 0.3, "unit": "m/s"}, "turn_rate": {"value": -0.5, "unit": "rad/s"}}
    for wrong, says in ((twist(0.3, vy=0.1), "linear.y = 0.1"), (twist(rx=0.2, vz=1), "linear.z = 1 and angular.x = 0.2"), (twist(math.nan), "not finite")):
        with pytest.raises(c.Refused, match=says):
            c.set_points(wrong)


def test_navigation_goals():
    goal = c.navigation_goal(pose(q=c.upright(-2.5)))
    assert goal["position"] == {"value": [1.0, 2.0], "unit": "m", "frame": "map"} and goal["heading"]["value"] == pytest.approx(-2.5)
    assert abs(c.navigation_goal(pose(q=c.upright(2 * math.pi - 0.1)))["heading"]["value"] + 0.1) < 1e-9
    tilted = (math.cos(0.2), math.sin(0.2), 0, 0)
    for wrong, code in ((pose("odom"), "FRAME_MISMATCH"), (pose(""), "FRAME_MISMATCH"), (pose(q=(0, 0, 0, 0)), "INVALID_POSE"), (pose(q=tilted), "INVALID_POSE"), (pose(z=0.5), "INVALID_POSE"), (pose(x=math.inf), "INVALID_POSE")):
        with pytest.raises(c.Refused) as caught:
            c.navigation_goal(wrong)
        assert caught.value.code == code


def test_points_only_in_the_frame_that_the_device_wants():
    where = N(header=N(frame_id="world"), point=N(x=0.1, y=0.2, z=0.3))
    assert c.point(where, "world") == {"value": [0.1, 0.2, 0.3], "unit": "m", "frame": "world"}
    with pytest.raises(c.Refused, match="It has to be in the frame table"):
        c.point(where, "table")


def test_maps_that_do_not_add_up_are_refused():
    good = {"layout": "rows from south to north, 1 is occupied, ? is unknown", "rows": ["010", "00?"], "width": 3, "height": 2, "origin": {"value": [0, 0], "unit": "m", "frame": "map"}, "resolution": {"value": 0.1, "unit": "m"}}
    assert c.occupancy_grid(good)["data"] == [0, 100, 0, 0, 0, -1]
    for change in ({"width": 4}, {"height": 1}, {"layout": "columns"}, {"rows": ["010", "00x"]}):
        with pytest.raises(c.Refused):
            c.occupancy_grid(good | change)


def test_durations():
    assert c.duration(1.5) == {"sec": 1, "nanosec": 500000000} and c.duration(-1) == {"sec": 0, "nanosec": 0} and c.duration(0.9999999999)["sec"] == 1


def test_a_camera_that_nobody_calibrated_says_so():
    """sensor_msgs/CameraInfo: "If the camera is uncalibrated, the matrices D, K, R, P should be left zeroed out." """
    info = c.camera_info({"width": 640, "height": 360, "image": "", "simulated": False}, "eye")
    assert (info["width"], info["height"]) == (640, 360) and not any(info["k"] + info["r"] + info["p"]) and len(info["p"]) == 12
