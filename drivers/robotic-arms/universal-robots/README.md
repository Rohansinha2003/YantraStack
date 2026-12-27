# universal-robots: an arm of Universal Robots with PolyScope 5

Reads the arm over RTDE and moves it with small URScript programs. Applications use the same operations as on the
simulated arms: `arm.home`, `arm.move_joints` and `arm.move_to`.

**How far it is tested: never on a robot, and never on the maker's simulator.** It is written after the maker's
documentation. The automated tests run it against a stand-in controller that executes the programs it receives. The
maker's own RTDE client also works with that stand-in. Treat the first start on a robot as an experiment, with somebody
at the emergency stop button.

## What the robot needs

- PolyScope 5.6 or a later version of PolyScope 5. PolyScope X and the CB series are refused.
- **Remote control** switched on in the settings, and the robot switched to it at its control panel.
- These services allowed for this computer, under Settings, Security, Services: RTDE, the secondary client interface and
  the dashboard server.
- The tool centre point and the load set in the robot's installation.
- **Safety planes and limits set in the robot's own safety configuration.** YantraStack does not know what stands around
  the robot. Its workspace is a box that you promise to keep free.
- An upright robot. `arm.move_to` points the tool against the z axis of the robot's base, so on a tilted or hanging
  robot it does not point down.

## Adding it

```
yantra devices add ur-1 --driver universal-robots --set address=192.168.0.10 --set model=UR5e \
  --set workspace_min=-0.6,-0.6,0.05m --set workspace_max=0.6,0.6,0.8m --set max_speed=0.25m/s \
  --set calibration=2026-12-01 --set "places=shelf=0.4,-0.2,0.3; bin=0.4,0.2,0.1"
```

It then appears online and can be read. It moves only after an administrator has allowed physical motion, filled in the
commissioning record and armed it: see [Safety](../../../docs/safety.md). Whoever changes the address, the model or a
limit has to commission it again.

## What happens during a movement

1. The driver follows the path with the maker's published measurements. It refuses a path on which the tool leaves the
   workspace, the elbow or the wrist sinks below it, or the wrist comes too close to the arm itself. The last check is
   rough: straight lines with an estimated thickness.
2. It limits the speed so that neither the tool nor the elbow is faster than `max_speed`.
3. It sends one program with one movement. The robot works out the exact target with its own calibrated measurements,
   checks it against its safety settings, and refuses if it would get there in another way than the one that was checked.
4. The loop that watches the movement also feeds a watchdog in the controller. If this computer, the driver or the network
   fails, the robot ends the program by itself after a tenth of a second. The setting `max_silence` changes that, up to
   half a second: on a busy computer it avoids needless stops, and the arm moves on that much longer when something fails.

| What happens | How the task ends |
|---|---|
| Somebody cancels or pauses | The arm brakes along its path. The task waits until it stands still |
| Protective stop, safeguard, emergency stop | Faulted. The program is ended, so nothing goes on after the release. The device has to be armed again |
| The connection is lost | Faulted. The watchdog stops the arm |
| The program is stopped at the control panel | Failed, once the arm stands still |

The driver never switches the robot on, releases its brakes or releases a protective stop. A person does that at the
control panel.

## Before the first real movement

Go through this with a person at the emergency stop button, at 0.05 m/s and with nothing in the workspace:

1. Compare the position that YantraStack shows with the one on the control panel, in three different poses.
2. Cancel a movement. The arm must brake at once.
3. **Pull the network cable during a slow movement.** The arm must stop by itself.
4. Press the emergency stop during a movement, release it, and see that nothing goes on.
5. Ask for a target outside the workspace and for one behind a safety plane. Both must be refused.

## What it does not do

No gripper, no force control, no straight movements of the tool, no reaction to objects in its way. `arm.pick_and_place`
is therefore missing, and applications that need it refuse this robot.

Sources: [RTDE guide](https://docs.universal-robots.com/tutorials/communication-protocol-tutorials/rtde-guide.html),
[script manual 5.24](https://www.universal-robots.com/manuals/EN/HTML/SW5_24/Content/prod-scriptmanual/),
[dashboard server](https://www.universal-robots.com/articles/ur/dashboard-server-e-series-port-29999/),
[measurements of the arms](https://www.universal-robots.com/articles/ur/application-installation/dh-parameters-for-calculations-of-kinematics-and-dynamics/).
