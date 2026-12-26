"""A YantraStack arm behind ros2_control: trajectories and a gripper, through the checks of YantraStack.

ros2 launch yantra_manipulation control.launch.py device:=sim-arm-01 robot:=six_axis
"""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def nodes(context):
    device, robot, hardware = (LaunchConfiguration(n).perform(context) for n in ("device", "robot", "hardware"))
    settings = str(Path(get_package_share_directory("yantra_manipulation")) / "config" / f"{robot}.controllers.yaml")
    bridge = str(Path(get_package_share_directory("yantra_bridge")) / "launch/robot.launch.py")
    return [
        IncludeLaunchDescription(bridge, launch_arguments={"device": device, "robot": robot, "hardware": hardware, "control": "true"}.items()),
        Node(package="controller_manager", executable="ros2_control_node", parameters=[settings], output="screen"),
        Node(package="controller_manager", executable="spawner", arguments=["joint_state_broadcaster", "arm_controller", "gripper_controller", "--param-file", settings, "--controller-manager-timeout", "30"], output="screen"),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("device", default_value="sim-arm-01", description="Name of the arm in YantraStack"),
        DeclareLaunchArgument("robot", default_value="six_axis", description="Its description: six_axis, scara or gantry"),
        DeclareLaunchArgument("hardware", default_value="false", description="Allow motion on physical hardware. The device must also be armed in YantraStack"),
        OpaqueFunction(function=nodes),
    ])
