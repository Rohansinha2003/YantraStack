# ROS 2

YantraStack works without ROS. If you use ROS 2 Jazzy, there are two ways to connect both:

- **A YantraStack machine in ROS.** The bridge offers it with standard messages, so RViz, Nav2, MoveIt 2 and your own nodes can use it.
- **A ROS robot in YantraStack.** The driver [ros2-base](../drivers/mobile-robots/ros2-base/README.md) makes a mobile robot that already runs ROS 2 a device like any other.

In both directions every command passes the checks of the runtime. A physical machine also has to be armed, see [safety.md](safety.md).

Tested on macOS with RoboStack's build of Jazzy and the simulated machines. **Not tested:** Ubuntu with ROS from apt, a physical robot, Gazebo.

## Install and build

```bash
scripts/ros2.sh setup     # installs ROS 2 into the project (5 GB). Not needed where /opt/ros/jazzy exists
scripts/ros2.sh build
scripts/ros2.sh test      # with running nodes, takes some minutes
```

`scripts/ros2.sh run COMMAND` runs any command with the workspace loaded. By default ROS only talks to this computer, on domain 42, so that an experiment never reaches a robot in the network. Set `ROS_DOMAIN_ID` and `ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET` to change that.

## A machine in ROS

```bash
yantra start
scripts/ros2.sh run ros2 launch yantra_bridge robot.launch.py device:=sim-rover-01 robot:=rover
```

| Topic | Type | From |
|---|---|---|
| `joint_states` | `sensor_msgs/JointState` | arms, robots with legs, wheels |
| `/tf`, `/tf_static` | | everything with frames |
| `odom`, `map` | `nav_msgs/Odometry`, `nav_msgs/OccupancyGrid` | mobile robots |
| `scan`, `imu`, `battery_state` | `sensor_msgs/LaserScan`, `Imu`, `BatteryState` | what has them |
| `NAME/image_raw`, `NAME/camera_info`, `NAME/depth/image_raw` | `sensor_msgs/Image`, `CameraInfo` | cameras, only while somebody listens |
| `readings` | `yantra_interfaces/Readings` | all other sensors, with unit and quality |
| `cmd_vel` (input) | `geometry_msgs/TwistStamped` | mobile robots |

| Service or action | Type | Does |
|---|---|---|
| `check_task` | `yantra_interfaces/CheckTask` | asks the machine whether it can do something |
| `execute_task` | `yantra_interfaces/ExecuteTask` | runs any capability |
| `pick_and_place` | `yantra_interfaces/PickAndPlace` | arms |
| `navigate_to_pose` | `nav2_msgs/NavigateToPose` | mobile robots, planned by the machine itself |

The other arguments of the launch file, such as `namespace`, `frame_prefix` and `rate_hz`, are shown by `ros2 launch yantra_bridge robot.launch.py --show-args`.

The node `yantra_discovery` publishes all devices (`yantra/devices`), the events of the runtime and `/diagnostics`, and connects a device with the service `yantra/connect_device`:

```bash
scripts/ros2.sh run ros2 run yantra_bridge yantra_discovery
```

**An [ordinary camera](../drivers/cameras/camera/README.md)** appears as `main/image_raw`. Nobody has calibrated it, so its `camera_info` holds zeros, and it has no place in TF.

**Speeds on `cmd_vel` have to keep coming.** The bridge passes them on with their time. Old ones are refused, and the robot stops when they stop. When the bridge itself ends, the robot stops too.

**Physical machines** are read only, until you launch with `hardware:=true` *and* somebody has armed the machine.

## Units and frames

ROS uses metres, radians and seconds, and so do the interfaces of YantraStack. Everything that has to be converted, such as percent of the battery, the layout of quaternions or the direction of a camera, is converted in one file, [conversions.py](../robotics/ros2/src/yantra_bridge/yantra_bridge/conversions.py), with tests for each case. A value in an unknown unit or frame is refused, not passed on.

Frames follow REP-103 and REP-105: `map` → `odom` → `base_footprint` → `base_link`. Goals have to be in `map` for mobile robots and in `world` for arms.

## ros2_control and MoveIt 2

```bash
scripts/ros2.sh run ros2 launch yantra_manipulation moveit.launch.py device:=sim-arm-01 robot:=six_axis
scripts/ros2.sh run ros2 run yantra_manipulation pick_and_place --object orange_block --place 0.15 -0.15
```

The package `yantra_hardware` is a `SystemInterface` for ros2_control. While its controllers are active, ROS owns the arm and nobody else can move it. MoveIt plans with the objects that the device reports.

The checks of the device stay in force: limits of speed and position, and a stop before a collision.

## Nav2

```bash
scripts/ros2.sh run ros2 launch yantra_navigation navigation.launch.py device:=sim-rover-01 robot:=rover
scripts/ros2.sh run ros2 run yantra_navigation tour --device sim-rover-01 station_a station_b dock
```

Nav2 gets the size and the speeds of the robot from the device. With `localization:=amcl` it finds the position itself, from the laser scan and the map.

## The packages

| Package | Holds |
|---|---|
| `yantra_interfaces` | Messages, services and actions |
| `yantra_description` | URDF of the simulated robots, made from the same source as the simulation |
| `yantra_bridge` | The two nodes and all conversions |
| `yantra_hardware` | ros2_control interface in C++, on top of the [C++ SDK](../sdk/cpp/README.md) |
| `yantra_manipulation` | Controllers, MoveIt configuration, pick and place |
| `yantra_navigation` | Nav2 configuration, a tour of stations |

They are in [robotics/ros2/src](../robotics/ros2/src). If you change a simulated robot, `scripts/generate.sh` writes its description and configuration again.

micro-ROS is not used. Boards talk to YantraStack over a protocol of its own that also fits on an Arduino Uno, see [yantra-micro.md](yantra-micro.md). If you want to use micro-ROS on a larger board, connect it to your ROS system in the usual way; YantraStack does not see it.
