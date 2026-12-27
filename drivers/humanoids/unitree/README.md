# unitree: the walking robots G1 and Go2

Connects a Unitree G1 (humanoid) or Go2 (quadruped, a version that allows the SDK) through the maker's own Python
library, [unitree_sdk2_python](https://github.com/unitreerobotics/unitree_sdk2_python). The robot's controller keeps the
balance and moves the legs. YantraStack asks it to walk, to turn and, on the G1, to wave.

**How far it is tested: never on a robot.** It is written after the maker's sources and documentation. The automated
tests run the driver and the maker's library against a stand-in that uses the maker's own server classes and messages
over real DDS. How a real robot reacts is unknown until somebody tries it.

## What it offers

| | G1 | Go2 |
|---|---|---|
| `base.drive`, `base.turn`, `base.follow_velocity` | yes | yes |
| `body.wave` | yes | no |
| Position, heading, speed | From the robot's own estimate, which drifts | The same |
| Joints, IMU, temperature of the motors | yes | yes |
| Battery | not reported by this driver | charge and voltage |

**It does not see obstacles.** Neither the robot's laser scanner nor its cameras are used. The way has to be free, and
somebody has to hold the robot's remote control. There is no map, so `base.navigate_to` is missing.

It never changes the state of the robot. Standing up, lying down, damping and switching off the motors can make a robot
fall, so they stay with the person at the remote control. When the robot is not in a walking state, the driver refuses.

## Setting it up

1. Install the maker's library. It needs Cyclone DDS 0.10.2, which comes ready for Python 3.10 on x86_64 Linux and on
   Macs. On Linux with an ARM processor the script builds it, which takes some minutes and needs git, cmake and a
   compiler.

   ```bash
   drivers/humanoids/unitree/setup.sh
   ```

2. Connect the computer to the robot by cable and give it an address in the robot's network, as the maker describes.
3. Add the robot. `network` is the name of the network interface that leads to it:

   ```bash
   yantra devices add g1-1 --driver unitree --set model=G1 --set network=enp2s0 \
     --set max_speed=0.3m/s --set max_turn_rate=0.5rad/s --set calibration=2026-12-01
   ```

4. Bring the robot into its walking state with its remote control. Then commission and arm it as described in
   [Safety](../../../docs/safety.md).

DDS does not protect its messages. Whoever is in the same network can control the robot too. Use a cable or a network
of its own.

## How it stops

- Every command to the G1 is valid for half a second. If this program, the computer or the network fails, the robot gets
  no new one and stops. For the Go2 the maker's library offers no such limit; its documentation is said to give about
  one second. **Test this before anything else** (see below).
- Cancelling sends a speed of zero until the robot's own estimate shows that it stands. If it does not within 2.8 s, the
  task ends as `DID_NOT_STOP`.
- If the robot leans by more than 0.6 rad, the task ends as `FELL_OVER` and the device is disarmed.
- If the robot accepts commands but does not walk, the task fails with `DID_NOT_MOVE`. Users have
  [reported this](https://github.com/unitreerobotics/unitree_sdk2_python/issues/170) for some versions of the firmware.

## Before the first real walk

With the robot on a hoist or with somebody at the remote control, at 0.2 m/s and with three metres free on every side:

1. Compare the joints and the orientation that YantraStack shows with the robot.
2. **Pull the network cable while it walks slowly.** It must stop by itself. If it does not, do not use this driver.
3. Cancel a walk. The robot must stop and keep its balance.
4. Take over with the remote control during a walk.
