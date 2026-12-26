"""Nav2 for a YantraStack robot that drives or walks.

ros2 launch yantra_navigation navigation.launch.py device:=sim-rover-01 robot:=rover
ros2 run yantra_navigation tour --device sim-rover-01 station_a station_b dock
"""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, LogInfo, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from yantrastack import Robot


def nodes(context):
    device, robot, hardware, localization, start = (LaunchConfiguration(n).perform(context) for n in ("device", "robot", "hardware", "localization", "initial_pose"))
    settings = str(Path(get_package_share_directory("yantra_navigation")) / "config/nav2.yaml")
    bridge = str(Path(get_package_share_directory("yantra_bridge")) / "launch/robot.launch.py")
    there = Robot.connect(device)
    steering = there.describe("base.follow_velocity")["steering"]["params"]
    radius, speed, turn = float(there.info["limits"]["radius"]["value"]), float(steering["speed"]["max"]) * 0.75, float(steering["turn_rate"]["max"]) * 0.75
    there.runtime.close()
    size = {"robot_radius": radius}
    limits = {"FollowPath.desired_linear_vel": speed, "FollowPath.rotate_to_heading_angular_vel": turn}
    turning = {"max_rotational_vel": turn, "min_rotational_vel": turn / 4, "rotational_acc_lim": 2.0}
    managed = ["controller_server", "planner_server", "behavior_server", "bt_navigator"]
    out = [
        LogInfo(msg=f"{device}: radius {radius} m, up to {speed:.2f} m/s and {turn:.2f} rad/s"),
        IncludeLaunchDescription(bridge, launch_arguments={"device": device, "robot": robot, "hardware": hardware, "navigate": "false", "localization": "none" if localization == "amcl" else "device"}.items()),
        Node(package="nav2_controller", executable="controller_server", parameters=[settings, size, limits], output="screen"),
        Node(package="nav2_planner", executable="planner_server", parameters=[settings, size], output="screen"),
        Node(package="nav2_behaviors", executable="behavior_server", parameters=[settings, turning], output="screen"),
        Node(package="nav2_bt_navigator", executable="bt_navigator", parameters=[settings], output="screen"),
    ]
    if localization == "amcl":
        x, y, heading = map(float, start.split())
        out.append(Node(package="nav2_amcl", executable="amcl", parameters=[settings, {"initial_pose.x": x, "initial_pose.y": y, "initial_pose.yaw": heading}], output="screen"))
        managed.insert(0, "amcl")
    out.append(Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_navigation", parameters=[{"autostart": True, "node_names": managed, "bond_timeout": 10.0}], output="screen"))
    return out


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("device", default_value="sim-rover-01", description="Name of the robot in YantraStack"),
        DeclareLaunchArgument("robot", default_value="rover", description="Its description: rover, quadruped, humanoid, or empty"),
        DeclareLaunchArgument("hardware", default_value="false", description="Allow motion on physical hardware. The device must also be armed in YantraStack"),
        DeclareLaunchArgument("localization", default_value="device", description="device: the robot says where it is. amcl: Nav2 finds out from the scan and the map"),
        DeclareLaunchArgument("initial_pose", default_value="-4.2 -2.6 1.5708", description="For amcl: x and y in metres and the heading in radians on the map"),
        OpaqueFunction(function=nodes),
    ])
