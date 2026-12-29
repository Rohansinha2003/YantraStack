"""Nav2 drives the simulated rover of YantraStack. Map, scan, speed limits and size come from the device."""

import contextlib
import math
import re
import subprocess
import time

import pytest
from action_msgs.msg import GoalStatus
from conftest import until
from nav2_msgs.action import NavigateToPose

DONE, ABORTED, CANCELED = GoalStatus.STATUS_SUCCEEDED, GoalStatus.STATUS_ABORTED, GoalStatus.STATUS_CANCELED


@contextlib.contextmanager
def navigation(world, name, **arguments):
    robot = world.device(name, "sim-mobile", model="rover")
    began = len(world.log.read_text()) if world.log.exists() else 0
    program = world.launch("yantra_navigation", "navigation.launch.py", device=name, **arguments)
    until(lambda: "Managed nodes are active" in world.log.read_text()[began:], 90, "Nav2")
    try:
        yield robot
    finally:
        world.end(program)


@pytest.fixture(scope="module")
def rover(world, request):
    """A rover that knows where it is. With the parameter amcl it does not, and it starts a little off the place it is told."""
    if getattr(request, "param", "") == "amcl":
        started = navigation(world, "sim-rover-02", localization="amcl", initial_pose="-4.08 -2.5 1.45")
    else:
        started = navigation(world, "sim-rover-01")
    with started as robot:
        yield robot


def goal(x, y, heading=0.0):
    out = NavigateToPose.Goal()
    out.pose.header.frame_id = "map"
    out.pose.pose.position.x, out.pose.pose.position.y = float(x), float(y)
    out.pose.pose.orientation.z, out.pose.pose.orientation.w = math.sin(heading / 2), math.cos(heading / 2)
    return out


def where(robot):
    base = robot.read("base")["base"]
    return (*base["position"]["value"][:2], base["heading"]["value"])


def off(robot, x, y, heading):
    """How far the robot really is from a goal: metres and radians."""
    here = where(robot)
    return math.dist(here[:2], (x, y)), abs(math.remainder(here[2] - heading, 2 * math.pi))


def tour(robot, *places):
    out = subprocess.run(["ros2", "run", "yantra_navigation", "tour", "--device", robot.id, *places], capture_output=True, text=True, timeout=240)
    assert out.returncode == 0, out.stdout + out.stderr
    found = [(float(a), float(b)) for a, b in re.findall(r": ([\d.]+) cm and ([\d.]+) degrees off", out.stdout)]
    assert len(found) == len(places), out.stdout
    return found


def test_a_tour_of_three_places(world, rover):
    for away, turned in tour(rover, "station_a", "station_b", "dock"):
        assert away < 12 and turned < 7


def test_it_goes_around_a_box_that_is_not_on_the_map(world, rover):
    """The box lies on the straight way. Only the laser scanner knows about it."""
    navigate = world.action(NavigateToPose, "navigate_to_pose")
    assert world.do(navigate, goal(-3.0, -2.6)).status == DONE
    box = (-0.6, -2.6, 0.15)
    rover.tasks.create("sim.place_object", object_id="box_1", position={"value": box, "unit": "m", "frame": "world"}).run().raise_for_state()
    before, nearest = rover.read("objects")["objects"]["box_1"]["position"]["value"], []
    handle = world.send(navigate, goal(1.8, -2.75))
    result = handle.get_result_async()
    while not result.done():
        nearest.append(math.dist(where(rover)[:2], box[:2]))
        time.sleep(0.05)
    assert result.result().status == DONE
    assert off(rover, 1.8, -2.75, 0.0)[0] < 0.12
    assert 0.33 < min(nearest) < 1.2, "it passed the box without touching it"
    assert rover.read("objects")["objects"]["box_1"]["position"]["value"] == pytest.approx(before, abs=0.003)


def test_a_cancelled_goal_stops_the_robot(world, rover):
    navigate = world.action(NavigateToPose, "navigate_to_pose")
    handle = world.send(navigate, goal(3.4, -1.0))
    until(lambda: rover.read("base")["base"]["speed"]["value"] > 0.25, 20, "the robot to drive")
    world.done(handle.cancel_goal_async())
    assert world.done(handle.get_result_async()).status == CANCELED
    until(lambda: abs(rover.read("base")["base"]["speed"]["value"]) < 0.01, 3, "the robot to stop")
    here = where(rover)
    time.sleep(1.0)
    assert math.dist(where(rover)[:2], here[:2]) < 0.01


def test_a_goal_inside_a_rack_is_refused_with_a_reason(world, rover):
    here = where(rover)
    done = world.do(world.action(NavigateToPose, "navigate_to_pose"), goal(2.6, 0.9))
    assert done.status == ABORTED and done.result.error_code, done.result
    assert math.dist(where(rover)[:2], here[:2]) < 1.0, "it did not drive into the rack"


@pytest.mark.parametrize("rover", ["amcl"], indirect=True)
def test_nav2_finds_the_position_itself(world, rover):
    """The robot only gives wheel odometry and a scan. Its true position is used to check, not to navigate.

    The limits follow from nav2.yaml. Nav2 is content within 8 cm and 0.08 rad (4.6 degrees) of a goal, and
    amcl corrects its belief only after the robot has moved 10 cm or turned 0.15 rad (8.6 degrees).
    """
    for away, turned in tour(rover, "station_a", "station_c", "dock"):
        assert away < 20 and turned < 13.5
    believed = world.place("map", "base_footprint").translation
    assert math.dist((believed.x, believed.y), where(rover)[:2]) < 0.12
