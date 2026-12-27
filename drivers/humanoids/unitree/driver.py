"""A Unitree G1 or Go2 as a device of YantraStack, through the maker's own Python library.

The robot's own controller keeps the balance and moves the legs. This driver only sends it speeds, and each of them is
valid for a moment only, so the robot stops when they stop coming. It never switches the robot into another state:
standing up, lying down and switching off the motors stay with the person who has the remote control.

Written after the maker's sources. It has never been tried on a robot.
"""

from __future__ import annotations

import math
import os
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

sys.path.append(os.environ["YANTRA_SDK"])  # at the end, so that everything else comes from the maker's environment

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

SILENT = 0.5  # seconds without a state after which a walking robot counts as lost
LASTS = 0.5  # seconds for which the G1 follows one command
BRAKE, TURN_BRAKE = 0.5, 1.0  # m/s^2 and rad/s^2, for slowing down in front of the target
TILT = 0.6  # rad from upright at which it counts as fallen
SMALLEST = 0.1  # m/s and rad/s; walking robots do not follow slower commands
G1_JOINTS = [*(f"{side}_{j}" for side in ("left", "right") for j in ("hip_pitch", "hip_roll", "hip_yaw", "knee", "ankle_pitch", "ankle_roll")), "waist_yaw", "waist_roll", "waist_pitch",
             *(f"{side}_{j}" for side in ("left", "right") for j in ("shoulder_pitch", "shoulder_roll", "shoulder_yaw", "elbow", "wrist_roll", "wrist_pitch", "wrist_yaw"))]
GO2_JOINTS = [f"{leg}_{j}" for leg in ("front_right", "front_left", "rear_right", "rear_left") for j in ("hip", "thigh", "calf")]
G1_STATES = {0: "without torque", 1: "damping, so it does not stand by itself", 2: "squatting", 3: "sitting", 4: "standing with locked joints"}
GO2_STATES = {2: "holding a pose", 4: "in a reserved mode", 5: "lying down", 6: "standing with locked joints", 7: "damping, so it does not stand by itself", 8: "getting up", 9: "in a reserved mode", 10: "sitting", 11: "jumping", 12: "jumping", 13: "jumping"}
CODES = {3102: "the command could not be sent", 3104: "it did not answer in time", 3203: "its firmware does not know this command", 4201: "it took too long", 4202: "its walking controller is not running"}


def close_to(goal: float, left: float, fastest: float, brake: float) -> float:
    """The speed to go on with when so much is left: slower towards the end, but never too slow for a robot that walks."""
    return math.copysign(max(SMALLEST, min(fastest, math.sqrt(2 * brake * max(0.0, left)))), goal)


class Unitree(Driver):
    """What both robots share: watching the state, and walking under supervision."""

    joints: list[str]
    pose_topic: str
    low: Any = None
    client: Any = None

    def descriptor(self) -> Json:
        c = self.config
        self.speed, self.turn_rate = float(c["max_speed"]["value"]), float(c["max_turn_rate"]["value"])
        calibrated = c.get("calibration", "").strip()
        return {
            "manufacturer": "Unitree", "model": c["model"], "hardware_revision": "not reported", "firmware_version": "not reported", "protocol": "unitree_sdk2 (DDS)", "simulated": False,
            "interfaces": self.interfaces, "frames": ["odom", "base", "imu"], "units": {"length": "m", "angle": "rad"}, "limits": {"speed": c["max_speed"], "turn_rate": c["max_turn_rate"]},
            "calibration": {"status": "calibrated" if calibrated else "uncalibrated", "revision": f"{calibrated} {c['model']} {self.speed} {self.turn_rate} {c['network']}" if calibrated else ""}}

    interfaces: list[str]

    # --- Connection ---

    def connect(self) -> Json | None:
        try:
            from unitree_sdk2py.core.channel import ChannelFactoryInitialize, ChannelSubscriber
        except ImportError as exc:
            raise DriverError("LIBRARY_MISSING", f"Unitree's library cannot be loaded: {exc}. Run setup.sh in the folder of this driver.") from None
        from unitree_sdk2py.idl.unitree_go.msg.dds_ import SportModeState_
        try:
            ChannelFactoryInitialize(self.config.get("domain_id", 0), self.config["network"])
        except Exception as exc:
            raise DriverError("NO_NETWORK", f"The network interface {self.config['network']} cannot be used: {exc}") from None
        self.newest: dict[str, tuple[float, Any]] = {}
        self.recent: deque[tuple[float, float, float]] = deque(maxlen=10)  # time, speed and turn rate of the last half second
        self.calling, self.open = threading.Lock(), True
        self.subscribers = {"pose": ChannelSubscriber(self.pose_topic, SportModeState_), "low": ChannelSubscriber("rt/lowstate", self.low_state())}
        for name, s in self.subscribers.items():
            s.Init()
            threading.Thread(target=self.listen, args=(name, s), name=name, daemon=True).start()
        self.client = self.make_client()
        self.client.SetTimeout(1.0)
        self.client.Init()
        deadline = time.monotonic() + 8
        while set(self.newest) != set(self.subscribers):
            if time.monotonic() > deadline:
                missing = [t for n, t in (("pose", self.pose_topic), ("low", "rt/lowstate")) if n not in self.newest]
                self.disconnect()
                raise DriverError("NOT_REACHABLE", f"The robot sends nothing on {' and '.join(missing)} through {self.config['network']}.")
            time.sleep(0.02)
        return None

    def listen(self, name: str, subscriber: Any) -> None:
        """The robot reports up to 500 times a second. Taking the newest one 20 times a second is enough here."""
        while self.open:
            began = time.monotonic()
            m = subscriber.Read(1.0)
            if m is not None:
                self.newest[name] = (time.monotonic(), m)
                if name == "pose":
                    self.recent.append((time.monotonic(), math.hypot(m.velocity[0], m.velocity[1]), m.yaw_speed))
            time.sleep(max(0.0, 0.05 - (time.monotonic() - began)))

    def disconnect(self) -> None:
        self.open = False
        self.subscribers: dict[str, Any] = {}

    def low_state(self) -> Any:
        raise NotImplementedError

    def make_client(self) -> Any:
        raise NotImplementedError

    def discover_capabilities(self) -> list[Json]:
        found = super().discover_capabilities()
        for c in found:
            if c["name"] == "base.follow_velocity":
                c["steering"]["params"]["speed"] |= {"min": -self.speed, "max": self.speed}
                c["steering"]["params"]["turn_rate"] |= {"min": -self.turn_rate, "max": self.turn_rate}
        return found

    # --- What it knows ---

    def age(self, name: str) -> float:
        return time.monotonic() - self.newest[name][0] if name in self.newest else math.inf

    def pose(self) -> tuple[float, float, float]:
        """Position and heading as the robot estimates them since it was switched on. The estimate drifts."""
        m = self.newest["pose"][1]
        w, x, y, z = m.imu_state.quaternion
        return m.position[0], m.position[1], math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))

    def tilt(self) -> float:
        _, x, y, _ = self.newest["pose"][1].imu_state.quaternion
        return math.acos(max(-1.0, min(1.0, 1 - 2 * (x * x + y * y))))

    def not_walking(self) -> str | None:
        """What the robot's own controller says against walking."""
        raise NotImplementedError

    def why_not(self) -> tuple[str, str] | None:
        if max(self.age("pose"), self.age("low")) > SILENT:
            return "NO_STATE", "The robot has stopped reporting its state."
        if self.tilt() > TILT:
            return "NOT_UPRIGHT", "The robot does not stand upright."
        if state := self.not_walking():
            return "NOT_READY", f"The robot is {state}. Bring it into its walking state with its remote control. YantraStack never does that."
        return None

    def get_status(self) -> Json:
        silent = max(self.age("pose"), self.age("low"))
        if silent > 2:
            return {"health": "fault", "connection": "lost", "message": "The robot does not report its state."}
        why = self.why_not()
        return {"health": "warning" if why else "ok", "connection": "ok", "message": why[1] if why else ""}

    def read_state(self, channels: list[str] | None = None) -> Json:
        m, low = self.newest["pose"][1], self.newest["low"][1]
        x, y, heading = self.pose()
        place = {"position": value([round(x, 4), round(y, 4)], "m", "odom"), "heading": value(round(heading, 4), "rad", "odom")}
        out: Json = {
            "base": {**place, "speed": value(round(math.hypot(m.velocity[0], m.velocity[1]), 3), "m/s"), "turn_rate": value(round(m.yaw_speed, 3), "rad/s")}, "odometry": place,
            "body": {"position": value([round(v, 4) for v in m.position], "m", "odom"), "orientation": value([round(v, 5) for v in m.imu_state.quaternion], "1", "odom"), "balanced": self.tilt() <= TILT},
            "joints": {n: value(round(low.motor_state[i].q, 4), "rad") for i, n in enumerate(self.joints)},
            "imu": {"angular_velocity": value([round(v, 4) for v in low.imu_state.gyroscope], "rad/s", "imu"), "acceleration": value([round(v, 3) for v in low.imu_state.accelerometer], "m/s^2", "imu")},
            "sensors": self.sensors(m, low)}
        return {"channels": {k: v for k, v in out.items() if not channels or k in channels}}

    def sensors(self, pose: Any, low: Any) -> Json:
        raise NotImplementedError

    def query(self, name: str, params: Json) -> Any:
        if name == "frames":
            body = self.read_state(["body"])["channels"]["body"]
            return {"odom": {"position": value([0, 0, 0], "m", "odom"), "orientation": value([1, 0, 0, 0], "1", "odom")}, "base": {"position": body["position"], "orientation": body["orientation"], "moves": True}}
        return super().query(name, params)

    # --- Walking ---

    def validate_command(self, capability: str, args: Json) -> Json:
        why = self.why_not()
        out: Json = refuse(*why) if why else {"valid": True, "issues": [], "basis": ""}
        amount, fastest = (args["distance"]["value"], self.speed) if "distance" in args else (args["angle"]["value"], self.turn_rate) if "angle" in args else (0.0, 1.0)
        return out | ({"duration_s": round(abs(amount) / (0.7 * fastest) + 1.5, 1)} if amount and not why else {})

    def command(self, speed: float, turn: float) -> int:
        """Ask the robot to walk like this for a moment. Returns the maker's code, 0 if it was accepted."""
        raise NotImplementedError

    def tell(self, speed: float, turn: float) -> None:
        with self.calling:
            code = self.command(max(-self.speed, min(self.speed, speed)), max(-self.turn_rate, min(self.turn_rate, turn)))
        if code == 3104:
            raise ConnectionLost("The robot does not answer to commands. It stops by itself after a moment.")
        if code:
            raise TaskFailed("REFUSED_BY_ROBOT", f"The robot refused to walk: {CODES.get(code, 'its code is')} ({code}).")

    def watch(self) -> None:
        if self.age("pose") > SILENT:
            raise ConnectionLost("The robot has stopped reporting its state. It stops by itself after a moment.")
        if self.tilt() > TILT:
            raise ControlLost("FELL_OVER", "The robot is no longer upright. Go and look at it.")

    def still(self) -> bool:
        """Judged by the average of the last half second, because a robot on legs sways."""
        now = [r for r in self.recent if time.monotonic() - r[0] < 0.6]
        return len(now) >= 6 and sum(r[1] for r in now) / len(now) < 0.06 and abs(sum(r[2] for r in now) / len(now)) < 0.1

    def halt(self) -> None:
        """Ask it to stand until its own estimate confirms it."""
        self.recent.clear()
        deadline = time.monotonic() + 2.8  # less than the time the runtime gives a driver to confirm that it has stopped
        while time.monotonic() < deadline:
            self.watch()
            try:
                self.tell(0.0, 0.0)
            except TaskFailed:
                pass  # it ends by itself then
            time.sleep(0.05)
            if self.still():
                return
        raise ControlLost("DID_NOT_STOP", "The robot did not stand still within 2.8 s of being told to. Use its remote control.")

    def ready(self) -> None:
        if why := self.why_not():
            raise TaskFailed(*why)

    def go(self, run: Execution, goal: float, done: Callable[[], float], step: Callable[[float], tuple[float, float]], close: float) -> float:
        """Walk until ``done`` says that the goal is reached. ``step`` turns what is left into a speed and a turn rate."""
        self.ready()
        began, first = time.monotonic(), True
        try:
            while (left := abs(goal) - done() * math.copysign(1, goal)) > close:
                run.check()
                self.watch()
                self.tell(*step(left))
                run.progress(max(0.0, min(0.99, 1 - left / abs(goal))), "Walking")
                if first and time.monotonic() - began > 4:
                    if abs(done()) < min(0.05, abs(goal) / 4):
                        raise TaskFailed("DID_NOT_MOVE", "The robot accepts the commands but does not walk. See what its remote control says about its state.")
                    first = False
                time.sleep(0.05)
        finally:
            self.halt()
        return done()

    @capability("base.drive", motion=True, exclusive=["motion"], params={"distance": {"type": "number", "unit": "m", "min": -3, "max": 3, "required": True, "help": "Negative goes backwards"}},
                description="Walk straight ahead. The robot does not look where it walks: the way has to be free.")
    def drive(self, run: Execution, distance: Json) -> Json:
        x0, y0, yaw0 = self.pose()

        def gone() -> float:
            x, y, _ = self.pose()
            return (x - x0) * math.cos(yaw0) + (y - y0) * math.sin(yaw0)

        def step(left: float) -> tuple[float, float]:
            return close_to(distance["value"], left, self.speed, BRAKE), max(-0.3, min(0.3, 1.5 * math.remainder(yaw0 - self.pose()[2], 2 * math.pi)))
        return {"distance": value(round(self.go(run, distance["value"], gone, step, 0.03), 3), "m")}

    @capability("base.turn", motion=True, exclusive=["motion"], params={"angle": {"type": "number", "unit": "rad", "min": -3.14, "max": 3.14, "required": True, "help": "Positive turns left"}}, description="Turn on the spot.")
    def turn(self, run: Execution, angle: Json) -> Json:
        last, turned = self.pose()[2], 0.0

        def gone() -> float:
            nonlocal last, turned
            now = self.pose()[2]
            turned, last = turned + math.remainder(now - last, 2 * math.pi), now
            return turned
        return {"angle": value(round(self.go(run, angle["value"], gone, lambda left: (0.0, close_to(angle["value"], left, self.turn_rate, TURN_BRAKE)), 0.05), 3), "rad")}

    @capability("base.follow_velocity", motion=True, exclusive=["motion"], params={"linger": {"type": "number", "unit": "s", "min": 0.5, "max": 60, "help": "How long to wait for more once the updates stop, 3 s unless given"}},
                steering={"speed": {"type": "number", "unit": "m/s", "required": True, "help": "Negative goes backwards"}, "turn_rate": {"type": "number", "unit": "rad/s", "required": True, "help": "Positive turns left"}},
                description="Walk at a speed and turn rate that the sender keeps updating. Stops when the updates stop. The robot does not look where it walks.")
    def follow_velocity(self, run: Execution, linger: Json | None = None) -> Json:
        patience, heard, walking = linger["value"] if linger else 3.0, time.monotonic(), False
        self.ready()
        try:
            while True:
                run.sleep(0.05)
                self.watch()
                wanted = run.wanted()
                if wanted is None:
                    if walking:
                        self.tell(0.0, 0.0)
                    if time.monotonic() - heard > patience:
                        break
                    run.progress(0.0, "Waiting for set-points")
                    continue
                heard, walking = time.monotonic(), True
                self.tell(wanted["speed"]["value"], wanted["turn_rate"]["value"])
                run.progress(0.0, "Following")
        finally:
            self.halt()
        return {"updates": run.updates}


class G1(Unitree):
    joints, pose_topic, interfaces = G1_JOINTS, "rt/odommodestate", ["Device", "HumanoidRobot", "IMU", "Sensor"]
    state: int | None = None
    ARMS = range(15, 29)

    def connect(self) -> Json | None:
        try:
            self.walks_in = {int(n) for n in self.config.get("walking_states", "500, 501, 801, 802").split(",")}
        except ValueError:
            raise DriverError("INVALID_CONFIG", "walking_states takes whole numbers with commas in between.") from None
        out = super().connect()
        self.ask_state()
        threading.Thread(target=self.follow_state, name="state", daemon=True).start()
        return out

    def low_state(self) -> Any:
        from unitree_sdk2py.idl.unitree_hg.msg.dds_ import LowState_
        return LowState_

    def make_client(self) -> Any:
        from unitree_sdk2py.g1.loco.g1_loco_client import LocoClient
        return LocoClient()

    def ask_state(self) -> None:
        with self.calling:
            code, state = self.client.GetFsmId()
        self.state = int(state) if code == 0 and state is not None else None

    def follow_state(self) -> None:
        while self.open:
            time.sleep(0.5)
            self.ask_state()

    def not_walking(self) -> str | None:
        if self.state is None:
            return "not answering questions about its state"
        return None if self.state in self.walks_in else G1_STATES.get(self.state, f"in state {self.state}, which is not a walking state for this driver")

    def sensors(self, pose: Any, low: Any) -> Json:
        return {"warmest_motor": value(max(max(low.motor_state[i].temperature) for i in range(len(self.joints))), "degC"), **({"controller_state": value(self.state, "1")} if self.state is not None else {})}

    def command(self, speed: float, turn: float) -> int:
        return int(self.client.SetVelocity(speed, 0.0, turn, LASTS))

    def arms_move(self) -> bool:
        return max(abs(self.newest["low"][1].motor_state[i].dq) for i in self.ARMS) > 0.3

    @capability("body.wave", motion=True, exclusive=["motion"], description="Wave a hand. The robot cannot interrupt this gesture, so cancelling waits for its end.")
    def wave(self, run: Execution) -> Json:
        self.ready()
        with self.calling:
            code = int(self.client.SetTaskId(0))  # what the maker calls WaveHand, whose own function hides the answer
        if code:
            raise TaskFailed("REFUSED_BY_ROBOT", f"The robot refused to wave: {CODES.get(code, 'its code is')} ({code}).")
        began, moved = time.monotonic(), 0.0
        while time.monotonic() - began < 20:
            self.watch()
            if self.arms_move():
                moved = time.monotonic()
            elif moved and time.monotonic() - moved > 1:
                run.check()
                return {"duration": value(round(moved - began, 1), "s")}
            elif not moved and time.monotonic() - began > 3:
                raise TaskFailed("DID_NOT_MOVE", "The robot accepted the gesture, but its arms did not move.")
            run.progress(0.0, "Waving")
            time.sleep(0.05)
        raise ControlLost("DID_NOT_STOP", "The arms were still moving after 20 s.")


class Go2(Unitree):
    joints, pose_topic, interfaces = GO2_JOINTS, "rt/sportmodestate", ["Device", "IMU", "Sensor"]

    def low_state(self) -> Any:
        from unitree_sdk2py.idl.unitree_go.msg.dds_ import LowState_
        return LowState_

    def make_client(self) -> Any:
        from unitree_sdk2py.go2.sport.sport_client import SportClient
        return SportClient()

    def not_walking(self) -> str | None:
        mode = int(self.newest["pose"][1].mode)
        return None if mode in (0, 1, 3) else GO2_STATES.get(mode, f"in mode {mode}, which this driver does not know")

    def sensors(self, pose: Any, low: Any) -> Json:
        return {"battery": value(int(low.bms_state.soc), "%"), "supply": value(round(low.power_v, 2), "V"), "body_height": value(round(pose.body_height, 3), "m"), "warmest_motor": value(max(int(low.motor_state[i].temperature) for i in range(12)), "degC")}

    def ready(self) -> None:
        super().ready()
        with self.calling:  # the maker advises it before the first step
            code = self.client.BalanceStand()
        if code:
            raise TaskFailed("REFUSED_BY_ROBOT", f"The robot refused to get ready: {CODES.get(code, 'its code is')} ({code}).")

    def command(self, speed: float, turn: float) -> int:
        return int(self.client.Move(speed, 0.0, turn) if speed or turn else self.client.StopMove())


if __name__ == "__main__":
    serve(lambda config: G1() if config["model"] == "G1" else Go2())
