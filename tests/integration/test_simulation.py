"""The simulated robots: physics against known formulas, planning, tasks and faults."""

import base64
import itertools
import math
import threading

import mujoco
import numpy as np
import pytest
from yantra_sim import cell
from yantra_sim.arm import ArmDriver
from yantra_sim.mobile import RoverDriver
from yantra_sim.planning import Motion, Path, Scene, tool_rotation
from yantra_sim.warehouse import RACKS
from yantrastack.driver import Cancelled, Execution, TaskFailed

ROBOTS = ["six-axis", "scara", "gantry"]


def world(*p):
    return {"value": list(p), "unit": "m", "frame": "world"}


def start(driver, **config):
    driver.initialize("test", {"speed": 0, **config})
    driver.connect()
    return driver


@pytest.fixture(params=ROBOTS)
def arm(request):
    d = start(ArmDriver(), model=request.param)
    yield d
    d.disconnect()


@pytest.fixture
def six():
    d = start(ArmDriver(), model="six-axis")
    yield d
    d.disconnect()


@pytest.fixture
def rover():
    d = start(RoverDriver())
    yield d
    d.disconnect()


def do(driver, capability, /, **args):
    plan = driver.validate_command(capability, args)
    assert plan["valid"], plan["issues"]
    return driver.execute(Execution(f"t-{capability}", capability, args, plan["basis"]))


def refusal(driver, capability, /, **args):
    plan = driver.validate_command(capability, args)
    assert not plan["valid"]
    return plan["issues"][0]["code"]


# --- Physics and geometry against formulas ---

def test_free_fall_and_friction_match_the_formulas():
    m = mujoco.MjModel.from_xml_string(cell.workcell(None))
    d = mujoco.MjData(m)
    d.joint("orange_block").qpos[:3] = (0, 0, 0.5)
    while d.time < 0.25:
        mujoco.mj_step(m, d)
    fallen = 0.5 - d.joint("orange_block").qpos[2]
    assert fallen == pytest.approx(0.5 * 9.81 * d.time**2, rel=0.02)
    # A block on the table starts to slide once the push passes friction x weight, and not before.
    grip = max(m.geom("table").friction[0], m.geom("blue_block").friction[0]) * m.body("blue_block").mass[0] * 9.81
    for push, slides in ((0.85 * grip, False), (1.15 * grip, True)):
        mujoco.mj_resetData(m, d)
        for _ in range(100):
            mujoco.mj_step(m, d)
        x = d.joint("blue_block").qpos[0]
        d.body("blue_block").xfrc_applied[0] = -push
        for _ in range(100):
            mujoco.mj_step(m, d)
        assert (abs(d.joint("blue_block").qpos[0] - x) > 0.005) == slides


def test_scara_and_gantry_kinematics_match_the_formulas():
    for model in ("scara", "gantry"):
        a = cell.ARMS[model]
        d = start(ArmDriver(), model=model)
        rng = np.random.default_rng(1)
        for q in rng.uniform(d.planner.low, d.planner.high, (50, len(a.joints))):
            p, r = d.planner.forward(q)
            if model == "scara":
                expected = [cell.BASE[0] + 0.28 * math.cos(q[0]) + 0.22 * math.cos(q[0] + q[1]), cell.BASE[1] + 0.28 * math.sin(q[0]) + 0.22 * math.sin(q[0] + q[1]), 0.220 - q[2]]
            else:
                expected = [q[0], q[1], 0.218 - q[2]]
            assert np.allclose(p, expected, atol=1e-9) and np.allclose(r[:, 2], [0, 0, -1])
        d.disconnect()


def test_inverse_kinematics_undoes_forward_kinematics(arm):
    rng, found, tried = np.random.default_rng(3), 0, 0
    for q in rng.uniform(arm.planner.low, arm.planner.high, (150, len(arm.joints))):
        p, r = arm.planner.forward(q)
        if not (0.02 < p[2] < 0.20) or abs(p[0]) > 0.4 or abs(p[1]) > 0.25:
            continue
        yaw = math.atan2(r[1, 0], r[0, 0])
        tried += 1
        for s in arm.planner.inverse(p, tool_rotation(yaw), [arm.home]):
            again, _ = arm.planner.forward(s)
            assert np.linalg.norm(again - p) < 2e-4 and (s >= arm.planner.low).all() and (s <= arm.planner.high).all()
            found += 1
    assert tried > 5 and found >= 0.7 * tried


def test_motion_starts_and_stops_gently_and_keeps_its_speed_limits():
    path = Path(np.array([[0.0, 0.0], [1.0, 0.5], [2.0, 0.0]]), np.array([0.5, 0.5]))  # full speed is 2 rad/s
    m, dt, speeds = Motion(path), 0.002, [0.0]
    while not m.finished:
        q = m.advance(dt)
        speeds.append(m.velocity[0])
    assert np.allclose(q, [2, 0]) and max(speeds) <= 2.0 + 1e-6
    assert np.abs(np.diff(speeds[:-1])).max() < 1.05 * 2.0 * dt / Motion.RAMP and speeds[-2] < 0.025 * 2.0  # it creeps the last bit
    m = Motion(path)
    for _ in range(300):
        m.advance(dt)
    m.hold = True
    for _ in range(300):
        m.advance(dt)
    stopped = m.advance(dt)
    assert m.rate == 0 and not m.finished and np.allclose(m.advance(dt), stopped)


# --- The same tasks on different robots ---

def test_one_task_runs_on_every_arm(arm):
    for thing, place in (("orange_block", "shelf_2"), ("red_box", "shelf_1")):
        result = do(arm, "arm.pick_and_place", object_id=thing, destination=place)
        assert result["at"] == place and result["error"]["value"] < 0.003
        assert arm.read_state(["objects"])["channels"]["objects"][thing]["at"] == place
    assert np.abs(arm.engine.data.qpos[arm.planner.qadr] - arm.home).max() < 0.02
    assert arm.unexpected_contact(set()) == ""


def test_the_first_prototype_task_still_works_and_its_far_target_is_still_scara_only(arm):
    assert do(arm, "arm.pick_and_place", pick=world(-0.15, -0.14, 0.02), place=world(0.03, 0.10, 0.02))["error"]["value"] < 0.003
    far = {"object_id": "red_box", "place": world(0.25, -0.14, 0.03)}
    if arm.arm.model == "scara":
        assert refusal(arm, "arm.pick_and_place", **far) == "OUTSIDE_WORKSPACE"
    else:
        assert do(arm, "arm.pick_and_place", **far)["error"]["value"] < 0.005


def test_impossible_requests_are_refused_with_a_reason(arm):
    before = arm.engine.data.qpos.copy()
    assert refusal(arm, "arm.pick_and_place", object_id="cup", destination="shelf_1") == "UNKNOWN_OBJECT"
    assert refusal(arm, "arm.pick_and_place", object_id="red_box", destination="attic") == "UNKNOWN_LOCATION"
    assert refusal(arm, "arm.pick_and_place", pick=world(0, 0, 0.02), destination="shelf_1") == "UNKNOWN_OBJECT"
    assert refusal(arm, "arm.move_to", target=world(3, 0, 0.1)) == "OUTSIDE_WORKSPACE"
    assert refusal(arm, "arm.move_to", target=world(0, 0, 0.001)) in ("COLLISION", "JOINT_LIMIT", "OUT_OF_REACH")
    assert np.allclose(arm.engine.data.qpos, before, atol=1e-4)


def test_a_full_shelf_and_a_tipped_object_are_refused(six):
    for thing in ("blue_block", "orange_block", "red_box"):
        do(six, "arm.pick_and_place", object_id=thing, destination="shelf_1")
    assert refusal(six, "arm.pick_and_place", object_id="green_cylinder", destination="shelf_1") == "LOCATION_OCCUPIED"
    six.engine.place("green_cylinder", (0.08, -0.06, 0.019), (math.sqrt(0.5), math.sqrt(0.5), 0, 0))
    assert refusal(six, "arm.pick_and_place", object_id="green_cylinder", destination="tray") == "OBJECT_TIPPED"


def test_planned_paths_touch_nothing_even_when_checked_more_finely(arm):
    now, qpos = arm.engine.data.qpos[arm.planner.qadr].copy(), arm.engine.data.qpos.copy()
    for target in ([0.05, 0.05, 0.15], [-0.02, -0.15, 0.12], [-0.05, 0.20, 0.17]):
        try:
            goal = arm.planner.reachable(np.array(target), tool_rotation(0.3), [now, arm.home], "The target", many=True)[0]
            path = arm.planner.travel(Scene(qpos), now, goal)
        except Exception as exc:
            pytest.fail(str(exc))
        for a, b in itertools.pairwise(path):
            for t in np.linspace(0, 1, 6):
                assert arm.planner.collision(Scene(qpos), a + (b - a) * t) is None


def test_the_planner_goes_around_an_obstacle(six):
    """A tall obstacle in the direct way: the straight path is blocked, the planned one is not."""
    for thing, x in (("red_box", 0.02), ("green_cylinder", 0.10)):
        six.engine.place(thing, (x, 0.0, 0.05), (1, 0, 0, 0))
    six.engine.controller, six.engine.paused = None, True  # keep the obstacles in the air
    qpos = six.engine.data.qpos.copy()
    s = Scene(qpos)
    a = six.planner.reachable(np.array([0.05, -0.12, 0.05]), tool_rotation(0), [six.home], "a", many=True)[0]
    b = six.planner.reachable(np.array([0.05, 0.10, 0.05]), tool_rotation(0), [a], "b")[0]
    assert not six.planner.clear(s, a, b)
    path = six.planner.travel(s, a, b, budget_s=10)
    assert len(path) > 2 and all(six.planner.collision(s, q) is None for q in path)


# --- Interruptions and faults ---

def interrupt(driver, run, when, act):
    def wait():
        while driver.active is None or driver.active.fraction < when:
            pass
        act()
    threading.Thread(target=wait, daemon=True).start()


def test_cancelling_stops_the_arm_and_keeps_hold_of_the_object():
    d = start(ArmDriver(), speed=8)
    try:
        args = {"object_id": "orange_block", "destination": "shelf_2"}
        run = Execution("t", "arm.pick_and_place", args)

        def when_carrying():
            while not (d.holding and d.engine.pose("orange_block")[0][2] > 0.06):
                pass
            run.cancelled.set()
        threading.Thread(target=when_carrying, daemon=True).start()
        with pytest.raises(Cancelled):
            d.execute(run)
        assert d.holding == "orange_block"
        d.engine.sleep(Execution("s", "", {}), 0.5)
        assert np.abs(d.engine.data.qvel[d.planner.vadr]).max() < 0.02 and not d.dropped("orange_block")
        assert refusal(d, "arm.pick_and_place", object_id="red_box", destination="shelf_1") == "GRIPPER_FULL"
        assert do(d, "gripper.open")["gripper"]["value"] > 0.06
    finally:
        d.disconnect()


def test_a_scene_that_changed_after_planning_is_noticed(six):
    args = {"object_id": "orange_block", "destination": "shelf_2"}
    plan = six.validate_command("arm.pick_and_place", args)
    six.engine.place("blue_block", (0.1, 0.05, 0.02))
    with pytest.raises(TaskFailed) as e:
        six.execute(Execution("t", "arm.pick_and_place", args, plan["basis"]))
    assert e.value.code == "STALE_PLAN"


@pytest.mark.parametrize(("fault", "code"), [("slippery", "DROPPED"), ("jam", "BLOCKED"), ("disconnect", "CONNECTION_LOST")])
def test_faults_are_reported_as_what_they_are(six, fault, code):
    do(six, "sim.inject_fault", fault=fault)
    with pytest.raises(Exception) as e:
        six.execute(Execution("t", "arm.pick_and_place", {"object_id": "orange_block", "destination": "shelf_2"}))
    assert e.value.code == code
    if fault != "disconnect":
        do(six, "sim.reset")
        assert six.get_status()["health"] == "ok"
        assert do(six, "arm.pick_and_place", object_id="orange_block", destination="shelf_2")["at"] == "shelf_2"


# --- Reading ---

def test_pictures_can_be_measured(six):
    """An object's known position projects onto pixels of its own colour, at the right depth."""
    from yantra_ai.vision import Frame

    f = Frame.from_json(six.query("camera", {"name": "top", "depth": True}))
    for name, channel in (("orange_block", 2), ("blue_block", 0), ("green_cylinder", 1)):
        p, _ = six.engine.pose(name)
        top = p + [0, 0, six.half_height(name)]
        u, v = f.project(top)
        assert int(np.argmax(f.bgr[round(v), round(u)])) == channel, name
        assert np.allclose(f.point(u, v), top, atol=0.003)


def test_a_recording_can_be_replayed(six):
    do(six, "arm.home")
    do(six, "arm.pick_and_place", object_id="orange_block", destination="shelf_2")
    r = six.query("recording", {"task": "t-arm.pick_and_place"})
    block = r["bodies"].index("orange_block")
    assert len(r["poses"]) == r["frames"] > 100
    assert np.allclose(r["poses"][0][block][:3], [-0.15, -0.14, 0.02], atol=0.002) and np.allclose(r["poses"][-1][block][:3], [-0.02, 0.235, 0.10], atol=0.004)


def test_depth_pictures_are_valid_png(six):
    raw = base64.b64decode(six.query("camera", {"name": "overview", "width": 320, "height": 240})["image"])
    assert raw.startswith(b"\x89PNG") and len(raw) > 2000


# --- Driving ---

def test_the_rover_follows_a_route(rover):
    for station in ("station_a", "station_b", "dock"):
        assert do(rover, "base.navigate_to", destination=station)["error"]["value"] < 0.03
    assert rover.docked()
    x, y, _ = rover.pose()
    assert math.hypot(rover.odometry[0] - x, rover.odometry[1] - y) < 0.5  # wheel odometry drifts, but not wildly


def test_the_rover_is_not_one_of_the_objects(rover):
    loose = rover.e.objects()
    assert "chassis" not in loose and set(rover.read_state(["objects"])["channels"]["objects"]) == set(loose)
    assert rover.pose()[0] == pytest.approx(rover.e.pose("chassis")[0][0])


def test_paths_keep_clear_of_racks(rover):
    for a, b in (((-4.2, -2.6), (-1.5, 0.5)), ((-4.0, 3.0), (4.5, -1.0)), ((3.9, 1.0), (-4.2, -2.6))):
        path = rover.grid.path(a, b)
        for p, q in itertools.pairwise(path):
            for t in np.linspace(0, 1, 100):
                x, y = p + (q - p) * t
                for rx, ry, sx, sy in RACKS.values():
                    assert math.hypot(max(abs(x - rx) - sx, 0), max(abs(y - ry) - sy, 0)) > RoverDriver.radius - 0.08
    assert refusal(rover, "base.navigate_to", position={"value": [-1.5, 1.35], "unit": "m", "frame": "map"}) == "NO_PATH"


def test_the_rover_goes_around_what_is_not_on_its_map(rover):
    path = rover.grid.path((-4.2, -2.6), (-1.5, 0.5))
    half = path[0] + (path[1] - path[0]) * 0.6
    do(rover, "sim.place_object", object_id="box_1", position=world(*half, 0.2))
    result = do(rover, "base.navigate_to", destination="station_a")
    assert result["replans"] >= 1 and result["error"]["value"] < 0.03
    assert np.linalg.norm(rover.engine.pose("box_1")[0][:2] - half) < 0.03  # it was not pushed


def test_the_rover_gives_up_when_the_way_is_closed(rover):
    for i, y in enumerate((0.3, 0.75)):
        rover.engine.place(f"box_{i + 1}", (-3.3, y, 0.2))
    for x in (-3.3, 0.3):  # both ends of the aisle
        rover.grid.fixed[rover.grid.index(x, 0.5)[0]:rover.grid.index(x + 0.1, 0.5)[0] + 1, rover.grid.index(0, -0.1)[1]:rover.grid.index(0, 1.1)[1]] = True
    assert refusal(rover, "base.navigate_to", destination="station_a") == "NO_PATH"


def test_rover_battery_and_sensor_faults(rover):
    do(rover, "sim.set_battery", charge={"value": 5, "unit": "%"})
    assert refusal(rover, "base.navigate_to", destination="station_a") == "LOW_BATTERY"
    assert rover.get_status()["health"] == "warning"
    assert rover.validate_command("base.navigate_to", {"destination": "dock"})["valid"]
    do(rover, "sim.reset")
    for fault, code, args in (("lidar", "SENSOR_FAILURE", ("base.drive", {"distance": {"value": 1, "unit": "m"}})), ("wheel", "WHEEL_FAULT", ("base.turn", {"angle": {"value": 1.5, "unit": "rad"}}))):
        do(rover, "sim.inject_fault", fault=fault)
        with pytest.raises(TaskFailed) as e:
            do(rover, args[0], **args[1])
        assert e.value.code == code
        do(rover, "sim.reset")
    assert do(rover, "base.drive", distance={"value": 0.5, "unit": "m"})["distance"]["value"] == pytest.approx(0.5, abs=0.02)


def test_the_rover_stops_in_front_of_a_wall(rover):
    do(rover, "base.turn", angle={"value": math.pi / 2, "unit": "rad"})  # now facing the west wall
    with pytest.raises(TaskFailed) as e:
        do(rover, "base.drive", distance={"value": 3, "unit": "m"})
    assert e.value.code == "BLOCKED"
    assert rover.pose()[0] > -5 + 0.25
