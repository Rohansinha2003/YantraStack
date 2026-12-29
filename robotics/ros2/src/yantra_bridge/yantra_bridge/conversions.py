"""States of YantraStack as ROS messages, and ROS goals as arguments for YantraStack.

There are no ROS imports here. Messages are written as dictionaries with the fields of the message, so all
of this can be tested on any computer. Every unit and every frame is checked: what does not fit exactly is
refused with a reason, and never guessed.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections.abc import Collection, Iterator, Mapping
from typing import Any

Json = dict[str, Any]
NAMES = {"base": "base_footprint", "trunk": "base_link"}  # REP-105 and REP-120; other frames keep their names
SHARED = ("map", "world")  # the same for every robot, so they never get a prefix
OPTICAL = "x right, y up, looking along -z"  # how YantraStack describes the direction of a camera


class Refused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def read(quantity: Any, unit: str, frame: str | None = None) -> Any:
    """The number in a quantity, if it has exactly this unit and frame."""
    if not isinstance(quantity, dict) or "value" not in quantity:
        raise Refused("MISSING_VALUE", "The device reported nothing where a value was promised.")
    if quantity.get("unit") != unit:
        raise Refused("UNIT_MISMATCH", f"The device reported {quantity.get('unit')} where {unit} was promised.")
    if frame is not None and quantity.get("frame") != frame:
        raise Refused("FRAME_MISMATCH", f"The device reported a value in the frame {quantity.get('frame')} where {frame} was promised.")
    return quantity["value"]


# --- Geometry. YantraStack writes quaternions as w x y z, ROS as x y z w. ---

Quaternion = tuple[float, float, float, float]
Vector = tuple[float, float, float]


def xyz(v: Any) -> Json:
    return {"x": float(v[0]), "y": float(v[1]), "z": float(v[2])}


def xyzw(q: Any) -> Json:
    return {"x": float(q[1]), "y": float(q[2]), "z": float(q[3]), "w": float(q[0])}


def upright(heading: float) -> Quaternion:
    return math.cos(heading / 2), 0.0, 0.0, math.sin(heading / 2)


def multiply(a: Any, b: Any) -> Quaternion:
    return (a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3], a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2],
            a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1], a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0])


def rotate(q: Any, v: Any) -> Vector:
    _, x, y, z = multiply(multiply(q, (0.0, *v)), (q[0], -q[1], -q[2], -q[3]))
    return x, y, z


def seen_from(p0: Any, q0: Any, p: Any, q: Any) -> tuple[Vector, Quaternion]:
    """The pose (p, q) as seen from the pose (p0, q0). Both are given in the same frame."""
    back = (q0[0], -q0[1], -q0[2], -q0[3])
    return rotate(back, [a - b for a, b in zip(p, p0, strict=True)]), multiply(back, q)


def from_matrix(m: Any) -> Quaternion:
    """The quaternion of a rotation matrix, given row by row."""
    a, b, c, d, e, f, g, h, i = m
    w, x, y, z = (math.sqrt(max(0.0, v)) / 2 for v in (1 + a + e + i, 1 + a - e - i, 1 - a + e - i, 1 - a - e + i))
    largest = max(w, x, y, z)  # start from the largest number, which is never near zero
    if largest == w:
        q = (w, (h - f) / 4 / w, (c - g) / 4 / w, (d - b) / 4 / w)
    elif largest == x:
        q = ((h - f) / 4 / x, x, (b + d) / 4 / x, (c + g) / 4 / x)
    elif largest == y:
        q = ((c - g) / 4 / y, (b + d) / 4 / y, y, (f + h) / 4 / y)
    else:
        q = ((d - b) / 4 / z, (c + g) / 4 / z, (f + h) / 4 / z, z)
    return q


def duration(seconds: float) -> Json:
    nanoseconds = round(max(0.0, seconds) * 1e9)
    return {"sec": nanoseconds // 10**9, "nanosec": nanoseconds % 10**9}


# --- What the device measures ---

def joint_states(channels: Json, gripper: tuple[str, float, float] | None = None, wheels: Mapping[str, str] | None = None) -> Iterator[Json]:
    """Joints, the finger, and wheels. ``gripper`` is a joint, an offset and a scale: opening = offset + scale * joint."""
    joints, speeds = channels.get("joints", {}), channels.get("joint_speeds", {})
    if joints:
        for name, q in joints.items():
            if q.get("unit") not in ("rad", "m"):
                raise Refused("UNIT_MISMATCH", f"Joint {name} is in {q.get('unit')}. ROS needs radians or metres.")
        known = all(n in speeds for n in joints)
        yield {"name": list(joints), "position": [float(q["value"]) for q in joints.values()],
               "velocity": [float(read(speeds[n], q["unit"] + "/s")) for n, q in joints.items()] if known else []}
    opening = channels.get("tool", {}).get("gripper")
    if gripper and opening is not None:
        name, offset, scale = gripper
        yield {"name": [name], "position": [(read(opening, "m") - offset) / scale]}
    turned = {joint: channels["encoders"][e] for e, joint in (wheels or {}).items() if e in channels.get("encoders", {})}
    if turned:
        yield {"name": list(turned), "position": [float(read(v, "rad")) for v in turned.values()]}


def odometry(channels: Json) -> Json:
    """The covariances stay zero, which means unknown."""
    here, moving = channels["odometry"], channels["base"]
    x, y = read(here["position"], "m", "odom")
    return {"header": {"frame_id": "odom"}, "child_frame_id": "base_footprint",
            "pose": {"pose": {"position": xyz((x, y, 0)), "orientation": xyzw(upright(read(here["heading"], "rad")))}},
            "twist": {"twist": {"linear": {"x": float(read(moving["speed"], "m/s"))}, "angular": {"z": float(read(moving["turn_rate"], "rad/s"))}}}}


def transform(parent: str, child: str, position: Any, orientation: Any) -> Json:
    return {"header": {"frame_id": parent}, "child_frame_id": child, "transform": {"translation": xyz(position), "rotation": xyzw(orientation)}}


def moving_frames(channels: Json, described: Collection[str] = (), localize: bool = True) -> Iterator[Json]:
    """What changes with every state. ``described`` are the links that a robot description already places."""
    if "odometry" in channels:
        x, y = read(channels["odometry"]["position"], "m", "odom")
        turn = upright(read(channels["odometry"]["heading"], "rad"))
        yield transform("odom", "base_footprint", (x, y, 0), turn)
        if localize:  # map -> odom is what odometry has got wrong so far
            mx, my = read(channels["base"]["position"], "m", "map")
            back, q = seen_from((x, y, 0), turn, (0, 0, 0), (1, 0, 0, 0))
            there = upright(read(channels["base"]["heading"], "rad"))
            px, py, _ = rotate(there, back)
            yield transform("map", "odom", (mx + px, my + py, 0), multiply(there, q))
    if "body" in channels and "base" in channels and "base_link" not in described:
        x, y = read(channels["base"]["position"], "m", "map")
        p, q = seen_from((x, y, 0), upright(read(channels["base"]["heading"], "rad")), read(channels["body"]["position"], "m", "world"), read(channels["body"]["orientation"], "1", "world"))
        yield transform("base_footprint", "base_link", p, q)
    if "tool" in channels and "tool" not in described:
        yield transform("world", "tool", read(channels["tool"]["position"], "m", "world"), read(channels["tool"]["orientation"], "1", "world"))


def fixed_frames(frames: Json, described: Collection[str] = ()) -> Iterator[Json]:
    """Frames that never move against the frame they are given in, from the query ``frames``."""
    for name, at in frames.items():
        parent, child = str(at["position"]["frame"]), NAMES.get(name, name)
        if name == parent or name in ("base", "trunk") or child in described or (at.get("moves") and parent == "world"):
            continue
        yield transform(NAMES.get(parent, parent), child, read(at["position"], "m"), read(at["orientation"], "1", parent))


def described_links(description: str) -> set[str]:
    """The links that robot_state_publisher places: all but the root."""
    robot = ET.fromstring(description) if description.strip() else ET.Element("robot")  # noqa: S314 - expat does not fetch external entities
    return {str(child.get("link")) for joint in robot.findall("joint") if (child := joint.find("child")) is not None}


def laser_scan(channels: Json, period: float = 0.0) -> Json | None:
    """None while the scanner does not deliver measurements."""
    lidar = channels["lidar"]
    if lidar.get("available") is False:
        return None
    ranges, first, step = read(lidar["ranges"], "m"), read(lidar["first_angle"], "rad"), read(lidar["step"], "rad")
    return {"header": {"frame_id": NAMES.get(lidar["ranges"].get("frame", "lidar"), "lidar")}, "angle_min": first, "angle_max": first + step * (len(ranges) - 1), "angle_increment": step,
            "scan_time": period, "range_min": 0.0, "range_max": read(lidar["range_max"], "m"), "ranges": [math.inf if r is None else r for r in ranges]}  # REP-117


def imu(channels: Json) -> Json:
    measured = channels["imu"]
    frame = measured["angular_velocity"].get("frame") or "base"
    return {"header": {"frame_id": NAMES.get(frame, frame)}, "orientation_covariance": [-1.0, *[0.0] * 8],  # there is no orientation in this message
            "angular_velocity": xyz(read(measured["angular_velocity"], "rad/s")), "linear_acceleration": xyz(read(measured["acceleration"], "m/s^2", measured["angular_velocity"].get("frame")))}


CHARGING, DISCHARGING = 1, 2


def battery_state(channels: Json) -> Json:
    """Unknown values are NaN. The current is negative while the battery is being emptied."""
    battery = channels["battery"]
    volts = float(read(battery["voltage"], "V")) if "voltage" in battery else math.nan
    current = float(read(battery["current"], "A")) if "current" in battery else -float(read(battery["power"], "W")) / volts if "power" in battery and volts else math.nan
    return {"voltage": volts, "current": current, "charge": math.nan, "capacity": math.nan, "design_capacity": math.nan, "temperature": math.nan, "present": True,
            "percentage": float(read(battery["charge"], "%")) / 100, "power_supply_status": CHARGING if battery["charging"] else DISCHARGING}


def nav_sat_fix(channels: Json) -> Json:
    gps = channels["gps"]
    spread = float(read(gps["accuracy"], "m")) ** 2
    # ROS wants the height over the ellipsoid. Most receivers give the height over the sea, which is not the same.
    height = float(read(gps["altitude"], "m")) if gps["altitude"].get("frame") == "wgs84" else math.nan
    return {"header": {"frame_id": "gps"}, "status": {"status": 0, "service": 1}, "latitude": float(read(gps["latitude"], "deg")), "longitude": float(read(gps["longitude"], "deg")), "altitude": height,
            "position_covariance": [spread, 0.0, 0.0, 0.0, spread, 0.0, 0.0, 0.0, 4 * spread], "position_covariance_type": 1}


def readings(channels: Json) -> list[Json]:
    out = []
    for name, v in channels.get("sensors", {}).items():
        if isinstance(v, dict) and isinstance(v.get("value"), int | float):
            out.append({"name": name, "value": float(v["value"]), "unit": str(v.get("unit", "")), "quality": str(v.get("quality") or "")})
    return out


def occupancy_grid(found: Json) -> Json:
    if found["layout"] != "rows from south to north, 1 is occupied, ? is unknown":
        raise Refused("UNKNOWN_LAYOUT", f"The map is written in an unknown way: {found['layout']}.")
    rows, (x, y) = found["rows"], read(found["origin"], "m", "map")
    if len(rows) != found["height"] or any(len(row) != found["width"] for row in rows):
        raise Refused("BROKEN_MAP", "The size of the map does not match its contents.")
    means = {"1": 100, "0": 0, "?": -1}
    if strange := set("".join(rows)) - set(means):
        raise Refused("BROKEN_MAP", f"The map contains cells that mean nothing: {', '.join(sorted(strange))}.")
    return {"header": {"frame_id": "map"}, "info": {"resolution": read(found["resolution"], "m"), "width": found["width"], "height": found["height"], "origin": {"position": xyz((x, y, 0)), "orientation": {"w": 1.0}}},
            "data": [means[c] for row in rows for c in row]}


def camera_info(picture: Json, frame: str) -> Json:
    """A pinhole camera without distortion, which is what the picture describes. All zeros mean that nobody has calibrated the camera, as sensor_msgs/CameraInfo has it."""
    if "focal_px" not in picture:
        return {"header": {"frame_id": frame}, "width": picture["width"], "height": picture["height"], "k": [0.0] * 9, "r": [0.0] * 9, "p": [0.0] * 12}
    f, (cx, cy) = float(picture["focal_px"]), map(float, picture["centre_px"])
    return {"header": {"frame_id": frame}, "width": picture["width"], "height": picture["height"], "distortion_model": "plumb_bob", "d": [0.0] * 5,
            "k": [f, 0.0, cx, 0.0, f, cy, 0.0, 0.0, 1.0], "r": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0], "p": [f, 0.0, cx, 0.0, 0.0, f, cy, 0.0, 0.0, 0.0, 1.0, 0.0]}


def camera_transform(picture: Json, frame: str) -> Json:
    """Where the camera was. ROS cameras look along z with x to the right and y down (REP-103)."""
    if picture.get("convention") != OPTICAL:
        raise Refused("UNKNOWN_CONVENTION", f"The direction of the camera is written in an unknown way: {picture.get('convention')}.")
    m = picture["rotation"]
    return transform("world", frame, read(picture["position"], "m", "world"), from_matrix([m[0], -m[1], -m[2], m[3], -m[4], -m[5], m[6], -m[7], -m[8]]))


# --- What ROS asks for ---

def set_points(twist: Any) -> Json:
    """Speed and turn rate from a twist. Anything this robot cannot do is refused, not left out."""
    numbers = {f"{part}.{axis}": float(getattr(getattr(twist, part), axis)) for part in ("linear", "angular") for axis in "xyz"}
    if not all(map(math.isfinite, numbers.values())):
        raise Refused("INVALID_VELOCITY", "The velocity contains a number that is not finite.")
    extra = [f"{name} = {v:.3g}" for name, v in numbers.items() if name not in ("linear.x", "angular.z") and abs(v) > 1e-6]
    if extra:
        raise Refused("UNSUPPORTED_MOTION", f"This robot drives ahead and turns, nothing else. The command also asks for {' and '.join(extra)}.")
    return {"speed": {"value": numbers["linear.x"], "unit": "m/s"}, "turn_rate": {"value": numbers["angular.z"], "unit": "rad/s"}}


def navigation_goal(goal: Any) -> Json:
    """Arguments of base.navigate_to from a PoseStamped."""
    frame, p, q = goal.header.frame_id, goal.pose.position, goal.pose.orientation
    if frame != "map":
        raise Refused("FRAME_MISMATCH", f"The goal is in the frame {frame or '(none)'}. It has to be in the frame map.")
    if not all(map(math.isfinite, (p.x, p.y, p.z, q.x, q.y, q.z, q.w))) or abs(math.hypot(q.x, q.y, q.z, q.w) - 1) > 0.01:
        raise Refused("INVALID_POSE", "The goal has no valid position and orientation.")
    if abs(p.z) > 0.01 or math.hypot(q.x, q.y) > 0.01:
        raise Refused("INVALID_POSE", "The goal is not on the floor. This robot can neither climb nor tilt.")
    return {"position": {"value": [p.x, p.y], "unit": "m", "frame": "map"}, "heading": {"value": math.remainder(2 * math.atan2(q.z, q.w), 2 * math.pi), "unit": "rad"}}


def point(where: Any, frame: str) -> Json:
    """A PointStamped in the frame that the device wants. Use tf2 to bring a point into it; that is not done here on the quiet."""
    given, p = where.header.frame_id, where.point
    if given != frame:
        raise Refused("FRAME_MISMATCH", f"The point is in the frame {given or '(none)'}. It has to be in the frame {frame}.")
    if not all(map(math.isfinite, (p.x, p.y, p.z))):
        raise Refused("INVALID_POSITION", "The position contains a number that is not finite.")
    return {"value": [p.x, p.y, p.z], "unit": "m", "frame": frame}
