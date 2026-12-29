# Known limitations

What does not work, what is missing, and what nobody knows yet, for version 0.3.0. If you find something that belongs here, please add it.

## Never tried

These parts are written and tested as far as that is possible without the real thing. How they behave with it is unknown.

- **Any physical robot.** The drivers for Universal Robots, Unitree and ROS 2 robots have only met programs that imitate them.
- **Any physical board.** The firmware compiles for five boards. None of them ever ran it.
- **A Raspberry Pi, a Jetson, a PC.** YantraStack ran on one Mac, in virtual machines with ARM processors, and for some minutes in an emulated PC.
- **A real camera.** The driver for ordinary cameras was tested with painted pictures. Everything that finds objects only knows pictures from the simulation, which has even light and no noise.
- **Claude and local language models.** There were no credentials here. The code that calls them was tested against stand-ins, so nothing is known about how well they understand requests.
- **The pipeline on GitHub.** The workflows were checked with a tool, and never ran.
- **Many users, many robots, many months.** The largest fleet had two computers. The longest run took 13 hours.

[HARDWARE_SUPPORT.md](../HARDWARE_SUPPORT.md) has the state of each machine.

## Missing

**Hardware**
- No drivers for cameras with depth, grippers, single motors, GPS or laser scanners, except through ROS 2. An ordinary camera shows pictures, and nothing can be located in them. The interfaces `Motor` and `GPS` exist, and no shipped driver uses them.
- The firmware reads. It cannot drive motors, servos or other outputs, and does not read I2C or SPI sensors.
- No CAN bus and no micro-ROS.
- Arms of Universal Robots: no gripper, no force control, no straight movements, and nothing notices an object in the way.
- Robots of Unitree: no obstacles, no map, no arms except the wave of the G1.

**Working together**
- An application uses one machine at a time. Two robots that hand something over have to be coordinated by your own program with reservations.
- A fleet can be watched and stopped, and can be given single tasks. There is no shared map, no traffic control, no distribution of work, and an application or an update has to be installed on each computer.

**Seeing and understanding**
- Objects are found by one clear colour, with a camera that measures depth. There is no general object detector and no recognition of people.
- Requests in words work in English, for the eight actions in [ai.md](ai.md).

**Operation**
- Nothing looks for new versions by itself. An update is a file that somebody brings.
- Updates of YantraStack can be undone, updates of Ubuntu's packages cannot.
- Alerts appear in Prometheus. Sending them somewhere is left to you.
- No single sign-on and no second factor.
- No public place to publish applications. The registry is on each computer.
- No support for Windows or for Macs with Intel processors.

**Left out on purpose**, because nothing needs them today: MQTT, Redis, Rust and Gazebo. The reasons are in [ARCHITECTURE.md](../ARCHITECTURE.md#decisions-and-why).

## Good to know

- **It is not a real-time system.** Commands usually arrive within a few milliseconds, and sometimes they do not. Control loops with hard deadlines belong into the controller of the machine.
- **The simulation is a model.** Contacts, friction and motors are simplified, and were never compared with a real machine. A plan that works there can fail in reality. The walking robots know flat floors only, and the humanoid cannot step sideways.
- **Each machine costs memory.** A connected simulated arm uses about 135 MB, a board about 20 MB, the API about 130 MB. On a computer with 2 GB, connect only the machines you need.
- **On a Mac, a program can start slowly the first time**, up to a second, because the system examines new programs.
- **On a Mac, the sandbox is weaker** than on Linux. An application cannot read your files, but it can read files of the system.
- **In a container, applications need an extra permission.** See [containers.md](containers.md#applications-inside-the-container).
- **After a restore on another computer**, stored secrets have to be entered again, and the computer has to join its fleet again.
- **Studio was tested in Chrome and in WebKit**, the engine of Safari, on a Mac. The Firefox of the test tool did not start on the Mac used here, so nothing is known about Firefox. It was never opened on a phone.
- **Not every URDF file can be imported.** Closed chains, joints that mimic others, and meshes that are not STL or OBJ are refused with a reason; see [simulation.md](simulation.md#your-own-robot-from-urdf).
- **`base.drive` and `base.turn` do not look for a way around.** They stop in front of what is in the way.

More limits stand in the guides: [safety](safety.md#what-it-cannot-do), [requests in words](ai.md#limits), [fleet](fleet.md#limits), [operating system](operating-system.md#limits).
