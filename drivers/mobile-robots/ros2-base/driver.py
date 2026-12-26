"""A mobile robot that already runs ROS 2, as a device of YantraStack.

It reads the standard topics (odom, scan, imu, battery_state, map, TF) and moves the robot through Nav2 and
cmd_vel. What the robot does not offer does not appear. The robot itself has to stop when cmd_vel stops: that
is the watchdog for the case that this program or the network fails, and it is checked during commissioning.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import os
import sys
import threading
import time
from typing import Any

sys.path.append(os.environ["YANTRA_SDK"])  # at the end, so that everything else comes from ROS

from yantrastack.driver import (
    Cancelled,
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

STALE = 1.0  # seconds without odometry after which the robot counts as lost while it moves
BRAKE = 0.4  # m/s^2 that it can surely brake with, to stop in front of what the scanner sees
MARGIN = 0.08  # metres to keep free
SUCCEEDED, CANCELED = 4, 5  # action_msgs/GoalStatus
OCCUPIED = 65  # per cent, as Nav2 and map_saver see it


def yaw_of(q: Any) -> float:
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def upright(heading: float) -> list[float]:
    return [round(math.cos(heading / 2), 6), 0.0, 0.0, round(math.sin(heading / 2), 6)]


def read_places(text: str) -> dict[str, tuple[float, float, float]]:
    out = {}
    for entry in filter(None, (part.strip() for part in text.split(";"))):
        name, _, numbers = entry.partition("=")
        try:
            x, y, heading = (float(n) for n in numbers.split(","))
        except ValueError:
            raise DriverError("INVALID_PLACES", f"Cannot read the place {entry!r}. Write name=x,y,heading in metres and radians.") from None
        out[name.strip()] = (x, y, heading)
    return out


class Base(Driver):
    def descriptor(self) -> Json:
        c = self.config
        self.places = read_places(c.get("places", ""))
        self.speed, self.turn, self.radius = (float(c[k]["value"]) for k in ("max_speed", "max_turn_rate", "radius"))
        self.map_frame = c.get("map_frame", "map")
        calibrated = c.get("calibration", "").strip()
        # Whoever changes a limit or points the driver at another robot has to commission it again
        settings = hashlib.sha256(repr([self.speed, self.turn, self.radius, *(c.get(k) for k in ("namespace", "domain_id", "network", "map_frame", "stamped"))]).encode()).hexdigest()[:8]
        return {
            "manufacturer": c.get("manufacturer", "not given"), "model": c.get("model", "ROS 2 mobile robot"), "hardware_revision": "not reported", "firmware_version": "not reported",
            "protocol": "ROS 2", "simulated": False, "frames": ["world", "map", "base"], "units": {"length": "m", "angle": "rad"},
            "limits": {"speed": c["max_speed"], "turn_rate": c["max_turn_rate"], "radius": c["radius"]},
            "calibration": {"status": "calibrated" if calibrated else "uncalibrated", "revision": f"{calibrated} {settings}" if calibrated else ""}}

    # --- Connection ---

    def connect(self) -> Json:
        os.environ["ROS_DOMAIN_ID"] = str(self.config.get("domain_id", 0))
        if self.config.get("network") == "subnet":
            os.environ["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "SUBNET"
            os.environ.pop("FASTRTPS_DEFAULT_PROFILES_FILE", None)
        else:
            os.environ.setdefault("ROS_AUTOMATIC_DISCOVERY_RANGE", "LOCALHOST")
        import rclpy
        import tf2_ros
        from geometry_msgs.msg import Twist, TwistStamped
        from nav2_msgs.action import ComputePathToPose, NavigateToPose
        from nav_msgs.msg import OccupancyGrid, Odometry
        from rclpy.action import ActionClient
        from rclpy.executors import MultiThreadedExecutor
        from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
        from rclpy.signals import SignalHandlerOptions
        from sensor_msgs.msg import BatteryState, Imu, LaserScan
        self.ros, self.newest = rclpy, {}
        rclpy.init(args=["--ros-args", "--disable-external-lib-logs"], signal_handler_options=SignalHandlerOptions.NO)
        self.node = node = rclpy.create_node("yantra_base", namespace=self.config.get("namespace", ""))
        self.tf = tf2_ros.Buffer()
        self.listener = tf2_ros.TransformListener(self.tf, node)
        for kind, topic in ((Odometry, "odom"), (LaserScan, "scan"), (Imu, "imu"), (BatteryState, "battery_state")):
            node.create_subscription(kind, topic, lambda m, t=topic: self.newest.__setitem__(t, (time.monotonic(), m)), qos_profile_sensor_data)
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        node.create_subscription(OccupancyGrid, "map", lambda m: self.newest.__setitem__("map", (time.monotonic(), m)), latched)
        self.Goal, self.Path = NavigateToPose.Goal, ComputePathToPose.Goal
        self.navigation = ActionClient(node, NavigateToPose, "navigate_to_pose")
        self.planner = ActionClient(node, ComputePathToPose, "compute_path_to_pose")
        self.stamped = self.config.get("stamped", True)
        self.Velocity = TwistStamped if self.stamped else Twist
        self.velocity = node.create_publisher(self.Velocity, "cmd_vel", 1)
        executor = MultiThreadedExecutor(3)
        executor.add_node(node)
        self.executor = executor
        threading.Thread(target=executor.spin, name="ros", daemon=True).start()

        def within(seconds: float, ready: Any) -> bool:
            deadline = time.monotonic() + seconds
            while not ready():
                if time.monotonic() > deadline:
                    return False
                time.sleep(0.02)
            return True
        where = f"on the topic {node.resolve_topic_name('odom')} in the ROS domain {os.environ['ROS_DOMAIN_ID']}"
        if not within(15, lambda: "odom" in self.newest):
            raise DriverError("NO_ODOMETRY", f"Nobody publishes odometry {where}.")
        odometry = self.newest["odom"][1]
        self.base_frame = odometry.child_frame_id
        if not self.base_frame or not odometry.header.frame_id:
            raise DriverError("INVALID_ODOMETRY", "The odometry does not name its frames (header.frame_id and child_frame_id).")
        # The rest is optional. It is looked for once, so that what the device can do stays the same while it is connected
        self.mapped = within(3, lambda: "map" in self.newest and self.place() is not None)
        if self.mapped and "map" in self.newest:
            turned = yaw_of(self.newest["map"][1].info.origin.orientation)
            if abs(turned) > 1e-3:
                raise DriverError("UNSUPPORTED_MAP", "The map is turned against its own frame. Only maps without a rotation are supported.")
        self.can_navigate = self.mapped and self.navigation.wait_for_server(timeout_sec=3)
        within(1, lambda: {"scan", "imu", "battery_state"} <= set(self.newest))
        self.has = {name: topic in self.newest for name, topic in (("LiDAR", "scan"), ("IMU", "imu"), ("Battery", "battery_state"))}
        if self.has["Battery"] and self.charge() is None:
            self.has["Battery"] = False
        frames = ["world", "map", "base", *(["lidar"] if self.has["LiDAR"] else []), *(["imu"] if self.has["IMU"] else [])] if self.mapped else ["odom", "base"]
        kinds = ["Device", *(["MobileBase"] if self.mapped and self.can_navigate else []), *(k for k, there in self.has.items() if there), "Sensor"]
        return {"interfaces": kinds, "frames": frames, "protocol": f"ROS 2 {os.environ.get('ROS_DISTRO', '')} ({os.environ.get('RMW_IMPLEMENTATION') or 'default middleware'})".replace("  ", " ")}

    def disconnect(self) -> None:
        if hasattr(self, "node"):
            self.executor.shutdown(1)
            self.node.destroy_node()
            self.ros.try_shutdown()
            del self.node

    def discover_capabilities(self) -> list[Json]:
        found = [c for c in super().discover_capabilities() if c["name"] != "base.navigate_to" or self.can_navigate]
        for c in found:
            if c["name"] == "base.follow_velocity":
                c["steering"]["params"]["speed"] |= {"min": -self.speed, "max": self.speed}
                c["steering"]["params"]["turn_rate"] |= {"min": -self.turn, "max": self.turn}
        return found

    # --- What it knows ---

    def age(self, topic: str) -> float:
        return time.monotonic() - self.newest[topic][0] if topic in self.newest else math.inf

    def place(self) -> tuple[float, float, float] | None:
        """Where the robot is on the map. None if its localization has not kept up with the odometry."""
        import tf2_ros
        try:
            t = self.tf.lookup_transform(self.map_frame, self.base_frame, self.ros.time.Time())
        except tf2_ros.TransformException:
            return None
        now, then = self.newest["odom"][1].header.stamp, t.header.stamp
        if (now.sec - then.sec) + (now.nanosec - then.nanosec) / 1e9 > STALE:
            return None
        return t.transform.translation.x, t.transform.translation.y, yaw_of(t.transform.rotation)

    def charge(self) -> float | None:
        """In per cent. The message is defined from 0 to 1; what lies outside is not guessed."""
        share = self.newest["battery_state"][1].percentage
        return share * 100 if 0 <= share <= 1 else None

    def get_status(self) -> Json:
        silent = self.age("odom")
        if silent > 2 * STALE:
            return {"health": "fault", "connection": "lost", "message": f"No odometry for {silent:.0f} s."}
        problems = []
        if self.mapped and self.place() is None:
            problems.append("The robot does not know where it is on the map.")
        if self.has["LiDAR"] and self.age("scan") > 2 * STALE:
            problems.append("The laser scanner is silent.")
        if self.has["Battery"] and (charge := self.charge()) is not None and charge < 15:
            problems.append(f"The battery is at {charge:.0f} %.")
        return {"health": "warning" if problems else "ok", "connection": "ok", "message": " ".join(problems)}

    def read_state(self, channels: list[str] | None = None) -> Json:
        odometry = self.newest["odom"][1]
        pose, twist = odometry.pose.pose, odometry.twist.twist
        rolled = [round(pose.position.x, 4), round(pose.position.y, 4)], round(yaw_of(pose.orientation), 4)
        speed = {"speed": value(round(twist.linear.x, 3), "m/s"), "turn_rate": value(round(twist.angular.z, 3), "rad/s")}
        sensors: Json = {"speed": speed["speed"]}
        out: Json = {"odometry": {"position": value(rolled[0], "m", "odom"), "heading": value(rolled[1], "rad", "odom")}}
        if not self.mapped:
            out["base"] = out["odometry"] | speed
        elif here := self.place():
            out["base"] = {"position": value([round(here[0], 4), round(here[1], 4)], "m", "map"), "heading": value(round(here[2], 4), "rad", "map"), **speed}
        else:
            out["base"] = {"available": False}
        if self.has["LiDAR"]:
            out["lidar"] = self.lidar() if self.age("scan") < STALE else {"available": False}
        if self.has["IMU"]:
            m = self.newest["imu"][1]
            out["imu"] = {k: value([round(getattr(v, a), 4) for a in "xyz"], unit, "imu") for k, v, unit in (("angular_velocity", m.angular_velocity, "rad/s"), ("acceleration", m.linear_acceleration, "m/s^2"))}
        if self.has["Battery"] and (charge := self.charge()) is not None:
            m = self.newest["battery_state"][1]
            sensors["battery"] = value(round(charge, 1), "%")
            out["battery"] = {"charge": sensors["battery"], "charging": m.power_supply_status == m.POWER_SUPPLY_STATUS_CHARGING,
                              **({"voltage": value(round(m.voltage, 2), "V")} if math.isfinite(m.voltage) else {})}
        out["sensors"] = sensors
        return {"channels": {k: v for k, v in out.items() if not channels or k in channels}}

    def lidar(self) -> Json:
        """Counterclockwise. No echo is None, and something closer than the scanner can measure lies at its shortest distance."""
        m = self.newest["scan"][1]
        ranges = [round(r, 3) if m.range_min <= r <= m.range_max else round(m.range_min, 3) if r < m.range_min else None for r in m.ranges]
        first, step = m.angle_min, m.angle_increment
        if step < 0:
            ranges.reverse()
            first, step = first + step * (len(ranges) - 1), -step
        return {"ranges": value(ranges, "m", "lidar"), "first_angle": value(round(first, 5), "rad"), "step": value(round(step, 6), "rad"), "range_max": value(round(m.range_max, 3), "m")}

    def mounted(self, topic: str) -> tuple[list[float], list[float]] | None:
        """Where a sensor sits on the robot: position, and orientation as w x y z."""
        import tf2_ros
        try:
            t = self.tf.lookup_transform(self.base_frame, self.newest[topic][1].header.frame_id, self.ros.time.Time()).transform
        except tf2_ros.TransformException:
            return None
        return [t.translation.x, t.translation.y, t.translation.z], [t.rotation.w, t.rotation.x, t.rotation.y, t.rotation.z]

    def query(self, name: str, params: Json) -> Any:
        if name == "frames":
            still = {"position": value([0, 0, 0], "m", "world"), "orientation": value([1, 0, 0, 0], "1", "world")}
            here = self.place() if self.mapped else None
            out = {"world": still, "map": still} if self.mapped else {}
            if here:
                out["base"] = {"position": value([round(here[0], 4), round(here[1], 4), 0], "m", "world"), "orientation": value(upright(here[2]), "1", "world"), "moves": True}
            for frame, topic, there in (("lidar", "scan", self.has["LiDAR"]), ("imu", "imu", self.has["IMU"])):
                if there and (at := self.mounted(topic)):
                    out[frame] = {"position": value([round(v, 4) for v in at[0]], "m", "base"), "orientation": value([round(v, 6) for v in at[1]], "1", "base"), "moves": True}
            return out
        if name == "locations":
            return {n: {"label": n.replace("_", " ").capitalize(), "position": value([x, y, 0], "m", "world"), "heading": value(h, "rad", "map")} for n, (x, y, h) in self.places.items()}
        if name == "map":
            if "map" not in self.newest:
                raise DriverError("NO_MAP", "The robot has not published a map.")
            m = self.newest["map"][1]
            info, cells = m.info, ["1" if c >= OCCUPIED else "?" if c < 0 else "0" for c in m.data]
            return {"resolution": value(round(info.resolution, 5), "m"), "origin": value([info.origin.position.x, info.origin.position.y], "m", "map"), "width": info.width, "height": info.height,
                    "layout": "rows from south to north, 1 is occupied, ? is unknown", "rows": ["".join(cells[i:i + info.width]) for i in range(0, len(cells), info.width)]}
        return super().query(name, params)

    # --- Motion ---

    def target(self, args: Json) -> tuple[float, float, float | None]:
        heading = args["heading"]["value"] if "heading" in args else None
        if "destination" in args:
            if args["destination"] not in self.places:
                raise TaskFailed("UNKNOWN_LOCATION", f"There is no place called {args['destination']}. " + (f"There are: {', '.join(self.places)}." if self.places else "Name places in the settings of this device."))
            x, y, h = self.places[args["destination"]]
            return x, y, h if heading is None else heading
        return (*args["position"]["value"], heading)

    def pose(self, x: float, y: float, heading: float) -> Any:
        from geometry_msgs.msg import PoseStamped
        out = PoseStamped()
        out.header.frame_id, out.header.stamp = self.map_frame, self.node.get_clock().now().to_msg()
        out.pose.position.x, out.pose.position.y = float(x), float(y)
        out.pose.orientation.w, out.pose.orientation.z = math.cos(heading / 2), math.sin(heading / 2)
        return out

    @staticmethod
    def answer(future: Any, seconds: float, who: str) -> Any:
        done = threading.Event()
        future.add_done_callback(lambda _: done.set())
        if not done.wait(seconds):
            raise TaskFailed("NO_ANSWER", f"{who} did not answer within {seconds:g} s.")
        return future.result()

    def validate_command(self, capability: str, args: Json) -> Json:
        if self.age("odom") > STALE:
            return refuse("NO_ODOMETRY", "The robot has stopped sending its odometry.")
        if capability != "base.navigate_to":
            return {"valid": True, "issues": [], "basis": ""}
        here = self.place()
        if here is None:
            return refuse("NOT_LOCALIZED", "The robot does not know where it is on the map.")
        try:
            x, y, heading = self.target(args)
        except TaskFailed as exc:
            return refuse(exc.code, exc.message)
        m = self.newest["map"][1]
        column, row = (math.floor((v - o) / m.info.resolution) for v, o in ((x, m.info.origin.position.x), (y, m.info.origin.position.y)))
        if not (0 <= column < m.info.width and 0 <= row < m.info.height):
            return refuse("OUT_OF_WORKSPACE", "The target lies outside the map.")
        if not 0 <= m.data[row * m.info.width + column] < OCCUPIED:
            return refuse("NO_PATH", "The target lies in an obstacle, or where the map knows nothing.")
        out: Json = {"valid": True, "issues": [], "basis": ""}
        if self.planner.server_is_ready():
            goal = self.Path(goal=self.pose(x, y, here[2] if heading is None else heading))
            try:
                handle = self.answer(self.planner.send_goal_async(goal), 3, "Nav2's planner")
                found = self.answer(handle.get_result_async(), 5, "Nav2's planner") if handle.accepted else None
            except TaskFailed as exc:
                return refuse(exc.code, exc.message)
            points = [(p.pose.position.x, p.pose.position.y) for p in found.result.path.poses] if found and found.status == SUCCEEDED else []
            if not points:
                return refuse("NO_PATH", "Nav2 finds no way to the target.")
            length = sum(math.dist(a, b) for a, b in itertools.pairwise(points))
            every = max(1, len(points) // 60)
            out |= {"distance": value(round(length, 3), "m"), "duration_s": round(length / (0.7 * self.speed) + 4, 1), "tool_path": value([[round(a, 3), round(b, 3), 0.02] for a, b in [*points[:-1:every], points[-1]]], "m", "world")}
        return out

    def alive(self) -> None:
        if self.age("odom") > STALE:
            raise ConnectionLost("The robot has stopped sending its odometry.")

    def still(self) -> bool:
        twist = self.newest["odom"][1].twist.twist
        return self.age("odom") < 0.5 and math.hypot(twist.linear.x, twist.linear.y) < 0.02 and abs(twist.angular.z) < 0.05

    def send(self, speed: float, turn: float) -> None:
        out = self.Velocity()
        twist = out.twist if self.stamped else out
        if self.stamped:
            out.header.stamp, out.header.frame_id = self.node.get_clock().now().to_msg(), self.base_frame
        twist.linear.x, twist.angular.z = float(speed), float(turn)
        self.velocity.publish(out)

    def halt(self) -> None:
        """Command a standstill until the odometry confirms it."""
        for i in range(50):
            self.send(0.0, 0.0)
            time.sleep(0.05)
            if i >= 3 and self.still():
                return
        raise ControlLost("DID_NOT_STOP", "The robot did not stop within 2.5 s of being told to. Use its emergency stop.")

    def confirm_stop(self) -> None:
        """Nav2 has ended a drive early. Only a robot that is seen to stand still is in a known state."""
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            if self.still():
                return
            time.sleep(0.02)
        self.alive()
        raise ControlLost("DID_NOT_STOP", "The robot did not stop within 2.5 s of being told to. Use its emergency stop.")

    def room(self, direction: float) -> float:
        """How far it can go straight ahead, or back, before it touches what the scanner sees."""
        if not self.has["LiDAR"]:
            return math.inf
        at, scan = self.mounted("scan"), self.lidar()
        if self.age("scan") > 0.5 or at is None:
            return 0.0  # blind
        (x0, y0, _), (w, _, _, z) = at
        turned, first, step = 2 * math.atan2(z, w), scan["first_angle"]["value"], scan["step"]["value"]
        free = math.inf
        for i, r in enumerate(scan["ranges"]["value"]):
            if r is not None:
                a = turned + first + i * step
                x, y = x0 + r * math.cos(a), y0 + r * math.sin(a)
                if x * direction > 0 and abs(y) < self.radius and math.hypot(x, y) > 0.8 * self.radius:  # closer points belong to the robot itself
                    free = min(free, x * direction - self.radius)
        return free - MARGIN

    @capability("base.follow_velocity", motion=True, exclusive=["motion"], params={"linger": {"type": "number", "unit": "s", "min": 0.5, "max": 60, "help": "How long to wait for more once the updates stop, 3 s unless given"}},
                steering={"speed": {"type": "number", "unit": "m/s", "required": True, "help": "Negative goes backwards"}, "turn_rate": {"type": "number", "unit": "rad/s", "required": True, "help": "Positive turns left"}},
                description="Drive at a speed and turn rate that the sender keeps updating. Stops when the updates stop, and in front of what the laser scanner sees.")
    def follow_velocity(self, run: Execution, linger: Json | None = None) -> Json:
        patience, heard = linger["value"] if linger else 3.0, time.monotonic()
        try:
            while True:
                run.sleep(0.05)
                self.alive()
                wanted = run.wanted()
                if wanted is None:
                    self.send(0.0, 0.0)
                    if time.monotonic() - heard > patience:
                        break
                    run.progress(0.0, "Waiting for set-points")
                    continue
                heard = time.monotonic()
                speed, turn = wanted["speed"]["value"], wanted["turn_rate"]["value"]
                fastest = math.sqrt(2 * BRAKE * max(0.0, self.room(math.copysign(1, speed)))) if speed else 0.0
                self.send(max(-fastest, min(fastest, speed)), turn)
                run.progress(0.0, "Held back by an obstacle" if abs(speed) > fastest + 0.02 else "Following")
        finally:
            self.halt()
        return {"updates": run.updates}

    @capability("base.navigate_to", motion=True, exclusive=["motion"], one_of=[["destination", "position"]], params={
        "destination": {"type": "string", "help": "Name of a place"}, "position": {"type": "numbers", "length": 2, "unit": "m", "frame": "map", "help": "Point on the map, instead of a place"},
        "heading": {"type": "number", "unit": "rad", "min": -3.15, "max": 3.15, "help": "Direction to face on arrival"}}, description="Go somewhere with Nav2, around obstacles.")
    def navigate_to(self, run: Execution, **args: Any) -> Json:
        x, y, heading = self.target(args)
        here = self.place()
        if here is None:
            raise TaskFailed("NOT_LOCALIZED", "The robot does not know where it is on the map.")
        left: list[float] = []
        goal = self.Goal(pose=self.pose(x, y, math.atan2(y - here[1], x - here[0]) if heading is None else heading))
        handle = self.answer(self.navigation.send_goal_async(goal, lambda m: left.append(m.feedback.distance_remaining)), 5, "Nav2")
        if not handle.accepted:
            raise TaskFailed("GOAL_REJECTED", "Nav2 did not accept the goal.")
        result, travelled, last, longest = handle.get_result_async(), 0.0, here[:2], math.dist(here[:2], (x, y))
        try:
            while not result.done():
                run.sleep(0.05)
                self.alive()
                if not self.navigation.server_is_ready():
                    raise ConnectionLost("Nav2 has gone away while the robot was on its way.")
                if now := self.place():
                    travelled += math.dist(last, now[:2])
                    last = now[:2]
                if left:
                    longest = max(longest, left[-1])
                run.progress(max(0.0, min(0.97, 1 - left[-1] / longest)) if left and longest > 0 and travelled > 0.05 else 0.0, "On the way")
        except (Cancelled, ConnectionLost):
            handle.cancel_goal_async()
            self.confirm_stop()
            raise
        done = result.result()
        if done.status != SUCCEEDED:
            self.confirm_stop()
        if done.status == CANCELED:
            raise TaskFailed("CANCELLED_BY_ROBOT", "Something else in ROS cancelled the goal.")
        if done.status != SUCCEEDED:
            why = getattr(done.result, "error_msg", "") or f"its error code is {getattr(done.result, 'error_code', 0)}"
            raise TaskFailed("NAVIGATION_FAILED", f"Nav2 did not reach the target ({why}).")
        here = self.place()
        if here is None:
            raise TaskFailed("NOT_LOCALIZED", "Nav2 reports the arrival, but the robot does not know where it is on the map.")
        return {"position": value([round(here[0], 4), round(here[1], 4)], "m", "map"), "heading": value(round(here[2], 4), "rad", "map"), "distance": value(round(travelled, 3), "m"), "error": value(round(math.dist(here[:2], (x, y)), 4), "m")}


if __name__ == "__main__":
    serve(Base())
