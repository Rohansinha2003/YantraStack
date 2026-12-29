<!-- Written by scripts/docs.py. Change the source instead. -->

# Interfaces and capabilities

An interface is a promise. A device that names one reports these channels in these units, answers these queries and offers these operations. It may offer more. The conformance suite checks it (`yantra drivers test FOLDER`), and an application can rely on it.

## Interfaces

| Interface | Meaning | Channels | Queries | Operations |
|---|---|---|---|---|
| `Device` | Everything. It says what it is, reports its health, and can be read at any time without changing it. | – | – | – |
| `SimulatedDevice` | Not hardware. Whatever it reports is calculated, and whatever it does happens in a model. | – | – | – |
| `Sensor` | Measures something. Each value has a unit, and says how far it can be trusted when that is known. | `sensors`: any name (any) | – | – |
| `Battery` | Knows how full its battery is. | `battery`: charge (%), charging (true or false) | – | – |
| `IMU` | Feels how it turns and accelerates. At rest the acceleration points up and is about 9.81 m/s^2. | `imu`: angular_velocity (rad/s), acceleration (m/s^2) | – | – |
| `GPS` | Knows its place on the earth, and how exactly. | `gps`: latitude (deg), longitude (deg), altitude (m), accuracy (m) | – | – |
| `Encoder` | Measures how far its axes have turned or moved. | `encoders`: any name (rad or m) | – | – |
| `Motor` | Drives single motors. Each reports its speed. | `motors`: any name (rad/s or m/s) | – | `motor.*` |
| `LiDAR` | Measures distances around it in one plane, counterclockwise. A direction without an echo is empty. | `lidar`: ranges (m), first_angle (rad), step (rad), range_max (m) | – | – |
| `Camera` | Takes pictures. The query returns a PNG or JPEG with its size and the name of the camera; without a name it uses the main one. The picture may be smaller than wanted. Cameras that measure distance add a depth picture, and say where they are. | – | `camera` | – |
| `Gripper` | Holds things. | `tool`: gripper (m) | – | `gripper.open`, `gripper.close` |
| `RoboticArm` | Moves a tool with several joints. | `joints`: any name (rad or m)<br>`tool`: position (m), orientation (no unit) | `frames`, `locations` | `arm.home`, `arm.move_joints`, `arm.move_to` |
| `MobileBase` | Drives itself over the floor. | `base`: position (m), heading (rad), speed (m/s), turn_rate (rad/s)<br>`odometry`: position (m), heading (rad) | `frames`, `locations`, `map` | `base.*` |
| `HumanoidRobot` | Walks on two legs. Its own controller keeps the balance; YantraStack only gives it high-level tasks. | `joints`: any name (rad)<br>`body`: position (m), orientation (no unit), balanced (true or false) | `frames` | `body.*` |

Positions are in metres and angles in radians. A value is written as `{"value": 0.3, "unit": "m", "frame": "world"}`, and the runtime never converts one into another.

## What the shipped devices offer

Asked from the devices themselves, with their usual settings. The limits belong to these models; ask your own device with `yantra devices show NAME`. Drivers for hardware are described next to their code: [Universal Robots](../../drivers/robotic-arms/universal-robots/README.md), [Unitree](../../drivers/humanoids/unitree/README.md), [boards with Yantra Micro](../yantra-micro.md), [ROS 2 bases](../ros2.md).

### sim-arm-01

Driver `sim-arm`, simulated. Interfaces: SimulatedDevice, Device, RoboticArm, Gripper, Camera, Sensor.

| Operation | What it does | Parameters |  |
|---|---|---|---|
| `arm.follow_joints` | Follow joint positions that the sender keeps updating, as a trajectory controller does. Stops when the updates stop, and before a collision. | `linger`: number, in s, 0.5 to 60 (How long to wait for more once the updates stop, 3 s unless given)<br>Kept up to date while it runs: `gripper`: number, in m, 0 to 0.072 (Distance between the fingers)<br>`j1`: number, in rad, -2.9 to 2.9, required<br>`j2`: number, in rad, -1.8 to 2.2, required<br>`j3`: number, in rad, -2.6 to 2.7, required<br>`j4`: number, in rad, -3 to 3, required<br>`j5`: number, in rad, -2.2 to 2.2, required<br>`j6`: number, in rad, -3.1 to 3.1, required | moves, can be steered |
| `arm.home` | Return to the rest position. | none | moves, can pause |
| `arm.move_joints` | Move single joints. Joints that are left out stay where they are. | `j1`: number, in rad, -2.9 to 2.9<br>`j2`: number, in rad, -1.8 to 2.2<br>`j3`: number, in rad, -2.6 to 2.7<br>`j4`: number, in rad, -3 to 3<br>`j5`: number, in rad, -2.2 to 2.2<br>`j6`: number, in rad, -3.1 to 3.1 | moves, can pause |
| `arm.move_to` | Move the tool to a position, pointing down. | `target`: x, y and z, in m, frame world, required<br>`yaw`: number, in rad, -3.15 to 3.15 (Direction in which the fingers close) | moves, can pause |
| `arm.pick_and_place` | Pick up an object and put it somewhere else. | `destination`: string (Name of a place)<br>`object_id`: string (Name of the object)<br>`pick`: x, y and z, in m, frame world (Centre of the object, instead of its name)<br>`place`: x, y and z, in m, frame world (Where the centre of the object should end up, instead of a place) | moves, can pause |
| `gripper.close` | Close the gripper on whatever is between its fingers. | none | moves |
| `gripper.open` | Open the gripper. | none | moves |
| `sim.inject_fault` | Break something on purpose, to see how the system reacts. | `fault`: `none`, `slippery`, `jam`, `camera`, `disconnect`, required | – |
| `sim.place_object` | Move an object by hand, as if a person had done it. | `object_id`: string, required<br>`position`: x, y and z, in m, frame world, [-6, -6, 0] to [6, 6, 2], required<br>`yaw`: number, in rad | – |
| `sim.reset` | Put every object and the robot back where they started. | none | – |
| `sim.set_speed` | Run the simulation slower or faster than real time. | `speed`: number, 0.1 to 20, required | – |

### sim-scara-01

Driver `sim-arm`, simulated. Interfaces: SimulatedDevice, Device, RoboticArm, Gripper, Camera, Sensor.

| Operation | What it does | Parameters |  |
|---|---|---|---|
| `arm.follow_joints` | Follow joint positions that the sender keeps updating, as a trajectory controller does. Stops when the updates stop, and before a collision. | `linger`: number, in s, 0.5 to 60 (How long to wait for more once the updates stop, 3 s unless given)<br>Kept up to date while it runs: `elbow`: number, in rad, -2.8 to 2.8, required<br>`gripper`: number, in m, 0 to 0.072 (Distance between the fingers)<br>`lift`: number, in m, 0 to 0.215, required<br>`shoulder`: number, in rad, -2.4 to 2.4, required<br>`wrist`: number, in rad, -3.1 to 3.1, required | moves, can be steered |
| `arm.home` | Return to the rest position. | none | moves, can pause |
| `arm.move_joints` | Move single joints. Joints that are left out stay where they are. | `elbow`: number, in rad, -2.8 to 2.8<br>`lift`: number, in m, 0 to 0.215<br>`shoulder`: number, in rad, -2.4 to 2.4<br>`wrist`: number, in rad, -3.1 to 3.1 | moves, can pause |
| `arm.move_to` | Move the tool to a position, pointing down. | `target`: x, y and z, in m, frame world, required<br>`yaw`: number, in rad, -3.15 to 3.15 (Direction in which the fingers close) | moves, can pause |
| `arm.pick_and_place` | Pick up an object and put it somewhere else. | `destination`: string (Name of a place)<br>`object_id`: string (Name of the object)<br>`pick`: x, y and z, in m, frame world (Centre of the object, instead of its name)<br>`place`: x, y and z, in m, frame world (Where the centre of the object should end up, instead of a place) | moves, can pause |
| `gripper.close` | Close the gripper on whatever is between its fingers. | none | moves |
| `gripper.open` | Open the gripper. | none | moves |
| `sim.inject_fault` | Break something on purpose, to see how the system reacts. | `fault`: `none`, `slippery`, `jam`, `camera`, `disconnect`, required | – |
| `sim.place_object` | Move an object by hand, as if a person had done it. | `object_id`: string, required<br>`position`: x, y and z, in m, frame world, [-6, -6, 0] to [6, 6, 2], required<br>`yaw`: number, in rad | – |
| `sim.reset` | Put every object and the robot back where they started. | none | – |
| `sim.set_speed` | Run the simulation slower or faster than real time. | `speed`: number, 0.1 to 20, required | – |

### sim-gantry-01

Driver `sim-arm`, simulated. Interfaces: SimulatedDevice, Device, RoboticArm, Gripper, Camera, Sensor.

| Operation | What it does | Parameters |  |
|---|---|---|---|
| `arm.follow_joints` | Follow joint positions that the sender keeps updating, as a trajectory controller does. Stops when the updates stop, and before a collision. | `linger`: number, in s, 0.5 to 60 (How long to wait for more once the updates stop, 3 s unless given)<br>Kept up to date while it runs: `gripper`: number, in m, 0 to 0.072 (Distance between the fingers)<br>`wrist`: number, in rad, -3.1 to 3.1, required<br>`x`: number, in m, -0.3 to 0.4, required<br>`y`: number, in m, -0.25 to 0.25, required<br>`z`: number, in m, 0 to 0.21, required | moves, can be steered |
| `arm.home` | Return to the rest position. | none | moves, can pause |
| `arm.move_joints` | Move single joints. Joints that are left out stay where they are. | `wrist`: number, in rad, -3.1 to 3.1<br>`x`: number, in m, -0.3 to 0.4<br>`y`: number, in m, -0.25 to 0.25<br>`z`: number, in m, 0 to 0.21 | moves, can pause |
| `arm.move_to` | Move the tool to a position, pointing down. | `target`: x, y and z, in m, frame world, required<br>`yaw`: number, in rad, -3.15 to 3.15 (Direction in which the fingers close) | moves, can pause |
| `arm.pick_and_place` | Pick up an object and put it somewhere else. | `destination`: string (Name of a place)<br>`object_id`: string (Name of the object)<br>`pick`: x, y and z, in m, frame world (Centre of the object, instead of its name)<br>`place`: x, y and z, in m, frame world (Where the centre of the object should end up, instead of a place) | moves, can pause |
| `gripper.close` | Close the gripper on whatever is between its fingers. | none | moves |
| `gripper.open` | Open the gripper. | none | moves |
| `sim.inject_fault` | Break something on purpose, to see how the system reacts. | `fault`: `none`, `slippery`, `jam`, `camera`, `disconnect`, required | – |
| `sim.place_object` | Move an object by hand, as if a person had done it. | `object_id`: string, required<br>`position`: x, y and z, in m, frame world, [-6, -6, 0] to [6, 6, 2], required<br>`yaw`: number, in rad | – |
| `sim.reset` | Put every object and the robot back where they started. | none | – |
| `sim.set_speed` | Run the simulation slower or faster than real time. | `speed`: number, 0.1 to 20, required | – |

### sim-rover-01

Driver `sim-mobile`, simulated. Interfaces: SimulatedDevice, Device, MobileBase, LiDAR, IMU, Encoder, Battery, Camera, Sensor.

| Operation | What it does | Parameters |  |
|---|---|---|---|
| `base.drive` | Go straight ahead. Stops in front of obstacles. | `distance`: number, in m, -3 to 3, required (Negative goes backwards) | moves, can pause |
| `base.follow_velocity` | Drive at a speed and turn rate that the sender keeps updating, like a joystick or a navigation system. Stops when the updates stop, and in front of obstacles. | `linger`: number, in s, 0.5 to 60 (How long to wait for more once the updates stop, 3 s unless given)<br>Kept up to date while it runs: `speed`: number, in m/s, -0.56 to 0.8, required (Negative goes backwards)<br>`turn_rate`: number, in rad/s, -1.6 to 1.6, required (Positive turns left) | moves, can be steered |
| `base.navigate_to` | Go somewhere, planning a path around obstacles. | `destination`: string (Name of a station)<br>`heading`: number, in rad, -3.15 to 3.15 (Direction to face on arrival)<br>`position`: x and y, in m, frame map, [-5, -3.5] to [5, 3.5] (Point on the map, instead of a station) | moves, can pause |
| `base.turn` | Turn on the spot. | `angle`: number, in rad, -3.14 to 3.14, required (Positive turns left) | moves, can pause |
| `sim.inject_fault` | Break something on purpose, to see how the system reacts. | `fault`: `none`, `lidar`, `camera`, `wheel`, `disconnect`, required | – |
| `sim.place_object` | Move an object by hand, as if a person had done it. | `object_id`: string, required<br>`position`: x, y and z, in m, frame world, [-6, -6, 0] to [6, 6, 2], required<br>`yaw`: number, in rad | – |
| `sim.reset` | Put every object and the robot back where they started. | none | – |
| `sim.set_battery` | Set the simulated battery charge. | `charge`: number, in %, 0 to 100, required | – |
| `sim.set_speed` | Run the simulation slower or faster than real time. | `speed`: number, 0.1 to 20, required | – |

### sim-quadruped-01

Driver `sim-mobile`, simulated. Interfaces: SimulatedDevice, Device, MobileBase, LiDAR, IMU, Battery, Camera, Sensor.

| Operation | What it does | Parameters |  |
|---|---|---|---|
| `base.drive` | Go straight ahead. Stops in front of obstacles. | `distance`: number, in m, -3 to 3, required (Negative goes backwards) | moves, can pause |
| `base.follow_velocity` | Drive at a speed and turn rate that the sender keeps updating, like a joystick or a navigation system. Stops when the updates stop, and in front of obstacles. | `linger`: number, in s, 0.5 to 60 (How long to wait for more once the updates stop, 3 s unless given)<br>Kept up to date while it runs: `speed`: number, in m/s, -0.49 to 0.7, required (Negative goes backwards)<br>`turn_rate`: number, in rad/s, -1.2 to 1.2, required (Positive turns left) | moves, can be steered |
| `base.navigate_to` | Go somewhere, planning a path around obstacles. | `destination`: string (Name of a station)<br>`heading`: number, in rad, -3.15 to 3.15 (Direction to face on arrival)<br>`position`: x and y, in m, frame map, [-5, -3.5] to [5, 3.5] (Point on the map, instead of a station) | moves, can pause |
| `base.turn` | Turn on the spot. | `angle`: number, in rad, -3.14 to 3.14, required (Positive turns left) | moves, can pause |
| `body.crouch` | Bend the knees until the hips are at a height. | `height`: number, in m, 0.12 to 0.3, required (Height of the hips over the floor) | moves |
| `body.stand` | Stand upright. | none | moves |
| `sim.inject_fault` | Break something on purpose, to see how the system reacts. | `fault`: `none`, `lidar`, `camera`, `motor`, `disconnect`, required (motor: one knee loses its strength) | – |
| `sim.place_object` | Move an object by hand, as if a person had done it. | `object_id`: string, required<br>`position`: x, y and z, in m, frame world, [-6, -6, 0] to [6, 6, 2], required<br>`yaw`: number, in rad | – |
| `sim.push` | Shove the robot, to see whether it keeps its balance. | `direction`: number, in rad, -3.15 to 3.15 (0 pushes it forwards, positive to its left)<br>`impulse`: number, in N s, 0 to 100, required (A firm shove by a person is about 15) | – |
| `sim.reset` | Put every object and the robot back where they started. | none | – |
| `sim.set_battery` | Set the simulated battery charge. | `charge`: number, in %, 0 to 100, required | – |
| `sim.set_speed` | Run the simulation slower or faster than real time. | `speed`: number, 0.1 to 20, required | – |

### sim-humanoid-01

Driver `sim-humanoid`, simulated. Interfaces: SimulatedDevice, Device, HumanoidRobot, MobileBase, LiDAR, IMU, Battery, Camera, Sensor.

| Operation | What it does | Parameters |  |
|---|---|---|---|
| `base.drive` | Go straight ahead. Stops in front of obstacles. | `distance`: number, in m, -3 to 3, required (Negative goes backwards) | moves, can pause |
| `base.follow_velocity` | Drive at a speed and turn rate that the sender keeps updating, like a joystick or a navigation system. Stops when the updates stop, and in front of obstacles. | `linger`: number, in s, 0.5 to 60 (How long to wait for more once the updates stop, 3 s unless given)<br>Kept up to date while it runs: `speed`: number, in m/s, -0.21 to 0.3, required (Negative goes backwards)<br>`turn_rate`: number, in rad/s, -0.35 to 0.35, required (Positive turns left) | moves, can be steered |
| `base.navigate_to` | Go somewhere, planning a path around obstacles. | `destination`: string (Name of a station)<br>`heading`: number, in rad, -3.15 to 3.15 (Direction to face on arrival)<br>`position`: x and y, in m, frame map, [-5, -3.5] to [5, 3.5] (Point on the map, instead of a station) | moves, can pause |
| `base.turn` | Turn on the spot. | `angle`: number, in rad, -3.14 to 3.14, required (Positive turns left) | moves, can pause |
| `body.crouch` | Bend the knees until the hips are at a height. | `height`: number, in m, 0.42 to 0.64, required (Height of the hips over the floor) | moves |
| `body.look` | Turn the head, and with it the camera. | `pitch`: number, in rad, -0.5 to 0.7 (Positive looks down)<br>`yaw`: number, in rad, -1.3 to 1.3, required (Positive looks to the left) | moves |
| `body.stand` | Stand upright. | none | moves |
| `body.wave` | Raise a hand and wave. | `hand`: `left`, `right` (right if you do not say)<br>`times`: number, 1 to 10 (3 if you do not say) | moves |
| `sim.inject_fault` | Break something on purpose, to see how the system reacts. | `fault`: `none`, `lidar`, `camera`, `motor`, `disconnect`, required (motor: one knee loses its strength) | – |
| `sim.place_object` | Move an object by hand, as if a person had done it. | `object_id`: string, required<br>`position`: x, y and z, in m, frame world, [-6, -6, 0] to [6, 6, 2], required<br>`yaw`: number, in rad | – |
| `sim.push` | Shove the robot, to see whether it keeps its balance. | `direction`: number, in rad, -3.15 to 3.15 (0 pushes it forwards, positive to its left)<br>`impulse`: number, in N s, 0 to 100, required (A firm shove by a person is about 15) | – |
| `sim.reset` | Put every object and the robot back where they started. | none | – |
| `sim.set_battery` | Set the simulated battery charge. | `charge`: number, in %, 0 to 100, required | – |
| `sim.set_speed` | Run the simulation slower or faster than real time. | `speed`: number, 0.1 to 20, required | – |

### uno-1

Driver `virtual-uno`, simulated. Interfaces: SimulatedDevice, Device, Sensor.

| Operation | What it does | Parameters |  |
|---|---|---|---|
| `led.identify` | Blink the board's own LED three times. | none | – |
| `sim.inject_fault` | Break the virtual board on purpose, to see how the system reacts. | `fault`: `hang`, `garbage`, `unplug`, required | – |

### pi-1

Driver `virtual-pi`, simulated. Interfaces: SimulatedDevice, Device, Sensor, IMU.

| Operation | What it does | Parameters |  |
|---|---|---|---|
| `led.identify` | Blink the status light three times. | none | – |
| `sim.inject_fault` | Break the simulated board on purpose, to see how the system reacts. | `fault`: `none`, `overheat`, `undervoltage`, `sensor`, `disconnect`, required | – |
| `sim.set_input` | Set a digital input of the simulated board. | `high`: boolean, required<br>`input`: string, required (Its name, such as door) | – |

### this-computer

Driver `computer`, hardware. Interfaces: Device, Sensor.

It offers no operations.
