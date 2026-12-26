"""Visit places one after the other with Nav2, and compare with where the device says it is.

ros2 run yantra_navigation tour --device sim-rover-01 station_a station_b dock
"""

from __future__ import annotations

import argparse
import math
import sys

import rclpy
from geometry_msgs.msg import PoseStamped
from nav2_simple_commander.robot_navigator import BasicNavigator, TaskResult
from yantrastack import Robot


def main() -> None:
    parser = argparse.ArgumentParser(description="Visit places one after the other with Nav2.")
    parser.add_argument("--device", default="sim-rover-01")
    parser.add_argument("places", nargs="*", default=["station_a", "station_b", "dock"])
    asked = parser.parse_args(rclpy.utilities.remove_ros_args(sys.argv)[1:])
    robot = Robot.connect(asked.device)
    known = robot.query("locations")
    if unknown := [p for p in asked.places if p not in known]:
        sys.exit(f"There is no place called {unknown[0]}. There are: {', '.join(known)}.")
    rclpy.init()
    navigator = BasicNavigator()
    navigator._waitForNodeToActivate("bt_navigator")
    for name in asked.places:
        (x, y, _), heading = known[name]["position"]["value"], known[name]["heading"]["value"]
        goal = PoseStamped()
        goal.header.frame_id, goal.header.stamp = "map", navigator.get_clock().now().to_msg()
        goal.pose.position.x, goal.pose.position.y = float(x), float(y)
        goal.pose.orientation.z, goal.pose.orientation.w = math.sin(heading / 2), math.cos(heading / 2)
        navigator.goToPose(goal)
        while not navigator.isTaskComplete():
            pass
        if navigator.getResult() != TaskResult.SUCCEEDED:
            sys.exit(f"{known[name]['label']} was not reached.")
        base = robot.read("base")["base"]
        away = math.dist(base["position"]["value"], (x, y))
        turned = abs(math.remainder(base["heading"]["value"] - heading, 2 * math.pi))
        print(f"{known[name]['label']}: {away * 100:.1f} cm and {math.degrees(turned):.1f} degrees off", flush=True)
    rclpy.shutdown()
