"""MoveIt 2 plans for the simulated six-axis arm of YantraStack, around the shelves that the device reports."""

import math
import subprocess
import time

import pytest
from conftest import until
from moveit_msgs.msg import PlanningSceneComponents
from moveit_msgs.srv import GetPlanningScene
from yantrastack import YantraError


@pytest.fixture(scope="module")
def arm(world):
    robot = world.device("sim-arm-01", "sim-arm", model="six-axis")
    program = world.launch("yantra_manipulation", "moveit.launch.py", device=robot.id, robot="six_axis")
    until(lambda: "knows the surroundings" in world.log.read_text(), 60, "MoveIt to know the scene")
    until(lambda: "Configured and activated gripper_controller" in world.log.read_text(), 60, "the controllers")
    yield robot
    world.end(program)


def scene(world):
    client = world.node.create_client(GetPlanningScene, "get_planning_scene")
    assert client.wait_for_service(20)
    wanted = PlanningSceneComponents(components=PlanningSceneComponents.WORLD_OBJECT_GEOMETRY | PlanningSceneComponents.ROBOT_STATE_ATTACHED_OBJECTS)
    return world.done(client.call_async(GetPlanningScene.Request(components=wanted))).scene


def test_moveit_sees_the_same_objects_as_the_device(world, arm):
    found = {o.id: o for o in scene(world).world.collision_objects}
    objects = arm.read("objects")["objects"]
    assert set(objects) <= set(found) and len(found["world"].primitives) > 3, "objects, table and shelves"
    for name, o in objects.items():
        p = found[name].pose.position
        assert (p.x, p.y, p.z) == pytest.approx(tuple(o["position"]["value"]), abs=0.002)


def test_the_arm_belongs_to_ros_while_its_controllers_are_active(world, arm):
    """Nobody else can move it, or the things around it, behind the back of MoveIt."""
    with pytest.raises(YantraError) as refused:
        arm.tasks.create("arm.home", on_busy="reject").run()
    assert refused.value.code == "RESOURCE_BUSY"


def test_pick_and_place_with_moveit(world, arm):
    out = subprocess.run(["ros2", "run", "yantra_manipulation", "pick_and_place", "--device", arm.id, "--object", "orange_block", "--place", "0.20", "0.04"], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr
    time.sleep(0.5)
    at = arm.read("objects")["objects"]["orange_block"]["position"]["value"]
    assert at == pytest.approx([0.20, 0.04, 0.02], abs=0.008), out.stdout

    def seen():
        now = scene(world)
        p = {o.id: o for o in now.world.collision_objects}["orange_block"].pose.position
        return not now.robot_state.attached_collision_objects and math.dist((p.x, p.y, p.z), at) < 0.003
    until(seen, 5, "MoveIt to know the new place of the block")


def test_what_cannot_be_done_is_said(world, arm):
    for arguments, code in ((["--object", "unicorn"], "UNKNOWN_OBJECT"), (["--object", "red_box", "--place", "1.5", "0"], "")):
        out = subprocess.run(["ros2", "run", "yantra_manipulation", "pick_and_place", "--device", arm.id, *arguments], capture_output=True, text=True, timeout=120)
        assert out.returncode == 1 and code in out.stderr and "Traceback" not in out.stderr, out.stderr
