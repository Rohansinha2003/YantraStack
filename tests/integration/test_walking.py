"""The robots on legs: kinematics against MuJoCo, walking, keeping the balance, and falling over."""

import itertools
import math

import mujoco
import numpy as np
import pytest
from yantra_sim import humanoid, quadruped
from yantra_sim.engine import Engine
from yantra_sim.humanoid import HumanoidDriver
from yantra_sim.quadruped import QuadrupedDriver
from yantrastack.driver import ControlLost, Execution, TaskFailed

ROBOTS = {"quadruped": QuadrupedDriver, "humanoid": HumanoidDriver}


def start(cls, **config):
    d = cls()
    d.initialize("test", {"speed": 0, **config})
    d.connect()
    return d


@pytest.fixture(params=ROBOTS)
def walker(request):
    d = start(ROBOTS[request.param])
    yield d
    d.disconnect()


@pytest.fixture(params=ROBOTS)
def by_hand(request, monkeypatch):
    """A robot whose physics only runs when the test says so, which makes every step repeatable."""
    monkeypatch.setattr(Engine, "start", lambda self: None)
    d = start(ROBOTS[request.param])
    yield d
    d.disconnect()


def run(d, seconds, command=None):
    dt = d.e.model.opt.timestep
    if command:
        d.command[:] = command
    for _ in range(round(seconds / dt)):
        d.control(dt)
        mujoco.mj_step(d.e.model, d.e.data)


def do(driver, capability, /, **args):
    plan = driver.validate_command(capability, args)
    assert plan["valid"], plan["issues"]
    return driver.execute(Execution(f"t-{capability}", capability, args, plan["basis"]))


def q(value, unit):
    return {"value": value, "unit": unit}


def shove(d, impulse, direction):
    x, y = impulse / 0.1 * math.cos(direction), impulse / 0.1 * math.sin(direction)
    d.shove = (x, y, d.e.data.time + 0.1)


# --- Kinematics ---

def test_the_angles_of_a_quadruped_leg_put_the_foot_where_it_should_be():
    m = mujoco.MjModel.from_xml_string(quadruped.quadruped())
    d, random = mujoco.MjData(m), np.random.default_rng(1)
    d.joint("robot").qpos[:] = (0, 0, 1, 1, 0, 0, 0)
    for name, (sx, sy) in quadruped.LEGS.items():
        for _ in range(50):
            wanted = np.array([random.uniform(-0.12, 0.12), sy * quadruped.OUT + random.uniform(-0.08, 0.08), -random.uniform(0.14, 0.36)])
            for joint, angle in zip(quadruped.MOTORS, quadruped.leg_angles(*wanted, sy), strict=True):
                d.joint(f"{name}_{joint}").qpos[0] = angle
            mujoco.mj_kinematics(m, d)
            found = d.body(f"{name}_foot").xpos - (0, 0, 1) - (sx * quadruped.HIP_X, sy * quadruped.HIP_Y, 0)
            assert found == pytest.approx(wanted, abs=1e-6)


def test_the_angles_of_a_humanoid_leg_put_the_foot_where_and_how_it_should_be():
    m = mujoco.MjModel.from_xml_string(humanoid.humanoid())
    d, random = mujoco.MjData(m), np.random.default_rng(1)
    d.joint("robot").qpos[:] = (0, 0, 1, 1, 0, 0, 0)
    for side, s in humanoid.SIDES.items():
        hip = np.array([0, s * humanoid.HIP, 1.0])
        for _ in range(50):
            foot = hip + (random.uniform(-0.15, 0.15), random.uniform(-0.05, 0.10) * s, -random.uniform(0.42, 0.57))
            turn = humanoid.rotation("z", random.uniform(-0.4, 0.4)) @ humanoid.rotation("y", random.uniform(-0.2, 0.2))
            for joint, angle in zip(humanoid.LEG, humanoid.leg_angles(hip, np.eye(3), foot, turn), strict=True):
                d.joint(f"{side}_{joint}").qpos[0] = angle
            mujoco.mj_kinematics(m, d)
            assert d.body(f"{side}_foot").xpos == pytest.approx(foot, abs=1e-6)
            assert d.body(f"{side}_foot").xmat.reshape(3, 3) == pytest.approx(turn, abs=1e-6)


# --- Walking ---

def test_it_walks_a_route_as_long_as_planned_and_ends_where_it_should(walker):
    for station in ("station_a", "dock"):
        plan = walker.validate_command("base.navigate_to", {"destination": station})
        began = walker.e.data.time
        done = do(walker, "base.navigate_to", destination=station)
        assert done["error"]["value"] < 0.10 and done["distance"]["value"] == pytest.approx(plan["distance"]["value"], rel=0.12)
        assert walker.e.data.time - began == pytest.approx(plan["duration_s"], rel=0.25)
    assert walker.docked() and not walker.down
    x, y, _ = walker.pose()
    assert math.hypot(walker.odometry[0] - x, walker.odometry[1] - y) < 0.3  # it counts its own steps


def test_turning_walking_backwards_and_bending_the_knees(walker):
    assert do(walker, "base.turn", angle=q(-1.2, "rad"))["angle"]["value"] == pytest.approx(-1.2, abs=0.08)
    assert do(walker, "base.drive", distance=q(0.8, "m"))["distance"]["value"] == pytest.approx(0.8, abs=0.06)
    assert do(walker, "base.drive", distance=q(-0.4, "m"))["distance"]["value"] == pytest.approx(-0.4, abs=0.06)
    deep = round((walker.gait.low + walker.gait.tall) / 2, 2)
    hips = walker.e.pose("trunk")[0][2]
    assert do(walker, "body.crouch", height=q(deep, "m"))["height"]["value"] == deep
    assert walker.posture() == "crouching" and hips - walker.e.pose("trunk")[0][2] == pytest.approx(walker.gait.tall - deep, abs=0.02)
    do(walker, "base.drive", distance=q(0.2, "m"))  # it stands up before it walks
    assert walker.posture() == "standing" and walker.e.pose("trunk")[0][2] == pytest.approx(hips, abs=0.02)


@pytest.mark.parametrize("command", [(0, 0.35), (0, -0.35), (0.3, 0), (-0.2, 0), (0.2, -0.3)])
def test_it_can_start_to_walk_at_any_moment_after_it_was_set_up(command):
    m = mujoco.MjModel.from_xml_string(humanoid.humanoid())
    stance = HumanoidDriver().stance()
    for wait in (0.0, 0.02, 0.04, 0.08, 0.16, 0.5):
        d = mujoco.MjData(m)
        d.joint("robot").qpos[:] = (-2.5, -2.0, stance["height"], 1, 0, 0, 0)
        for name, angle in stance.items():
            if name != "height":
                d.joint(name).qpos[0] = angle
        mujoco.mj_forward(m, d)
        gait = humanoid.Walk(m, d, m.body("trunk").id)
        gait.begin()
        for i in range(1250):
            gait.command[:] = command if d.time >= wait else (0.0, 0.0)
            if i % 2 == 0:
                gait.control(2 * m.opt.timestep)
            mujoco.mj_step(m, d)
            assert d.body("trunk").xmat[8] > math.cos(math.radians(6)), f"it tilts {d.time - wait:.2f} s after a start at {wait} s"


def test_it_goes_around_what_is_not_on_its_map(walker):
    path = walker.grid.path((-4.2, -2.6), (-1.5, 0.5))
    half = path[0] + (path[1] - path[0]) * 0.6
    do(walker, "sim.place_object", object_id="box_1", position={**q([*half, 0.2], "m"), "frame": "world"})
    done = do(walker, "base.navigate_to", destination="station_a")
    assert done["replans"] >= 1 and done["error"]["value"] < 0.10
    assert np.linalg.norm(walker.e.pose("box_1")[0][:2] - half) < 0.03  # it was not kicked


def test_a_humanoid_waves_and_looks_around():
    d = start(HumanoidDriver)
    try:
        before = d.e.pose("right_hand")[0][2]
        high = []
        d.engine.controller, control = lambda dt: (control(dt), high.append(float(d.engine.data.body("right_hand").xpos[2]))), d.engine.controller
        assert do(d, "body.wave", times=2) == {"hand": "right", "times": 2}
        assert max(high) > before + 0.5 and high[-1] == pytest.approx(before, abs=0.05)
        seen = do(d, "body.look", yaw=q(0.8, "rad"), pitch=q(0.3, "rad"))
        assert (seen["yaw"]["value"], seen["pitch"]["value"]) == (pytest.approx(0.8, abs=0.03), pytest.approx(0.3, abs=0.03))
        frames = d.query("frames", {})
        assert frames["head"]["body"] == "head" and frames["base"]["position"]["value"][2] == 0 and frames["lidar"]["position"]["frame"] == "base"
        assert not d.down
    finally:
        d.disconnect()


# --- Balance ---

def test_a_firm_shove_from_any_side_does_not_knock_it_over(by_hand):
    d = by_hand
    for direction in np.arange(8) * math.pi / 4:
        shove(d, 10, direction)
        run(d, 3)
        assert not d.down, f"fell when shoved towards {math.degrees(direction):.0f} degrees"
    assert d.posture() == "standing"


def test_a_copy_goes_on_exactly_like_the_original(by_hand):
    """This is what makes the rehearsal of a task worth something."""
    run(by_hand, 1.374, [0.2, 0.2])  # in the middle of a step
    copy = start(type(by_hand), snapshot=by_hand.snapshot())
    for d in (by_hand, copy):
        run(d, 1.5)
        run(d, 2.0, [0.0, 0.0])
    assert np.array_equal(copy.e.data.qpos, by_hand.e.data.qpos) and copy.pose() == by_hand.pose()
    assert copy.odometry == pytest.approx(by_hand.odometry, abs=1e-12) and copy.charge == by_hand.charge


def test_falling_over_ends_the_task_as_a_fault_and_nothing_moves_until_it_is_set_up_again(walker):
    events = []
    walker._notify = lambda method, params: events.append((method, params))
    began = walker.e.data.time
    walker.engine.controller, control = (lambda dt: (shove(walker, 70, 1.57) if 2.0 < walker.engine.data.time - began < 2.01 else None, control(dt))), walker.engine.controller
    with pytest.raises(ControlLost) as e:
        do(walker, "base.navigate_to", destination="station_a")
    assert e.value.code == "FELL_OVER"
    walker.engine.controller = control
    status = walker.get_status()
    assert status["health"] == "fault" and status["connection"] == "ok" and "floor" in status["message"]
    assert any("fell" in str(event) for event in events)
    for capability, args in (("base.drive", {"distance": q(0.2, "m")}), ("body.stand", {}), ("base.navigate_to", {"destination": "dock"})):
        assert walker.validate_command(capability, args)["issues"][0]["code"] == "FELL_OVER"
    walker.e.sleep(Execution("wait", "sim.reset", {}, ""), 3.0)
    lying = walker.e.pose("trunk")[0]
    walker.e.sleep(Execution("wait", "sim.reset", {}, ""), 1.0)
    assert walker.command == [0.0, 0.0] and np.linalg.norm(walker.e.pose("trunk")[0] - lying) < 0.02  # it lies there
    do(walker, "sim.reset")
    assert walker.get_status()["health"] == "ok" and do(walker, "base.drive", distance=q(0.3, "m"))["distance"]["value"] == pytest.approx(0.3, abs=0.05)


def test_broken_parts_are_noticed(walker):
    do(walker, "sim.inject_fault", fault="lidar")
    with pytest.raises(TaskFailed) as e:
        do(walker, "base.drive", distance=q(1, "m"))
    assert e.value.code == "SENSOR_FAILURE" and not walker.down  # it stops, and stays on its feet
    do(walker, "sim.reset")
    do(walker, "sim.inject_fault", fault="motor")  # one knee without strength
    with pytest.raises(ControlLost):
        do(walker, "base.drive", distance=q(1, "m"))
    do(walker, "sim.reset")
    assert do(walker, "base.drive", distance=q(0.3, "m"))["distance"]["value"] == pytest.approx(0.3, abs=0.05)


def test_the_motors_are_told_apart(by_hand):
    """Every motor moves the joint it is listed with; limp motors hold the angles that the joints have."""
    m = by_hand.e.model
    names = [name for name, _, _ in by_hand.joints]
    assert names == [m.joint(int(j)).name for j in m.actuator_trnid[:, 0]] and len(set(names)) == m.nu
    by_hand.down = True
    run(by_hand, 0.002)
    held = dict(zip(names, by_hand.e.data.ctrl, strict=True))
    for name, (low, high) in by_hand.ranges.items():
        assert low < high and held[name] == pytest.approx(float(by_hand.e.data.joint(name).qpos[0]), abs=0.05)


def test_what_a_scan_sees_does_not_depend_on_the_legs():
    """All three robots stand at the dock and see the same walls."""
    from yantra_sim.mobile import RoverDriver
    seen = {}
    for cls in (RoverDriver, QuadrupedDriver, HumanoidDriver):
        d = start(cls)
        try:
            points = d.ahead(1.0)[1]
            seen[cls] = min(float(np.hypot(*(p - (-5.0, -2.6)))) for p in points)
        finally:
            d.disconnect()
    assert all(s < 0.12 for s in seen.values()), seen
    assert all(abs(a - b) < 0.1 for a, b in itertools.combinations(seen.values(), 2))
