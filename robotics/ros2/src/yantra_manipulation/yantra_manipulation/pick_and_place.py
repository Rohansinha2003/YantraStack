"""Pick and place planned by MoveIt 2 and carried out by YantraStack.

ros2 run yantra_manipulation pick_and_place --device sim-arm-01 --object orange_block --place 0.20 0.04
"""

from __future__ import annotations

import argparse
import math
import sys
from typing import Any

import rclpy
from control_msgs.action import ParallelGripperCommand
from moveit_msgs.action import ExecuteTrajectory, MoveGroup
from moveit_msgs.msg import (
    BoundingVolume,
    Constraints,
    MotionPlanRequest,
    MoveItErrorCodes,
    OrientationConstraint,
    PlanningOptions,
    PositionConstraint,
)
from moveit_msgs.srv import GetCartesianPath
from rclpy.action import ActionClient
from sensor_msgs.msg import JointState
from shape_msgs.msg import SolidPrimitive
from yantrastack import YantraError

from .scene import HAND, Scene, pose

DOWN = (0.0, 1.0, 0.0, 0.0)  # w x y z: the hand points at the table
ABOVE = 0.10  # metres over the object, before and after gripping it


class Picker(Scene):
    def __init__(self, device: str) -> None:
        super().__init__("pick_and_place", device)
        self.move_group = ActionClient(self, MoveGroup, "move_action")
        self.execute = ActionClient(self, ExecuteTrajectory, "execute_trajectory")
        self.gripper = ActionClient(self, ParallelGripperCommand, "gripper_controller/gripper_cmd")
        self.cartesian = self.create_client(GetCartesianPath, "compute_cartesian_path")

    def do(self, client: Any, goal: Any, what: str) -> Any:
        if not client.wait_for_server(30):
            raise YantraError("MOVEIT_UNREACHABLE", f"Nobody offers {what}. Start it with: ros2 launch yantra_manipulation moveit.launch.py")
        sent = client.send_goal_async(goal)
        rclpy.spin_until_future_complete(self, sent)
        if not sent.result().accepted:
            raise YantraError("GOAL_REJECTED", f"{what} did not accept the goal.")
        done = sent.result().get_result_async()
        rclpy.spin_until_future_complete(self, done)
        return done.result().result

    @staticmethod
    def check(code: Any, what: str) -> None:
        if code.val != MoveItErrorCodes.SUCCESS:
            name = next((n for n in dir(MoveItErrorCodes) if n.isupper() and getattr(MoveItErrorCodes, n) == code.val), str(code.val))
            raise YantraError(name, f"MoveIt could not {what}. {getattr(code, 'message', '')}".strip())

    def go(self, position: Any) -> None:
        """Move the tool to a point, pointing down, around everything in the scene."""
        ball = BoundingVolume(primitives=[SolidPrimitive(type=SolidPrimitive.SPHERE, dimensions=[0.001])], primitive_poses=[pose(position)])
        at = PositionConstraint(link_name="tool", constraint_region=ball, weight=1.0)
        turned = OrientationConstraint(link_name="tool", orientation=pose(position, DOWN).orientation, absolute_x_axis_tolerance=0.01, absolute_y_axis_tolerance=0.01, absolute_z_axis_tolerance=0.01, weight=1.0)
        at.header.frame_id = turned.header.frame_id = "world"
        request = MotionPlanRequest(group_name="arm", num_planning_attempts=4, allowed_planning_time=5.0, max_velocity_scaling_factor=0.8, max_acceleration_scaling_factor=0.8,
                                    goal_constraints=[Constraints(position_constraints=[at], orientation_constraints=[turned])])
        request.start_state.is_diff = True
        self.check(self.do(self.move_group, MoveGroup.Goal(request=request, planning_options=PlanningOptions(replan=True, replan_attempts=2)), "MoveIt").error_code, f"find a way to {[round(v, 3) for v in position]}")

    def straight(self, position: Any) -> None:
        """Move the tool along a straight line."""
        request = GetCartesianPath.Request(group_name="arm", link_name="tool", waypoints=[pose(position, DOWN)], max_step=0.005, avoid_collisions=True, max_velocity_scaling_factor=0.3, max_acceleration_scaling_factor=0.3)
        request.header.frame_id, request.start_state.is_diff = "world", True
        path = self.ask(self.cartesian, request)
        if path.fraction < 0.99:
            raise YantraError("BLOCKED", f"A straight move to {[round(v, 3) for v in position]} is only possible for {path.fraction:.0%} of the way.")
        self.check(self.do(self.execute, ExecuteTrajectory.Goal(trajectory=path.solution), "MoveIt").error_code, "carry out a straight move")

    def grip(self, opening: float) -> bool:
        """Set the distance between the fingers. True if they stopped earlier, at an object."""
        goal = ParallelGripperCommand.Goal(command=JointState(name=["finger_left"], position=[0.036 - opening / 2]))
        return bool(self.do(self.gripper, goal, "the gripper").stalled)

    def run(self, name: str, place: tuple[float, float], log: Any = print) -> float:
        """Returns how far from the target the object ended up, in metres."""
        self.build()
        if name not in self.objects:
            raise YantraError("UNKNOWN_OBJECT", f"There is no object called {name}. There are: {', '.join(self.objects)}.")
        x, y, z = self.objects[name]["position"]["value"]
        target = (*place, z)
        log(f"Opening the gripper and moving over {name}")
        self.grip(0.07)
        self.go((x, y, z + ABOVE))
        self.allow(name, HAND)
        log("Gripping it")
        self.straight((x, y, z))
        if not self.grip(0.0):
            raise YantraError("GRASP_FAILED", f"The fingers closed without touching {name}.")
        self.wait_until(lambda held: held == name)
        # It never sits exactly in the middle of the hand. The tool goes where the object then ends up at the target
        now = self.robot.read("objects", "tool")
        u, v, w = (t - (o - h) for t, o, h in zip(target, now["objects"][name]["position"]["value"], now["tool"]["position"]["value"], strict=True))
        log("Carrying it")
        self.straight((x, y, z + ABOVE))
        self.go((u, v, w + ABOVE))
        self.straight((u, v, w + 0.001))
        log("Putting it down")
        self.grip(0.07)
        self.wait_until(lambda held: held is None)
        self.straight((u, v, w + ABOVE))
        self.allow(name, HAND, False)
        self.robot.read()
        return math.dist(self.robot.read("objects")["objects"][name]["position"]["value"], target)

    def wait_until(self, right: Any) -> None:
        """Until the device reports what it holds, and MoveIt knows it too."""
        for _ in range(40):
            self.refresh()
            if right(self.held):
                return
            rclpy.spin_once(self, timeout_sec=0.05)
        raise YantraError("GRASP_FAILED", f"The device reports that it holds {self.held or 'nothing'}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Pick and place planned by MoveIt 2 and carried out by YantraStack.")
    parser.add_argument("--device", default="sim-arm-01")
    parser.add_argument("--object", default="orange_block")
    parser.add_argument("--place", nargs=2, type=float, default=(0.20, 0.04), metavar=("X", "Y"), help="on the table, in metres in the frame world")
    asked = parser.parse_args(rclpy.utilities.remove_ros_args(sys.argv)[1:])
    rclpy.init()
    try:
        error = Picker(asked.device).run(asked.object, tuple(asked.place))
        print(f"{asked.object} lies {error * 1000:.1f} mm from the target.")
    except YantraError as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
    finally:
        rclpy.try_shutdown()
