# ros2-base: a mobile robot that runs ROS 2

Connects a robot to YantraStack through its standard ROS 2 topics and Nav2. The robot keeps its own drivers and its own
navigation.

**How far it is tested.** The automated tests drive the simulated rover through this driver, Nav2 and the YantraStack
ROS bridge, on ROS 2 Jazzy under macOS. It has not been tried with a physical robot, or on Ubuntu with ROS from apt.

## What the robot has to offer

| Topic or action | Type | Without it |
|---|---|---|
| `odom` | `nav_msgs/Odometry`, frames named | The device does not connect |
| `cmd_vel` | `geometry_msgs/TwistStamped`, or `Twist` with `stamped: false` | It cannot move |
| `/tf` with map → base, and `map` | `nav_msgs/OccupancyGrid`, not rotated | Position in the odometry frame only, no places |
| `navigate_to_pose` | Nav2 | No `base.navigate_to` |
| `compute_path_to_pose` | Nav2 | No path and no duration before the start |
| `scan` | `sensor_msgs/LaserScan` | It does not stop in front of obstacles when it is driven by hand |
| `imu`, `battery_state` | `sensor_msgs/Imu`, `sensor_msgs/BatteryState` | The values are missing |

The driver looks for these once, while it connects. Connect the device again after starting Nav2 later.

## Add it

```bash
yantra devices add base-1 --driver ros2-base \
  --set max_speed=0.4m/s --set max_turn_rate=1rad/s --set radius=250mm \
  --set calibration=2026-12-01 --set "places=dock=0,0,1.57; shelf=2.5,1,0"
```

- `max_speed`, `max_turn_rate` and `radius` have no default, because a wrong one is dangerous.
- `places` are `name=x,y,heading` in metres and radians on the robot's map.
- `network: subnet` looks for the robot in the local network. Without it, only this computer is searched. ROS 2 does not
  protect its messages by itself, so use a network of its own or SROS 2.
- `domain_id` and `namespace` have to match the robot.

Then commission and arm it as described in [docs/safety.md](../../../docs/safety.md). YantraStack cannot tell whether a
robot behind ROS topics is real. It treats every one as hardware, a Gazebo simulation too.

## Check this before you commission it

1. **The robot stops by itself when `cmd_vel` stops.** Lift the wheels, publish a slow speed, and pull the network cable
   or kill the publisher. The base has to stop within its own time limit, usually 0.5 s. If it keeps rolling, do not use
   it: nothing in YantraStack can replace this.
2. **The emergency stop** works without any software.
3. **The scanner sees the obstacles that matter.** A flat laser scanner sees nothing above or below its plane.
4. `max_speed` fits the ground and the load. The driver expects that the robot brakes with at least 0.4 m/s².

A change of a limit, the namespace, the domain or the network makes the commissioning invalid.

## How it behaves

- When it is driven by hand or by a program (`base.follow_velocity`), it sends `cmd_vel` 20 times a second, sends zero as
  soon as the values stop coming, and slows down in front of what the scanner sees. A silent scanner counts as an
  obstacle.
- When the odometry stays away for one second, the task ends as `CONNECTION_LOST`, and the device is disarmed.
- After every stop it waits until the odometry confirms the standstill. If that does not happen within 2.5 s, the task
  ends as `DID_NOT_STOP`.
- If Nav2 gives up, the task fails with Nav2's own message. It is not tried again.
