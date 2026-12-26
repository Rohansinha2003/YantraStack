"""One YantraStack device in ROS 2, with its description if there is one.

ros2 launch yantra_bridge robot.launch.py device:=sim-rover-01 robot:=rover
"""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from xacro import process_file

ARGUMENTS = {
    "device": ("", "Name of the device in YantraStack, for example sim-rover-01"),
    "robot": ("", "Its description in yantra_description: six_axis, scara, gantry, rover, quadruped or humanoid. Empty without a description"),
    "description": ("", "Path of another URDF or xacro file, instead of robot"),
    "namespace": ("", "Put all topics and actions under this name"),
    "frame_prefix": ("", "Put this in front of every frame but map and world, for example rover_1/"),
    "hardware": ("false", "Allow motion on physical hardware. The device must also be armed in YantraStack"),
    "rate_hz": ("20.0", "How often the state is published, 0.1 to 60"),
    "navigate": ("true", "Offer the action navigate_to_pose, carried out by the device itself. Switch it off when Nav2 runs"),
    "cmd_vel": ("true", "Follow velocity commands"),
    "cmd_vel_stamped": ("true", "TwistStamped on cmd_vel; false for Twist"),
    "localization": ("device", "Who says where the robot is on the map: device, or none if something else publishes map -> odom"),
    "control": ("false", "Add the ros2_control part to the description, and leave joint_states to ros2_control"),
    "params": ("", "A file with further parameters of the bridge"),
}


def nodes(context):
    def given(name):
        return LaunchConfiguration(name).perform(context)
    share, robot, control, text = Path(get_package_share_directory("yantra_bridge")), given("robot"), given("control") == "true", ""
    if given("description"):
        text = process_file(given("description")).toxml()
    elif robot:
        about = {"robot": robot, "control": given("control"), "device": given("device"), "hardware": given("hardware")}
        text = process_file(str(Path(get_package_share_directory("yantra_description")) / "urdf/robot.urdf.xacro"), mappings=about).toxml()
    settings = [str(f) for f in (share / "config" / f"{robot}.yaml", Path(given("params"))) if f.is_file()]
    own = {
        "device": given("device"), "rate_hz": float(given("rate_hz")), "frame_prefix": given("frame_prefix"), "hardware": given("hardware") == "true", "navigate": given("navigate") == "true",
        "cmd_vel": given("cmd_vel") == "true", "cmd_vel_stamped": given("cmd_vel_stamped") == "true", "localization": given("localization"), "publish_joint_states": not control,
        "robot_description": ParameterValue(text, value_type=str)}
    out = [Node(package="yantra_bridge", executable="yantra_robot", name="yantra_robot", namespace=given("namespace"), parameters=[*settings, own], output="screen", respawn=True, respawn_delay=2.0)]
    if text:
        out.append(Node(package="robot_state_publisher", executable="robot_state_publisher", namespace=given("namespace"), output="screen",
                        parameters=[{"robot_description": ParameterValue(text, value_type=str), "frame_prefix": given("frame_prefix")}]))
    return out


def generate_launch_description():
    return LaunchDescription([*(DeclareLaunchArgument(name, default_value=default, description=text) for name, (default, text) in ARGUMENTS.items()), OpaqueFunction(function=nodes)])
