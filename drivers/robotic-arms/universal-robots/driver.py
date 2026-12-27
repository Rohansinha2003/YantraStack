"""An arm of Universal Robots with PolyScope 5 as a device of YantraStack.

Every movement is one small program that this driver sends to the controller. The program first starts a watchdog in
the controller, and the loop that supervises the movement feeds it. If this program, the computer or the network
fails, the robot stops by itself after a tenth of a second, or after the time that was chosen as max_silence. The driver
never switches the robot on, never releases its brakes and never releases a protective stop: a person does that at the
control panel.

Written after the maker's documentation. It has never been tried on a robot.
"""

from __future__ import annotations

import hashlib
import math
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

from geometry import JOINTS, Arm, Place, between, fastest, from_vector, pointing_down, quaternion, to_vector
from rtde import Rtde, dashboard, run_program
from yantrastack.driver import (
    ConnectionLost,
    ControlLost,
    Driver,
    DriverError,
    Execution,
    Json,
    TaskFailed,
    capability,
    refuse,
    serve,
    value,
)

OUTPUTS = ("actual_q", "actual_qd", "actual_TCP_pose", "actual_TCP_speed", "actual_TCP_force", "tcp_offset", "payload", "joint_temperatures", "robot_mode",
           "safety_status", "speed_scaling", "runtime_state", "robot_status_bits", "output_int_register_24", "output_int_register_25", "output_int_register_26")
STARTED, ARRIVED, REFUSED = OUTPUTS[-3:]
FEEDING = "input_int_register_24"
HZ = 50.0
SILENT = 0.5  # seconds without news after which the robot counts as lost while it moves
ACCELERATION, BRAKING = 0.8, 2.0  # rad/s^2 of the joint that turns the most
HOME = (0.0, -math.pi / 2, -math.pi / 2, -math.pi / 2, math.pi / 2, 0.0)
LIMITS = ((-6.28, 6.28), (-6.28, 6.28), (-3.1, 3.1), (-6.28, 6.28), (-6.28, 6.28), (-6.28, 6.28))  # the elbow would fold into the upper arm
RUNNING = 7
MODES = {-1: "without contact to its controller", 0: "disconnected", 1: "waiting for its safety settings to be confirmed", 2: "starting", 3: "switched off", 4: "switched on, with its brakes engaged",
         5: "idle, with its brakes engaged", 6: "being pushed by hand", 8: "updating its firmware"}
STOPS = {3: ("PROTECTIVE_STOP", "The robot has made a protective stop, for example because it touched something. Look at it, and release the stop at its control panel."),
         4: ("SAFETY_RECOVERY", "The robot is outside its safety limits and in recovery mode. Move it back by hand at its control panel."),
         5: ("SAFEGUARD_STOP", "A safeguard has stopped the robot, for example a light curtain or a door."),
         6: ("EMERGENCY_STOP", "An emergency stop button of the system is pressed."), 7: ("EMERGENCY_STOP", "The emergency stop button of the robot is pressed."),
         8: ("SAFETY_FAULT", "The safety system of the robot reports a violation."), 9: ("SAFETY_FAULT", "The safety system of the robot reports a fault."),
         12: ("SAFEGUARD_STOP", "The safeguard for automatic operation has stopped the robot."), 13: ("SAFEGUARD_STOP", "The enabling switch has stopped the robot.")}
STOPPED, PLAYING, PAUSED = (0, 1), (2, 5), (3, 4)  # what the controller says about its program

Vec = tuple[float, ...]


@dataclass
class Path:
    start: list[float]
    goal: list[float]
    speed: float  # of the joint that turns the most, in rad/s
    duration: float
    tool: list[list[float]]
    target: list[float] | None  # where the tool should end up, if that was asked for


def read_places(text: str) -> dict[str, tuple[float, float, float]]:
    out = {}
    for entry in filter(None, (part.strip() for part in text.split(";"))):
        name, _, numbers = entry.partition("=")
        try:
            x, y, z = (float(n) for n in numbers.split(","))
        except ValueError:
            raise DriverError("INVALID_PLACES", f"Cannot read the place {entry!r}. Write name=x,y,z in metres.") from None
        out[name.strip()] = (x, y, z)
    return out


def number(v: float) -> str:
    """As URScript reads it."""
    return f"{v:.6f}"


class UniversalRobot(Driver):
    rtde: Rtde | None = None
    remote: bool | None = None
    moving = False

    def descriptor(self) -> Json:
        c = self.config
        self.arm = Arm(c["model"])
        self.low, self.high = tuple(c["workspace_min"]["value"]), tuple(c["workspace_max"]["value"])
        if any(a >= b for a, b in zip(self.low, self.high, strict=True)):
            raise DriverError("INVALID_CONFIG", "workspace_min has to lie below workspace_max in every direction.")
        self.speed, self.joint_speed = float(c["max_speed"]["value"]), float(c["max_joint_speed"]["value"]) if "max_joint_speed" in c else 0.5
        self.silence = float(c["max_silence"]["value"]) if "max_silence" in c else 0.1
        self.home = [float(v) for v in c["home"]["value"]] if "home" in c else list(HOME)
        self.places = read_places(c.get("places", ""))
        try:
            ports = [int(p) for p in c.get("ports", "30004,30002,29999").split(",")]
            self.at_rtde, self.at_programs, self.at_dashboard = ((c["address"], p) for p in ports)
        except ValueError:
            raise DriverError("INVALID_CONFIG", "ports takes three numbers: RTDE, programs, dashboard.") from None
        calibrated = c.get("calibration", "").strip()
        # Whoever changes a limit or points the driver at another robot has to commission it again
        settings = hashlib.sha256(repr([c["address"], c["model"], self.low, self.high, self.speed, self.joint_speed, self.silence, self.home]).encode()).hexdigest()[:8]
        return {
            "manufacturer": "Universal Robots", "model": c["model"], "hardware_revision": "not reported", "firmware_version": "not reported", "protocol": "RTDE 2 and URScript", "simulated": False,
            "frames": ["world", "tool"], "units": {"length": "m", "angle": "rad"},
            "limits": {"reach": value(self.arm.reach, "m"), "workspace": {"min": value(list(self.low), "m", "world"), "max": value(list(self.high), "m", "world")},
                       "tool_speed": value(self.speed, "m/s"), "joint_speed": value(self.joint_speed, "rad/s")},
            "calibration": {"status": "calibrated" if calibrated else "uncalibrated", "revision": f"{calibrated} {settings}" if calibrated else ""}}

    # --- Connection ---

    def connect(self) -> Json:
        self.disconnect()
        version, serial, remote = dashboard(self.at_dashboard, "PolyscopeVersion", "get serial number", "is in remote control")
        self.remote = {"true": True, "false": False}.get(remote.lower())
        self.rtde = r = Rtde(self.at_rtde, OUTPUTS, FEEDING, HZ, self.report_lost)
        major, minor, bugfix, build = r.version
        if major != 5 or minor < 6 or self.remote is None:
            self.disconnect()
            raise DriverError("UNSUPPORTED_CONTROLLER", f"This driver is for PolyScope 5.6 and later versions of PolyScope 5. The controller has {major}.{minor}.{bugfix}.")
        deadline = time.monotonic() + 3
        while not r.count:
            if time.monotonic() > deadline or r.closed:
                self.disconnect()
                raise DriverError("NOT_READY", "The controller has not reported the state of the robot within 3 s.")
            time.sleep(0.01)
        self.number = int(time.time()) % 1_000_000_000  # every program has its own, so that nothing left behind by an earlier one is mistaken for an answer
        self.seen: list[float] = []
        self.basis_id = ""
        self.path: tuple[str, str, Path] | None = None
        threading.Thread(target=self.watch_mode, args=(r,), name="mode", daemon=True).start()
        return {"firmware_version": f"{major}.{minor}.{bugfix}.{build}", "serial": serial if serial.isalnum() else None, "protocol": f"RTDE 2 and URScript, {version.split(' (')[0]}"}

    def watch_mode(self, connection: Rtde) -> None:
        """Whether the robot listens to other computers is not part of what it reports, so it has to be asked."""
        while self.rtde is connection and not connection.closed:
            time.sleep(1)
            try:
                self.remote = dashboard(self.at_dashboard, "is in remote control") == ["true"]
            except (DriverError, OSError):
                self.remote = None

    def disconnect(self) -> None:
        if self.rtde:
            self.rtde.close()
            self.rtde = None

    # --- What it knows ---

    def state(self) -> Json:
        if self.rtde is None or self.rtde.closed:
            raise ConnectionLost("There is no connection to the controller.")
        return self.rtde.state

    def fresh(self) -> Json:
        """The state while the arm moves. Old news is no news."""
        now = self.state()
        if self.rtde and time.monotonic() - self.rtde.heard > SILENT:
            raise ConnectionLost("The controller has stopped answering. Its own watchdog stops the movement.")
        return now

    @staticmethod
    def still(s: Json) -> bool:
        return max(abs(v) for v in s["actual_qd"]) < 0.01

    def why_not(self, s: Json) -> tuple[str, str] | None:
        """What keeps the robot from moving right now."""
        if s["safety_status"] in STOPS:
            return STOPS[s["safety_status"]]
        if s["safety_status"] not in (1, 2):
            return "SAFETY_UNKNOWN", f"The robot reports the safety status {s['safety_status']}, which this driver does not know."
        if s["robot_mode"] != RUNNING:
            return "NOT_READY", f"The robot is {MODES.get(s['robot_mode'], 'not running')}. Start it at its control panel. YantraStack never does that."
        if s["robot_status_bits"] & 4:
            return "GUIDED_BY_HAND", "Somebody is guiding the arm by hand."
        if not self.remote:
            return "LOCAL_CONTROL", "The robot is in local control. Switch it to remote control at its control panel."
        if s["runtime_state"] not in STOPPED:
            return "ROBOT_IN_USE", "The robot is running a program."
        off = math.dist(self.arm.frames(s["actual_q"], from_vector(s["tcp_offset"]))[-1][1], s["actual_TCP_pose"][:3])
        if off > 0.03:
            return "WRONG_MODEL", f"The tool is {off * 1000:.0f} mm from where it would be on a {self.config['model']}. Choose the model that stands there."
        return None

    def get_status(self) -> Json:
        r = self.rtde
        if r is None or r.closed or time.monotonic() - r.heard > 2:
            return {"health": "fault", "connection": "lost", "message": "The controller does not report its state."}
        s = r.state
        if s["safety_status"] in (6, 7, 8, 9):
            return {"health": "fault", "connection": "ok", "message": STOPS[s["safety_status"]][1]}
        why = self.why_not(s)
        if why and not (self.moving and why[0] == "ROBOT_IN_USE"):
            return {"health": "warning", "connection": "ok", "message": why[1]}
        return {"health": "ok", "connection": "ok", "message": "The robot is in reduced mode, so it moves more slowly." if s["safety_status"] == 2 else ""}

    def read_state(self, channels: list[str] | None = None) -> Json:
        s = self.state()
        place = from_vector(s["actual_TCP_pose"])
        force, speed = (math.hypot(*s[k][:3]) for k in ("actual_TCP_force", "actual_TCP_speed"))
        out: Json = {
            "joints": {n: value(round(q, 5), "rad", limits=list(limits)) for n, q, limits in zip(JOINTS, s["actual_q"], LIMITS, strict=True)},
            "joint_speeds": {n: value(round(v, 4), "rad/s") for n, v in zip(JOINTS, s["actual_qd"], strict=True)},
            "tool": self.described(place),
            "sensors": {"tool_force": value(round(force, 2), "N"), "tool_speed": value(round(speed, 4), "m/s"), "load": value(round(s["payload"], 3), "kg"), "speed_scaling": value(round(100 * s["speed_scaling"], 1), "%"),
                        **{f"temperature_{n}": value(round(t, 1), "degC") for n, t in zip(JOINTS, s["joint_temperatures"], strict=True)}}}
        if not channels or "poses" in channels:
            out["poses"] = {"frame": "world", "layout": "x y z in metres, then the quaternion w x y z", "bodies": self.poses(s)}
        return {"channels": {k: v for k, v in out.items() if not channels or k in channels}}

    @staticmethod
    def described(place: Place) -> Json:
        return {"position": value([round(v, 5) for v in place[1]], "m", "world"), "orientation": value([round(v, 5) for v in quaternion(place[0])], "1", "world")}

    def poses(self, s: Json) -> list[list[float]]:
        return [[round(v, 5) for v in (*p, *quaternion(r))] for r, p in self.arm.frames(s["actual_q"])[1:-1]]

    def query(self, name: str, params: Json) -> Any:
        if name == "frames":
            return {"world": {"position": value([0, 0, 0], "m", "world"), "orientation": value([1, 0, 0, 0], "1", "world")}, "tool": {**self.described(from_vector(self.state()["actual_TCP_pose"])), "moves": True}}
        if name == "locations":
            return {n: {"label": n.replace("_", " ").capitalize(), "position": value(list(p), "m", "world")} for n, p in self.places.items()}
        if name == "scene":
            return self.scene()
        return super().query(name, params)

    def scene(self) -> Json:
        """A drawing from the measurements in the maker's table. It is not the maker's model of the robot."""
        s = self.state()
        size = self.arm.thickness

        def rod(start: Vec, end: Vec, radius: float, colour: list[float]) -> Json:
            along = [b - a for a, b in zip(start, end, strict=True)]
            length = math.hypot(*along)
            x, y, z = (v / length for v in along)
            w = math.sqrt(max(0.0, (1 + z) / 2))
            turned = [w, -y / (2 * w), x / (2 * w), 0.0] if w > 1e-6 else [0.0, 1.0, 0.0, 0.0]
            return {"type": "capsule", "size": [round(radius, 4), round(length / 2, 4), 0], "position": [round((a + b) / 2, 5) for a, b in zip(start, end, strict=True)], "quaternion": [round(v, 5) for v in turned], "rgba": colour}
        light, dark = [0.80, 0.83, 0.87, 1], [0.27, 0.33, 0.42, 1]
        # The arm is bolted to the plane z = 0. What stands around it is not known here.
        bodies: list[Json] = [{"name": "mounting plane", "static": True, "position": [0, 0, 0], "quaternion": [1, 0, 0, 0],
                               "geoms": [{"type": "plane", "size": [1.5, 1.5, 0], "position": [0, 0, -0.001], "quaternion": [1, 0, 0, 0], "rgba": [0.9, 0.9, 0.9, 1]}]}]
        for i, (name, row) in enumerate(zip(JOINTS, self.poses(s), strict=True)):
            a, d = self.arm.a[i], self.arm.d[i]
            along = (-a, 0.0, 0.0) if a else (0.0, -d, 0.0) if i in (0, 3) else (0.0, d, 0.0) if i == 4 else (0.0, 0.0, -d)  # where the link before it ends, seen from this one
            geoms = [rod(along, (0.0, 0.0, 0.0), size * (0.80, 0.72, 0.64, 0.58, 0.54, 0.50)[i], light if i in (1, 2) else dark)]
            offset = s["tcp_offset"][:3]
            if i == 5 and math.hypot(*offset) > 0.01:
                geoms.append(rod((0.0, 0.0, 0.0), tuple(offset), 0.02, [0.55, 0.60, 0.67, 1]))
            bodies.append({"name": name, "static": False, "position": row[:3], "quaternion": row[3:], "geoms": geoms})
        return {"unit": "m", "frame": "world", "bodies": bodies, "moving": list(JOINTS), "cameras": [], "bounds": {"min": list(self.low), "max": list(self.high)}, "joints": list(JOINTS), "locations": self.query("locations", {})}

    # --- Looking at a movement before it is made ---

    def basis(self, q: Vec) -> str:
        """Stands for where the arm is. It changes once a joint has turned by more than half a degree."""
        if not self.seen or max(abs(a - b) for a, b in zip(self.seen, q, strict=True)) > 0.009:
            self.seen, self.basis_id = list(q), secrets.token_hex(8)
        return self.basis_id

    def validate_command(self, capability: str, args: Json) -> Json:
        s = self.state()
        if why := self.why_not(s):
            return refuse(*why)
        basis = self.basis(s["actual_q"])
        try:
            path = self.plan(capability, args, s)
        except TaskFailed as exc:
            return refuse(exc.code, exc.message) | {"basis": basis}
        self.path = (basis, repr((capability, args)), path)
        return {"valid": True, "issues": [], "basis": basis, "duration_s": round(path.duration, 2), "stages": ["Moving"], "tool_path": value(path.tool, "m", "world")}

    def plan(self, capability: str, args: Json, s: Json) -> Path:
        now = list(s["actual_q"])
        if capability == "arm.home":
            return self.look(now, self.home, s)
        if capability == "arm.move_joints":
            return self.look(now, [args[n]["value"] if n in args else q for n, q in zip(JOINTS, now, strict=True)], s)
        target = args["target"]["value"]
        self.inside(target, "The target")
        turned = from_vector(s["actual_TCP_pose"])[0]
        yaw = args["yaw"]["value"] if "yaw" in args else math.atan2(turned[1][0], turned[0][0])
        place = pointing_down(target, yaw)
        ways = []
        for q in self.arm.solutions(place, from_vector(s["tcp_offset"])):
            # The same place is reached with whole turns more or less: take what is closest to where each joint is
            q = [min((v + turn for turn in (-2 * math.pi, 0, 2 * math.pi) if low <= v + turn <= high), key=lambda w, n=n: abs(w - n), default=math.nan) for v, n, (low, high) in zip(q, now, LIMITS, strict=True)]
            if not any(math.isnan(v) for v in q):
                ways.append((max(abs(a - b) for a, b in zip(q, now, strict=True)), q))
        problem = TaskFailed("OUT_OF_REACH", "The arm cannot reach the target with its tool pointing down.")
        for _, q in sorted(ways):
            try:
                path = self.look(now, q, s)
            except TaskFailed as exc:
                problem = exc
                continue
            path.target = to_vector(place)
            return path
        raise problem

    def inside(self, p: Any, what: str) -> None:
        if any(v < a - 1e-6 or v > b + 1e-6 for v, a, b in zip(p, self.low, self.high, strict=True)):
            raise TaskFailed("OUTSIDE_WORKSPACE", f"{what} lies outside the workspace that was set for this robot.")

    def look(self, now: list[float], goal: list[float], s: Json) -> Path:
        """Follow the movement with the nominal measurements. What stands around the robot is not known here: the workspace has to be free."""
        for name, q, (low, high) in zip(JOINTS, goal, LIMITS, strict=True):
            if not low <= q <= high:
                raise TaskFailed("JOINT_LIMIT", f"{name} cannot turn to {q:.2f} rad.")
        tool = from_vector(s["tcp_offset"])
        steps = [self.arm.frames(q, tool) for q in between(now, goal)]
        for f in steps:
            points = [frame[1] for frame in f]
            self.inside(points[7], "The way of the tool")
            if min(p[2] for p in points[2:7]) < self.low[2] - 1e-6:
                raise TaskFailed("OUTSIDE_WORKSPACE", "On the way the elbow or the wrist would sink below the workspace.")
            if self.arm.touches_itself(f):
                raise TaskFailed("COLLISION", "On the way the wrist or the tool would come too close to the arm itself.")
        turned = max(abs(a - b) for a, b in zip(now, goal, strict=True))
        farthest = fastest(steps, turned / (len(steps) - 1))
        speed = min(self.joint_speed, self.speed / farthest) if farthest > 0 else self.joint_speed
        duration = turned / speed + speed / ACCELERATION if turned > speed ** 2 / ACCELERATION else 2 * math.sqrt(turned / ACCELERATION)
        every = max(1, len(steps) // 40)
        return Path(now, goal, speed, duration, [[round(v, 4) for v in f[7][1]] for f in [*steps[:-1:every], steps[-1]]], None)

    # --- Moving ---

    def program(self, path: Path) -> str:
        """The movement as the controller carries it out. The robot works out with its own calibrated measurements how to reach
        the target, checks it against its safety settings, and refuses if that differs from what was looked at here."""
        n, near = self.number, "[" + ", ".join(map(number, path.goal)) + "]"
        lines = [f"def yantra_{n}():", f'  rtde_set_watchdog("{FEEDING}", {number(1 / self.silence)}, "stop")', f"  near = {near}", "  goal = near", "  good = True"]
        if path.target:
            target = "p[" + ", ".join(map(number, path.target)) + "]"
            lines += [f"  good = get_inverse_kin_has_solution({target}, near)", "  if good:", f"    goal = get_inverse_kin({target}, near)", "    i = 0", "    while i < 6:",
                      "      if norm(goal[i] - near[i]) > 0.1:", "        good = False", "      end", "      i = i + 1", "    end", "  end"]
        lines += ["  if good:", "    good = is_within_safety_limits(goal)", "  end", f"  write_output_integer_register(24, {n})", "  if good:",
                  f"    movej(goal, a={number(ACCELERATION)}, v={number(path.speed)})", f"    write_output_integer_register(25, {n})", "  else:", f"    write_output_integer_register(26, {n})", "  end", "end", ""]
        return "\n".join(lines)

    def feed(self) -> None:
        try:
            if self.rtde:
                self.rtde.feed()
        except OSError:
            raise ConnectionLost("The connection to the controller broke. Its own watchdog stops the movement.") from None

    def halt(self) -> None:
        """Brake, and come back once the arm is seen to stand still. The watchdog is no longer fed, so the robot also stops if this program cannot be sent."""
        line = None
        try:
            line = run_program(self.at_programs, f"def yantra_stop():\n  stopj({number(BRAKING)})\nend\n")
        except DriverError:
            pass
        deadline, quiet, last = time.monotonic() + 2.5, 0, -1
        try:
            while time.monotonic() < deadline:
                s = self.fresh()
                if self.rtde and self.rtde.count != last:
                    last = self.rtde.count
                    quiet = quiet + 1 if self.still(s) and s["runtime_state"] in STOPPED else 0
                    if quiet >= 3:
                        return
                time.sleep(0.005)
        finally:
            if line:
                line.close()
        raise ControlLost("DID_NOT_STOP", "The arm did not come to a stop within 2.5 s of being told to. Use its emergency stop.")

    def end_program(self) -> None:
        """After a stop by the safety system the program must not go on once somebody releases it."""
        try:
            dashboard(self.at_dashboard, "stop")
        except (DriverError, OSError):
            pass

    def move(self, run: Execution) -> Json:
        whole = 0.0  # how far the joint with the longest way has to turn, for the progress
        self.moving = True
        try:
            while True:
                s = self.fresh()
                if why := self.why_not(s):
                    raise TaskFailed(*why)
                path = self.planned(run, s)
                whole = whole or max(abs(a - b) for a, b in zip(path.start, path.goal, strict=True)) or 1.0
                self.number += 1
                if self.carry_out(run, path, whole):
                    break
                while not run.running.is_set():  # it stands still; afterwards the rest of the way is planned anew
                    run.progress(self.done(self.fresh(), path, whole), "Paused")
                    run.sleep(0.05)
        finally:
            self.moving = False
        s = self.fresh()
        at = from_vector(s["actual_TCP_pose"])
        out = {"position": self.described(at)["position"], "joints": {n: value(round(q, 5), "rad") for n, q in zip(JOINTS, s["actual_q"], strict=True)}}
        if path.target:
            out["error"] = value(round(math.dist(at[1], path.target[:3]), 5), "m")
        return out

    @staticmethod
    def done(s: Json, path: Path, whole: float) -> float:
        return max(0.0, min(1.0, 1 - max(abs(a - b) for a, b in zip(s["actual_q"], path.goal, strict=True)) / whole))

    def planned(self, run: Execution, s: Json) -> Path:
        """The path that was approved if the arm is still where it was, and a new one after a pause."""
        basis = self.basis(s["actual_q"])
        if run.basis and run.basis != basis:
            raise TaskFailed("STALE_PLAN", "The arm has moved since this task was planned. Plan it again.")
        run.basis = ""
        saved, self.path = self.path, None
        if saved and saved[:2] == (basis, repr((run.capability, run.args))):
            return saved[2]
        return self.plan(run.capability, run.args, s)

    def carry_out(self, run: Execution, path: Path, whole: float) -> bool:
        """Send the program, feed the robot's watchdog and watch until the arm stands still. False if it was paused."""
        n = self.number
        run.check()
        run.progress(0.0, "Starting")
        self.feed()
        line = run_program(self.at_programs, self.program(path))
        sent, started = time.monotonic(), False
        try:
            while True:
                self.feed()
                s = self.fresh()
                if s["safety_status"] not in (1, 2) or s["robot_mode"] != RUNNING:
                    self.end_program()
                    raise ControlLost(*(STOPS.get(s["safety_status"]) or ("ROBOT_STOPPED", f"The robot is {MODES.get(s['robot_mode'], 'not running')}.")))
                if s[ARRIVED] == n and self.still(s):
                    return True
                if s[REFUSED] == n:
                    raise TaskFailed("OUTSIDE_SAFETY_LIMITS", "The robot refused the movement: its own safety settings do not allow the target, or it would reach it in another way than the one that was checked.")
                if run.cancelled.is_set() or not run.running.is_set():
                    run.progress(self.done(s, path, whole), "Stopping")
                    self.halt()
                    run.check()
                    return False
                started = started or s[STARTED] == n
                if started and s["runtime_state"] in STOPPED and s[ARRIVED] != n:
                    self.halt()
                    raise TaskFailed("PROGRAM_STOPPED", f"The movement ended early: somebody stopped it at the control panel, or the robot heard nothing from this computer for {self.silence:g} s.")
                if not started and time.monotonic() - sent > 3:
                    self.halt()
                    raise TaskFailed("NOT_STARTED", "The robot did not start the movement. Its control panel says why.")
                run.progress(self.done(s, path, whole), "Paused at the robot" if s["runtime_state"] in PAUSED else "Moving" if started else "Starting")
                time.sleep(1 / HZ)
        finally:
            line.close()

    @capability("arm.home", motion=True, exclusive=["motion"], pausable=True, description="Return to the rest position that was set for this robot.")
    def go_home(self, run: Execution) -> Json:
        return self.move(run)

    @capability("arm.move_joints", motion=True, exclusive=["motion"], pausable=True, params={n: {"type": "number", "unit": "rad", "min": low, "max": high} for n, (low, high) in zip(JOINTS, LIMITS, strict=True)},
                description="Move single joints. Joints that are left out stay where they are.")
    def move_joints(self, run: Execution, **args: Any) -> Json:
        return self.move(run)

    @capability("arm.move_to", motion=True, exclusive=["motion"], pausable=True, params={
        "target": {"type": "vector3", "unit": "m", "frame": "world", "required": True}, "yaw": {"type": "number", "unit": "rad", "min": -3.15, "max": 3.15, "help": "Direction of the x axis of the tool"}},
        description="Move the tool to a position, pointing down.")
    def move_to(self, run: Execution, **args: Any) -> Json:
        return self.move(run)


if __name__ == "__main__":
    serve(UniversalRobot())
