"""MoveIt 2 for a YantraStack arm, on top of ros2_control.

ros2 launch yantra_manipulation moveit.launch.py device:=sim-arm-01 robot:=six_axis
ros2 run yantra_manipulation pick_and_place --object orange_block --place 0.15 -0.15
"""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from xacro import process_file


def nodes(context):
    device, robot, hardware = (LaunchConfiguration(n).perform(context) for n in ("device", "robot", "hardware"))
    share = Path(get_package_share_directory("yantra_manipulation"))
    urdf = process_file(str(Path(get_package_share_directory("yantra_description")) / "urdf" / f"{robot}.urdf")).toxml()
    description = {"robot_description": ParameterValue(urdf, value_type=str), "robot_description_semantic": ParameterValue((share / "config" / f"{robot}.srdf").read_text(), value_type=str)}
    return [
        IncludeLaunchDescription(str(share / "launch/control.launch.py"), launch_arguments={"device": device, "robot": robot, "hardware": hardware}.items()),
        Node(package="moveit_ros_move_group", executable="move_group", output="screen",
             parameters=[description, str(share / "config" / f"{robot}.moveit.yaml"), {"publish_robot_description_semantic": True}]),
        Node(package="yantra_manipulation", executable="scene", parameters=[{"device": device}], output="screen"),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("device", default_value="sim-arm-01", description="Name of the arm in YantraStack"),
        DeclareLaunchArgument("robot", default_value="six_axis", description="Its description: six_axis, scara or gantry. Poses as goals need the six_axis; the others have fewer joints"),
        DeclareLaunchArgument("hardware", default_value="false", description="Allow motion on physical hardware. The device must also be armed in YantraStack"),
        OpaqueFunction(function=nodes),
    ])
