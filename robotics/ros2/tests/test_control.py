"""ros2_control drives the simulated arms of YantraStack with ordinary trajectories."""

import json
import math
import time

import pytest
from action_msgs.msg import GoalStatus
from builtin_interfaces.msg import Duration
from conftest import until
from control_msgs.action import FollowJointTrajectory, ParallelGripperCommand
from controller_manager_msgs.srv import ListControllers, ListHardwareComponents, SwitchController
from sensor_msgs.msg import JointState
from trajectory_msgs.msg import JointTrajectoryPoint

ARMS = {"six_axis": ("six-axis", {"j1": 0.7, "j2": -0.2, "j3": 0.6, "j4": 0.3, "j5": 0.9, "j6": -0.5}), "scara": ("scara", {"shoulder": 0.5, "elbow": -0.6, "lift": 0.05, "wrist": 0.4}), "gantry": ("gantry", None)}


@pytest.fixture(scope="module", params=list(ARMS))
def arm(request, world):
    robot = world.device(f"arm-{request.param.replace('_', '-')}", "sim-arm", model=ARMS[request.param][0])
    program = world.launch("yantra_manipulation", "control.launch.py", device=robot.id, robot=request.param)
    listing = world.node.create_client(ListControllers, "controller_manager/list_controllers")

    def ready():
        if not listing.wait_for_service(0.2):
            return False
        try:  # for a moment ROS still lists the controller manager of the arm before, which does not answer any more
            found = world.done(listing.call_async(ListControllers.Request()), 2)
        except AssertionError:
            return False
        return sum(c.state == "active" for c in found.controller) == 3
    until(ready, 40, "three active controllers")
    yield robot, ARMS[request.param][1] or {j: (q["value"] + sum(q["limits"]) / 2) / 2 for j, q in robot.read("joints")["joints"].items()}
    world.end(program)


def trajectory(goal, seconds):
    out = FollowJointTrajectory.Goal()
    out.trajectory.joint_names = list(goal)
    out.trajectory.points = [JointTrajectoryPoint(positions=[float(v) for v in goal.values()], time_from_start=Duration(sec=int(seconds), nanosec=int(seconds % 1 * 1e9)))]
    return out


def joints(robot):
    return {j: q["value"] for j, q in robot.read("joints")["joints"].items()}


def test_a_trajectory_is_followed(world, arm):
    robot, goal = arm
    done = world.do(world.action(FollowJointTrajectory, "arm_controller/follow_joint_trajectory"), trajectory(goal, 2.0))
    assert done.status == GoalStatus.STATUS_SUCCEEDED, done.result.error_string
    time.sleep(0.3)
    there = joints(robot)
    assert all(abs(there[j] - q) < 0.005 for j, q in goal.items()), (there, goal)
    reported = {}
    until(lambda: reported.update(zip((m := world.heard(JointState, "joint_states")).name, m.position, strict=True)) or set(goal) <= set(reported))
    assert all(abs(reported[j] - there[j]) < 0.003 for j in goal), "joint_states come from the device, through joint_state_broadcaster"
    running = [t for t in world.runtime.call("tasks.list", device=robot.id, limit=3) if t["state"] == "running"]
    assert [t["capability"] for t in running] == ["arm.follow_joints"], "the arm belongs to ros2_control while a controller is active"


def test_the_gripper_opens_and_closes(world, arm):
    robot, _ = arm
    client = world.action(ParallelGripperCommand, "gripper_controller/gripper_cmd")
    for finger, opening in ((0.02, 0.032), (0.0, 0.072)):
        done = world.do(client, ParallelGripperCommand.Goal(command=JointState(name=["finger_left"], position=[finger])))
        assert done.result.reached_goal, done
        assert robot.read("tool")["tool"]["gripper"]["value"] == pytest.approx(opening, abs=0.004)


def test_other_programs_get_the_arm_when_no_controller_holds_it(world, arm):
    robot, _ = arm
    switch = world.node.create_client(SwitchController, "controller_manager/switch_controller")
    both = ["arm_controller", "gripper_controller"]
    busy = robot.tasks.create("arm.home", on_busy="reject")
    with pytest.raises(Exception, match=r"(?i)in use|busy|another task") as refused:
        busy.run()
    assert refused.value.code == "RESOURCE_BUSY"
    assert world.done(switch.call_async(SwitchController.Request(deactivate_controllers=both, strictness=SwitchController.Request.STRICT))).ok
    until(lambda: not [t for t in world.runtime.call("tasks.list", device=robot.id, limit=3) if t["state"] == "running"], 5, "the arm to be free")
    robot.tasks.create("arm.home").run().raise_for_state()
    home = joints(robot)
    assert world.done(switch.call_async(SwitchController.Request(activate_controllers=both, strictness=SwitchController.Request.STRICT))).ok
    time.sleep(1.0)
    assert all(abs(q - home[j]) < 0.004 for j, q in joints(robot).items()), "the controllers begin where the arm is, and do not jump back"


def test_a_collision_stops_the_arm_and_the_controllers(world, arm):
    """The device refuses set-points that would hit something, whatever a controller asks for."""
    robot, _ = arm
    if robot.config["model"] != "six-axis":
        pytest.skip("one arm is enough")
    down = joints(robot) | {"j2": 1.6, "j3": 0.6, "j5": 0.6}  # into the table
    assert not robot.tasks.move_joints(**{j: {"value": q, "unit": "rad"} for j, q in down.items()}).plan().valid
    done = world.do(world.action(FollowJointTrajectory, "arm_controller/follow_joint_trajectory"), trajectory(down, 3.0))
    assert done.status != GoalStatus.STATUS_SUCCEEDED
    last = next(t for t in world.runtime.call("tasks.list", device=robot.id, limit=5) if t["capability"] == "arm.follow_joints")
    assert last["state"] == "failed" and last["error"]["code"] == "COLLISION", last
    assert robot.read("tool")["tool"]["position"]["value"][2] > 0.01 and not math.isnan(json.loads(json.dumps(last))["progress"])
    hardware = world.node.create_client(ListHardwareComponents, "controller_manager/list_hardware_components")
    assert hardware.wait_for_service(10)
    state = world.done(hardware.call_async(ListHardwareComponents.Request())).component[0].state.label
    assert state in ("unconfigured", "finalized"), f"the hardware does not claim to be working: {state}"
