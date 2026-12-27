# Safety

**YantraStack is not a safety system.** It runs on an ordinary computer with an ordinary operating system, and it can fail in ways that nobody has thought of. Its checks and its stop buttons make mistakes less likely. They must never be what keeps a person from being hurt.

What keeps people safe has to work without YantraStack:

- an **emergency stop in hardware** within reach, tested, that takes the energy away or stops the machine through its own safety controller
- the **manufacturer's controller** with its safety functions, set up for your place: limits of speed and force, safety planes, protective stops
- **distance or a guard**, until somebody qualified has decided otherwise
- a **risk assessment** by a person who is qualified for it, for this machine, this tool, this load and this place

No version of YantraStack has moved a physical robot yet. Whoever does it first is making an experiment, and should set it up like one.

## What the software does

### Nothing moves by default

After the installation, physical motion is off. For a physical machine to move, all of these must be true at the same moment:

| Condition | Otherwise |
|---|---|
| An administrator has turned on `safety.allow_physical_motion` | `PHYSICAL_MOTION_DISABLED` |
| The machine has a complete commissioning record with a name. Other settings mean adding it again, and then the record is empty | `NOT_COMMISSIONED`, `COMMISSIONING_INCOMPLETE` |
| It is calibrated, and with the same calibration as when it was commissioned | `NOT_CALIBRATED`, `CALIBRATION_CHANGED` |
| It is connected | `DEVICE_OFFLINE` |
| Somebody has armed it, and the time is not over | `NOT_ARMED` |
| The request to start is not older than 5 seconds | `STALE_COMMAND` |
| Nothing has changed since the plan was made | `STALE_PLAN` |
| The program has said that it means the real machine | `HARDWARE_NOT_CONFIRMED` |
| Nobody else uses that part of the machine | it waits, or `RESOURCE_BUSY` |
| The request is within the capability, the units, the limits and the workspace | the reason |

Simulated machines need none of this. They are marked as simulated everywhere, and hardware is never shown as simulated.

### When something goes wrong

- **Lost connection, or a driver that ends or hangs.** The task ends as *faulted*, and the machine is disarmed. *Faulted* means: nobody knows for certain what the machine did.
- **Turning off physical motion, or disarming,** cancels what moves.
- **After a crash, a restart or a power cut** nothing is armed, and no task is started again. Not one that was running, and not one that was waiting.
- **A cancellation** is a controlled stop. The task is over when the driver confirms that the machine is at rest. If that does not happen within 3 seconds, the task is *faulted*.
- **Steering** by hand or by ROS ends when the updates stop coming. On the simulated robots the brakes are on 0.2 to 0.3 seconds later.

Every arming, commissioning, refusal and stop is recorded with the name of the person or the application. Records are kept for at least 30 days, and Studio cannot delete them.

### Applications and language models

An application can never commission, arm or change a setting. A language model has no access to a machine at all. It gets lists of what the camera has measured and what the machine offers, and may choose from them. Ordinary code makes a task out of the choice, the machine checks it, the simulation tries it, and a person approves it by name. See [ai.md](ai.md).

## Bringing a machine into operation

Do these steps in this order. Stop at the first one that does not go as expected.

1. **Read the README of its driver.** It says how far the driver was tested, how the machine stops when the computer is gone, and what to check first.
2. **Set up the machine with the maker's own tools**: safety limits, tool, load, workspace. Test the emergency stop.
3. **Add it and only read.** Set speeds and workspace as low as possible.

   ```bash
   yantra devices add ur-1 --driver universal-robots --set address=192.168.0.10 ...
   yantra devices watch ur-1
   ```

   Compare the positions and the units with the machine's own display, in at least three positions.
4. **Try the task in the simulation** with a machine of the same kind and a place that looks like yours.
5. **Do the risk assessment**, or have it done. Decide who may be where while it moves.
6. **Commission it.** Each statement is a promise by the person whose name is on it:

   ```bash
   yantra config set safety.allow_physical_motion true
   yantra devices commission ur-1 --approved-by "Asha Rao" \
     --emergency-stop-tested --limits-reviewed --risk-assessment-done --notes "Cell 2, no payload"
   ```

7. **Arm it for a short time, with a person at the emergency stop.** The first movement is small, slow and in free space.

   ```bash
   yantra devices arm ur-1 --ttl 60
   yantra tasks run ur-1 arm.home
   yantra devices disarm ur-1
   ```

8. **Test the stops during slow movements**: cancel the task, pull the network cable, end the runtime, press the emergency stop. After each of them the machine must stand still, and must not go on when the cause is gone.
9. **Write down what you did**, with model, firmware and versions. If you want to share it, [HARDWARE_SUPPORT.md](../HARDWARE_SUPPORT.md) is the place.

In Studio the same steps are under **Devices**, in the tab **Safety** of the machine.

Repeat the steps from 3 when the tool, the load, the place, the firmware or the driver changes. The runtime notices another calibration. It cannot notice that somebody has moved a table.

## What it cannot do

- It does not see people. None of the drivers reacts to a person in the workspace.
- It does not know what stands around a physical machine, unless its driver is told.
- The operating system is not a real-time system. A stop over a network or from a browser can come late, or not at all.
- The checks of the simulated machines were tested in the simulation. Nobody has compared the simulation with a real machine.
- Nothing here was certified or examined for conformity with ISO 10218, ISO 13849, IEC 61508 or any other standard.

If a machine moved when it should not have, use its emergency stop, keep everybody away, save `yantra backup create`, and report it as described in [SECURITY.md](../SECURITY.md).
