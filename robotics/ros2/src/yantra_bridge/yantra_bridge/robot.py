"""One YantraStack device as a ROS 2 robot: standard topics, TF and actions.

What the device cannot do does not appear. Every command goes through the runtime, which checks limits,
permissions, ownership and arming as it does for every other program. Motion on physical hardware has to be
allowed twice: here with the parameter ``hardware``, and in the runtime by arming the device.
"""

from __future__ import annotations

import base64
import json
import math
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import rclpy
from geometry_msgs.msg import TransformStamped, Twist, TwistStamped
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.action import ActionServer, CancelResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.time import Time
from rosidl_runtime_py import set_message_fields
from sensor_msgs.msg import BatteryState, CameraInfo, Image, Imu, JointState, LaserScan, NavSatFix
from tf2_ros import StaticTransformBroadcaster, TransformBroadcaster
from yantra_interfaces.action import ExecuteTask, PickAndPlace
from yantra_interfaces.msg import Readings
from yantra_interfaces.srv import CheckTask
from yantrastack import ConnectionFailed, Robot, Runtime, YantraError
from yantrastack.robot import FINISHED, Result

from . import conversions as c
from .conversions import Json, Refused

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
FOLLOW, NAVIGATE, PICK = "base.follow_velocity", "base.navigate_to", "arm.pick_and_place"
Problem = tuple[str, str]  # a code and a sentence


class RobotNode(Node):  # type: ignore[misc]
    def __init__(self, runtime: Runtime | None = None, **options: Any) -> None:
        super().__init__("yantra_robot", **options)

        def option(name: str, default: Any) -> Any:
            return self.declare_parameter(name, default).value
        device = option("device", "")
        if not device:
            raise SystemExit("Set the parameter device to the name of a YantraStack device, for example sim-rover-01.")
        self.hardware = bool(option("hardware", False))
        self.rate, self.prefix = float(option("rate_hz", 20.0)), option("frame_prefix", "")
        self.localize = option("localization", "device") == "device"
        self.described = c.described_links(option("robot_description", ""))
        self.runtime = runtime or Runtime()
        self.robot = Robot.connect(device, self.runtime)
        self.shared = ReentrantCallbackGroup()
        self.workers = ThreadPoolExecutor(4, "yantra-ros")
        self.fixed, self.moving = StaticTransformBroadcaster(self), TransformBroadcaster(self)
        self.quiet: dict[str, float] = {}  # when each repeated warning may be given again
        self.outputs: list[Callable[[Json, Any], None]] = [self.send_frames]
        self.latest: Json = {}

        kinds, can = set(self.robot.interfaces), set(self.robot.capabilities())
        channels = self.robot.read()
        if "joints" in channels and option("publish_joint_states", True):
            finger = option("gripper_joint", "")
            gripper = (finger, float(option("gripper_offset", 0.0)), float(option("gripper_scale", 1.0))) if finger else None
            wheels = dict(pair.split("=", 1) for pair in option("wheel_joints", "").split() if pair)
            self.send_all(JointState, "joint_states", lambda s: c.joint_states(s, gripper, wheels))
        elif "encoders" in channels and (names := option("wheel_joints", "")):
            wheels = dict(pair.split("=", 1) for pair in names.split())
            self.send_all(JointState, "joint_states", lambda s: c.joint_states(s, None, wheels))
        if "MobileBase" in kinds:
            self.send(Odometry, "odom", c.odometry)
            self.map = self.create_publisher(OccupancyGrid, "map", LATCHED)
            self.known_map: Json = {}
            self.refresh_map()
            self.create_timer(5.0, self.refresh_map, self.shared)
        if "LiDAR" in kinds:
            self.send(LaserScan, "scan", lambda s: c.laser_scan(s, 1 / self.rate))
        if "IMU" in kinds:
            self.send(Imu, "imu", c.imu)
        if "Battery" in kinds:
            self.send(BatteryState, "battery_state", c.battery_state, every=1.0)
        if "GPS" in kinds:
            self.send(NavSatFix, "gps/fix", c.nav_sat_fix)
        if "sensors" in channels:
            self.send(Readings, "readings", lambda s: {"device": device, "readings": c.readings(s)}, every=1.0)
        if "Camera" in kinds:
            self.camera_size = {"width": int(option("camera_width", 640)), "height": int(option("camera_height", 480)), "depth": bool(option("camera_depth", True))}
            period = 1 / float(option("camera_hz", 2.0))
            for name in option("cameras", " ".join(self.robot.info.get("cameras", []))).split():
                self.offer_camera(name, period)
        still = list(c.fixed_frames(self.robot.query("frames"), self.described)) if kinds & {"RoboticArm", "MobileBase", "HumanoidRobot"} else []
        if still:
            self.fixed.sendTransform([self.message(TransformStamped, t, self.get_clock().now().to_msg()) for t in still])

        self.create_service(CheckTask, "check_task", self.check, callback_group=self.shared)
        self.serve(ExecuteTask, "execute_task", self.execute_task)
        if NAVIGATE in can and option("navigate", True):
            self.navigating: list[Any] = []
            self.serve(NavigateToPose, "navigate_to_pose", self.navigate)
        if PICK in can:
            self.serve(PickAndPlace, "pick_and_place", self.pick_and_place)
        if FOLLOW in can and option("cmd_vel", True):
            stamped = option("cmd_vel_stamped", True)
            self.driving: Any = None
            self.starting: Future[None] | None = None
            self.newest: tuple[Json, int] = ({}, 0)
            self.create_subscription(TwistStamped if stamped else Twist, "cmd_vel", self.on_stamped if stamped else self.on_twist, 1)
        self.subscription = self.runtime.watch(device, self.on_state, self.rate)
        self.create_timer(1.0, self.watch_link, self.shared)
        kind = "simulated" if self.robot.simulated else "PHYSICAL" if self.hardware else "physical, motion is switched off (hardware:=false)"
        self.get_logger().info(f"{device} ({kind}) is available in ROS.")

    # --- Topics ---

    def message(self, kind: Any, fields: Json, stamp: Any = None) -> Any:
        out = kind()
        set_message_fields(out, fields)
        if stamp is not None:
            out.header.stamp = stamp
            out.header.frame_id = self.named(out.header.frame_id)
            if hasattr(out, "child_frame_id"):
                out.child_frame_id = self.named(out.child_frame_id)
        return out

    def named(self, frame: str) -> str:
        return frame if not frame or frame in c.SHARED else self.prefix + frame

    def send_all(self, kind: Any, topic: str, convert: Callable[[Json], Any], every: float = 0.0) -> None:
        publisher, due = self.create_publisher(kind, topic, 10), [0.0]

        def publish(channels: Json, stamp: Any) -> None:
            if every and time.monotonic() < due[0]:
                return
            due[0] = time.monotonic() + every
            for fields in convert(channels):
                publisher.publish(self.message(kind, fields, stamp))
        self.outputs.append(publish)

    def send(self, kind: Any, topic: str, convert: Callable[[Json], Json | None], every: float = 0.0) -> None:
        self.send_all(kind, topic, lambda s: [m for m in (convert(s),) if m is not None], every)

    def on_state(self, message: Json) -> None:
        """A new state from the runtime, on the thread of the runtime connection."""
        self.latest = channels = message["state"]["channels"]
        stamp = Time(nanoseconds=message["at"] * 1_000_000).to_msg()
        for publish in self.outputs:
            try:
                publish(channels, stamp)
            except (Refused, KeyError) as exc:
                self.warn_now_and_then(f"{type(exc).__name__}: {exc}")

    def send_frames(self, channels: Json, stamp: Any) -> None:
        moved = [self.message(TransformStamped, t, stamp) for t in c.moving_frames(channels, self.described, self.localize)]
        if moved:
            self.moving.sendTransform(moved)

    def refresh_map(self) -> None:
        try:
            found = self.robot.query("map")
            if found != self.known_map:
                self.known_map = found
                self.map.publish(self.message(OccupancyGrid, c.occupancy_grid(found), self.get_clock().now().to_msg()))
        except (YantraError, Refused) as exc:
            self.warn_now_and_then(f"There is no map at the moment: {exc}")

    def offer_camera(self, name: str, period: float) -> None:
        """Pictures are only taken while somebody looks at them, because they cost much more than everything else."""
        import cv2
        import numpy as np
        frame = f"{name}_optical_frame"
        colour, info, depth = (self.create_publisher(kind, f"{name}/{topic}", 2) for kind, topic in ((Image, "image_raw"), (CameraInfo, "camera_info"), (Image, "depth/image_raw")))

        def image(encoding: str, pixels: Any, stamp: Any) -> Any:
            out = Image(height=pixels.shape[0], width=pixels.shape[1], encoding=encoding, step=pixels.strides[0], data=pixels.tobytes())
            out.header.stamp, out.header.frame_id = stamp, self.named(frame)
            return out

        def take() -> None:
            deep = depth.get_subscription_count() > 0 and self.camera_size["depth"]
            if not deep and colour.get_subscription_count() + info.get_subscription_count() == 0:
                return
            now = self.get_clock().now().to_msg()  # the picture shows the state when it was asked for
            try:
                shot = self.robot.query("camera", name=name, **{**self.camera_size, "depth": deep})
                if "rotation" in shot:  # an ordinary camera does not know where it is
                    self.moving.sendTransform(self.message(TransformStamped, c.camera_transform(shot, frame), now))
                info.publish(self.message(CameraInfo, c.camera_info(shot, frame), now))
                colour.publish(image("bgr8", cv2.imdecode(np.frombuffer(base64.b64decode(shot["image"]), np.uint8), cv2.IMREAD_COLOR), now))
                if "depth" in shot:
                    if shot["depth_unit"] != "0.0001 m":
                        raise Refused("UNIT_MISMATCH", f"Unknown depth unit {shot['depth_unit']}.")
                    raw = cv2.imdecode(np.frombuffer(base64.b64decode(shot["depth"]), np.uint8), cv2.IMREAD_UNCHANGED)
                    metres = raw.astype(np.float32) / 10000
                    metres[raw == 0], metres[raw == 65535] = np.nan, np.inf  # REP-118: no measurement, and too far
                    depth.publish(image("32FC1", metres, now))
            except (YantraError, Refused) as exc:
                self.warn_now_and_then(f"The camera {name} gives no picture: {exc}")
        self.create_timer(period, take, ReentrantCallbackGroup())

    def warn_now_and_then(self, text: str) -> None:
        now = time.monotonic()
        if now >= self.quiet.get(text, 0.0):
            self.quiet[text] = now + 5
            self.get_logger().warning(text)

    def watch_link(self) -> None:
        """Without the runtime there is nothing to say. The launch file starts this node again."""
        if self.runtime.closed:
            self.get_logger().fatal("The connection to the YantraStack runtime is lost.")
            raise ConnectionFailed("RUNTIME_STOPPED", "The connection to the YantraStack runtime is lost.")

    # --- Velocity commands ---

    def on_stamped(self, message: Any) -> None:
        if message.header.frame_id not in ("", self.named("base_footprint"), self.named("base_link")):
            self.warn_now_and_then(f"Ignored a velocity in the frame {message.header.frame_id}. It has to be the frame of the robot.")
            return
        stamp = message.header.stamp
        self.on_twist(message.twist, stamp.sec * 1000 + stamp.nanosec // 1_000_000)

    def on_twist(self, twist: Any, issued_ms: int = 0) -> None:
        """Speeds are passed on with their age, so an old command is refused and the robot stops."""
        try:
            wanted = c.set_points(twist)
        except Refused as exc:
            self.warn_now_and_then(f"Ignored a velocity command: {exc}")
            return
        self.newest = (wanted, issued_ms or int(time.time() * 1000))
        if self.driving is not None:
            self.runtime.submit("tasks.steer", task=self.driving, set_points=wanted, issued_at=self.newest[1]).add_done_callback(self.steered)
        elif (self.starting is None or self.starting.done()) and any(v["value"] for v in wanted.values()):
            self.starting = self.workers.submit(self.start_driving)

    def steered(self, answer: Future[Any]) -> None:
        problem = answer.exception()
        if isinstance(problem, YantraError):
            if problem.code in ("TASK_NOT_ACTIVE", "UNKNOWN_TASK"):  # no command came for a while, or somebody stopped it
                self.driving = None
            else:
                self.warn_now_and_then(f"A velocity command was refused: {problem}")

    def start_driving(self) -> None:
        try:
            task = self.robot.tasks.create(FOLLOW, timeout_s=24 * 3600, on_busy="reject", while_connected=True, linger={"value": 2, "unit": "s"})
            task.start(simulation=not self.hardware)
            self.driving = task.id
            wanted, issued = self.newest
            self.runtime.submit("tasks.steer", task=task.id, set_points=wanted, issued_at=issued).add_done_callback(self.steered)
        except YantraError as exc:
            self.warn_now_and_then(f"The robot does not follow cmd_vel: {exc}")

    # --- Actions and services ---

    def serve(self, kind: Any, name: str, work: Callable[[Any], Any]) -> None:
        ActionServer(self, kind, name, work, callback_group=self.shared, cancel_callback=lambda _: CancelResponse.ACCEPT)

    def carry_out(self, goal: Any, capability: str, args: Json, timeout_s: float, report: Callable[[str, float, str], None], on_busy: str = "reject") -> Result | Problem:
        """Run a task for an action, pass on its progress, and end it if the action is cancelled or replaced."""
        try:
            task = self.robot.tasks.create(capability, timeout_s=timeout_s, on_busy=on_busy, while_connected=True, **args)
            task.start(simulation=not self.hardware)
            asked = False
            while True:
                now = self.runtime.call("tasks.wait", task=task.id, timeout_ms=100)
                if now["state"] in FINISHED:
                    return Result.from_json(now)
                report(now["id"], now["progress"], now["stage"])
                if not asked and (goal.is_cancel_requested or getattr(goal, "replaced", False)):
                    task.cancel()
                    asked = True
        except YantraError as exc:
            return exc.code, exc.message

    def close(self, goal: Any, done: Result | Problem) -> Problem:
        """Tell the action how it ended, and return what to write into its result."""
        if isinstance(done, Result) and done.ok:
            goal.succeed()
            return "", ""
        if goal.is_cancel_requested and isinstance(done, Result) and done.state == "cancelled":
            goal.canceled()
        else:
            goal.abort()
        if isinstance(done, tuple):
            return done
        error = done.error or {"code": done.state.upper(), "message": f"The task was {done.state}."}
        return error["code"], error["message"]

    def execute_task(self, goal: Any) -> Any:
        asked, out, spare = goal.request, ExecuteTask.Result(), ExecuteTask.Feedback()

        def report(task: str, progress: float, stage: str) -> None:
            spare.task, spare.progress, spare.stage = task, float(progress), stage
            goal.publish_feedback(spare)
        done: Result | Problem
        try:
            args = json.loads(asked.arguments_json or "{}")
            if not isinstance(args, dict):
                raise ValueError("it is not an object")
            done = self.carry_out(goal, asked.capability, args, asked.timeout.sec + asked.timeout.nanosec / 1e9 or 60.0, report)
        except ValueError as exc:
            done = ("INVALID_JSON", f"arguments_json cannot be read: {exc}.")
        out.error_code, out.message = self.close(goal, done)
        if isinstance(done, Result):
            out.task, out.state, out.result_json = done.task_id, done.state, json.dumps(done.data)
        return out

    def check(self, request: Any, response: Any) -> Any:
        try:
            plan = self.runtime.call("tasks.check", device=self.robot.id, capability=request.capability, args=json.loads(request.arguments_json or "{}"))
            response.valid = bool(plan.get("valid"))
            if plan.get("issues"):
                response.error_code, response.message = plan["issues"][0]["code"], plan["issues"][0]["message"]
            set_message_fields(response.duration, c.duration(plan.get("duration_s") or 0.0))
            response.plan_json = json.dumps(plan)
        except YantraError as exc:
            response.error_code, response.message = exc.code, exc.message
        except ValueError as exc:
            response.error_code, response.message = "INVALID_JSON", f"arguments_json cannot be read: {exc}."
        return response

    def navigate(self, goal: Any) -> Any:
        """The device finds its own way. A newer goal replaces the one before it, as it does in Nav2."""
        began, out, note = time.monotonic(), NavigateToPose.Result(), NavigateToPose.Feedback()
        for other in self.navigating:
            other.replaced = True
        self.navigating.append(goal)
        done: Result | Problem
        try:
            if goal.request.behavior_tree:
                raise Refused("UNSUPPORTED_CAPABILITY", "The device plans its own way and has no behaviour trees. Use Nav2 for them.")
            args = c.navigation_goal(goal.request.pose)
            plan = self.robot.tasks.create(NAVIGATE, **args).plan()
            length = float(c.read(plan.data["distance"], "m")) if "distance" in plan.data else math.nan

            def report(_task: str, progress: float, _stage: str) -> None:
                x, y = c.read(self.latest["base"]["position"], "m", "map")
                note.current_pose.header.frame_id, note.current_pose.header.stamp = "map", self.get_clock().now().to_msg()
                set_message_fields(note.current_pose.pose, {"position": c.xyz((x, y, 0)), "orientation": c.xyzw(c.upright(c.read(self.latest["base"]["heading"], "rad")))})
                gone = time.monotonic() - began
                set_message_fields(note.navigation_time, c.duration(gone))
                set_message_fields(note.estimated_time_remaining, c.duration((plan.duration_s or 0.0) * (1 - progress)))
                note.distance_remaining = length * (1 - progress)
                goal.publish_feedback(note)
            done = self.carry_out(goal, NAVIGATE, args, 600.0, report, "queue") if plan.valid else (plan.issues[0]["code"], plan.reason)
        except Refused as exc:
            done = (exc.code, str(exc))
        except YantraError as exc:
            done = (exc.code, exc.message)
        finally:
            self.navigating.remove(goal)
        code, text = self.close(goal, done)
        if code:
            replaced = getattr(goal, "replaced", False)
            out.error_code = 9000  # YantraStack's own codes are words, so they are in the text
            text = "A newer goal replaced this one." if replaced else f"{text} [{code}]"
            if hasattr(out, "error_msg"):
                out.error_msg = text
            self.get_logger().info(f"Navigation ended early: {text}")
        return out

    def pick_and_place(self, goal: Any) -> Any:
        asked, out, spare = goal.request, PickAndPlace.Result(position_error=math.nan), PickAndPlace.Feedback()

        def report(task: str, progress: float, stage: str) -> None:
            spare.task, spare.progress, spare.stage = task, float(progress), stage
            goal.publish_feedback(spare)
        done: Result | Problem
        try:
            args: Json = {k: v for k, v in (("object_id", asked.object_id), ("destination", asked.destination)) if v}
            wanted = self.robot.describe(PICK)["params"]
            args |= {k: c.point(v[0], wanted[k]["frame"]) for k, v in (("pick", asked.pick), ("place", asked.place)) if v}
            done = self.carry_out(goal, PICK, args, 300.0, report)
        except Refused as exc:
            done = (exc.code, str(exc))
        out.error_code, out.message = self.close(goal, done)
        out.success = not out.error_code
        if out.success and isinstance(done, Result):
            where = done.data.get("position")
            if where:
                out.position.header.frame_id, out.position.header.stamp = where["frame"], self.get_clock().now().to_msg()
                set_message_fields(out.position.point, c.xyz(c.read(where, "m")))
            if "error" in done.data:
                out.position_error = float(c.read(done.data["error"], "m"))
        return out

    def destroy_node(self) -> None:
        self.runtime.close()  # the runtime ends whatever this node has started
        self.workers.shutdown(cancel_futures=True)
        super().destroy_node()


def spin(make: Callable[[], Any]) -> None:
    """Run a node until it is stopped. Ends with 1 if it could not start or lost the runtime."""
    rclpy.init()
    node, code = None, 0
    try:
        node = make()
        executor = MultiThreadedExecutor(8)
        executor.add_node(node)
        executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except YantraError as exc:
        print(exc, file=sys.stderr)
        code = 1
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
        for t in threading.enumerate():  # nothing may keep the process alive once it has said that it ends
            t.daemon if t is threading.main_thread() else t.join(0.2)
    sys.exit(code)


def main() -> None:
    spin(RobotNode)
