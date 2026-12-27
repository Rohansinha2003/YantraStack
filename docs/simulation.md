# Simulation

The simulated machines are models in [MuJoCo](https://mujoco.org), a physics engine. Motors have limited strength, objects have weight and friction, and an object that slips out of the fingers really falls. A simulated machine is used exactly like a physical one, by the same applications, through the same checks.

Three things look alike and are not the same:

| | What it is | How you recognize it |
|---|---|---|
| A drawing | A picture of a planned path. Nothing was calculated about forces | Studio draws it as a dashed line |
| A simulation | Calculated with physics. It shows what the model does | Every simulated machine and its results are marked *simulated*, with a dashed edge in Studio |
| Hardware | A physical machine | A solid edge, orange when it may move |

**A task that works in the simulation can fail on a real machine.** The masses, friction and motors of these models were chosen for this project. They do not belong to a product, and nobody has compared them with one.

## The machines

| Device | What it is |
|---|---|
| `sim-arm-01` | Arm with six joints and a gripper, 0.66 m reach |
| `sim-scara-01` | SCARA arm with four joints and a gripper |
| `sim-gantry-01` | Cartesian gantry with three axes, a turning wrist and a gripper |
| `sim-rover-01` | Robot with two driven wheels, laser scanner, camera and battery |
| `sim-quadruped-01` | Robot on four legs, twelve motors |
| `sim-humanoid-01` | Robot on two legs, twenty motors |
| `uno-1` | The real firmware for the Arduino Uno, compiled for this computer |
| `pi-1` | The driver of a Raspberry Pi, reading a small model of one |

The arms stand at a table with four objects, two shelves and a tray. The robots that travel share a small warehouse with a dock and three stations. What each machine offers, with all limits, is in the [reference](reference/interfaces.md).

The robots with legs have a simple walking controller of their own. It stands in for the controller of a manufacturer, so that YantraStack only sends tasks such as "go to station A".

## Use it

```bash
yantra simulate sim-rover-01        # opens the 3D view in Studio
yantra run examples/apps/warehouse-navigation --device sim-rover-01
yantra run examples/apps/warehouse-navigation --device sim-humanoid-01
```

In Studio, under **Workspace**, you can look at two machines side by side, change the speed, move objects, take pictures with the cameras, and replay the last eight tasks.

| Operation | What it does |
|---|---|
| `sim.reset` | Puts everything back where it was |
| `sim.set_speed speed=5` | Runs faster, up to 20 times, or slower |
| `sim.place_object object_id=red_box position=0,0.1,0.03m` | Moves an object as if a person had done it |
| `sim.inject_fault fault=slippery` | Breaks something. Which faults there are is in the [reference](reference/interfaces.md) |
| `sim.push "impulse=15N s"` | Shoves a robot on legs |
| `sim.set_battery charge=8%` | Empties the battery |

For automatic tests, a machine with `speed=0` runs as fast as the computer can:

```bash
yantra devices add test-arm --driver sim-arm --set model=scara --set speed=0
```

## Your own robot, from URDF

```bash
yantra devices add my-arm --driver sim-arm --set model=urdf --set urdf="$PWD/examples/robots/two-joints.urdf"
yantra connect my-arm
yantra tasks run my-arm arm.move_joints turn=1rad slide=0.05m
```

| Setting | Meaning |
|---|---|
| `urdf` | The file. Expand a xacro file first: `xacro robot.urdf.xacro > robot.urdf` |
| `packages` | Folders in which `package://` meshes are searched, separated by colons |
| `tool`, `tool_axis` | The link that carries the tool, and the direction in which it points |
| `gripper=true` | Attaches the built-in gripper, so that the robot can pick things up |
| `position` | Where the robot stands, for example `-0.35,0,0m` |
| `home` | Its rest position, one number for each joint |

Revolute, continuous, prismatic and fixed joints are read, with their limits, and STL and OBJ meshes. The import says what it cannot represent instead of leaving it out: joints that mimic others, closed chains, planar and floating joints, and meshes in other formats. Joints need limits. If the file gives no speed or force for a joint, 1 rad/s (or 1 m/s) and 100 N m (or 100 N) are used.

The import gives you kinematics, limits and collision checks. Its physics are only as good as the masses in the file.

## How it works

Each simulated machine is a program of its own with its own world. The physics take a step every 2 ms (4 ms for the rover) and sleep when nothing moves. If the computer cannot keep up, the simulation runs slower than real time and its health turns to *warning*; it does not skip steps.

A plan is made on a copy of the scene. The arm looks for joint positions with inverse kinematics, then for a path without collisions, first a straight one and then with a random search. The execution follows this path with the physics on, and it stops when something is hit or dropped.

A **rehearsal** copies the exact state of the simulation, runs the whole task on the copy, and leaves the original alone. Requests in words use it, see [ai.md](ai.md).

Gazebo is not used. ROS 2 works with these simulated machines, see [ros2.md](ros2.md).

## In the browser

The physics run on your computer, not in the browser. Studio gets the positions about thirty times a second and draws them with Three.js, so what you see is what the physics engine has calculated.
