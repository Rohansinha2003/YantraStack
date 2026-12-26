"""Reads robot descriptions in URDF into the simulated work cell, and writes the built-in robots for ROS.

Import checks the file and says what it cannot represent, instead of leaving it out silently.
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from xml.sax.saxutils import quoteattr

import mujoco
import numpy as np
from yantrastack.driver import DriverError

from . import cell

Array = np.ndarray
MESHES = (".stl", ".obj", ".msh")


def _numbers(element: ET.Element | None, name: str, default: Sequence[float]) -> Array:
    text = element.get(name) if element is not None else None
    out = np.array([float(v) for v in text.split()]) if text else np.array(default, float)
    if len(out) != len(default) or not np.isfinite(out).all():
        raise DriverError("INVALID_URDF", f"{name}={text!r} needs {len(default)} finite numbers.")
    return out


def quaternion(rpy: Array) -> Array:
    """URDF angles: roll about x, then pitch about y, then yaw about z, all about fixed axes."""
    r, p, y = rpy / 2
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return np.array([cr * cp * cy + sr * sp * sy, sr * cp * cy - cr * sp * sy, cr * sp * cy + sr * cp * sy, cr * cp * sy - sr * sp * cy])


def angles(q: Array) -> Array:
    m = np.zeros(9)
    mujoco.mju_quat2Mat(m, q)
    pitch = math.asin(float(np.clip(-m[6], -1, 1)))
    if abs(m[6]) > 0.999999:  # looking straight up or down: roll and yaw are the same turn
        return np.array([0.0, pitch, math.atan2(-m[1], m[4])])
    return np.array([math.atan2(m[7], m[8]), pitch, math.atan2(m[3], m[0])])


def _text(values: Any) -> str:
    return " ".join(f"{float(v):.9g}" for v in np.ravel(values))


class Importer:
    """Turns one URDF file into the MuJoCo body text the work cell needs."""

    def __init__(self, path: Path, packages: Sequence[str] = ()) -> None:
        self.path, self.packages = path, [Path(p) for p in packages]
        if path.name.endswith(".xacro"):
            raise DriverError("INVALID_URDF", f"Expand the xacro file first: xacro {path.name} > {path.name.removesuffix('.xacro')}")
        try:
            self.robot = ET.parse(path).getroot()  # noqa: S314 - expat does not fetch external entities
        except (OSError, ET.ParseError) as exc:
            raise DriverError("INVALID_URDF", f"{path} cannot be read: {exc}.") from None
        if self.robot.tag != "robot":
            raise DriverError("INVALID_URDF", f"{path} is not a URDF file. Its first element is <{self.robot.tag}>.")
        self.links = {str(link.get("name")): link for link in self.robot.findall("link")}
        self.children: dict[str, list[ET.Element]] = {}
        parents = set()
        for joint in self.robot.findall("joint"):
            parent, child = (str((joint.find(k) if joint.find(k) is not None else ET.Element("x")).get("link")) for k in ("parent", "child"))  # type: ignore[union-attr]
            for name in (parent, child):
                if name not in self.links:
                    raise DriverError("INVALID_URDF", f"Joint {joint.get('name')} refers to a link called {name}, which does not exist.")
            if child in parents:
                raise DriverError("INVALID_URDF", f"Link {child} has two parents. Closed chains are not supported.")
            parents.add(child)
            self.children.setdefault(parent, []).append(joint)
        roots = [n for n in self.links if n not in parents]
        if len(roots) != 1:
            raise DriverError("INVALID_URDF", f"A robot needs exactly one base link. Found: {', '.join(roots) or 'none, the links form a loop'}.")
        self.base = roots[0]
        self.colours = {str(m.get("name")): _text(_numbers(m.find("color"), "rgba", (0.8, 0.8, 0.8, 1))) for m in self.robot.findall("material") if m.find("color") is not None}
        self.meshes: dict[str, tuple[str, str]] = {}
        self.joints: list[str] = []
        self.speeds: list[float] = []
        self.actuators: list[str] = []

    def file(self, name: str) -> Path:
        if name.startswith("package://"):
            package, _, rest = name[10:].partition("/")
            places = [p / package / rest for p in self.packages] + [p / rest for p in self.path.resolve().parents if p.name == package] + [p / package / rest for p in self.path.resolve().parents]
        else:
            places = [self.path.resolve().parent / name.removeprefix("file://")]
        found = next((p for p in places if p.is_file()), None)
        if found is None:
            raise DriverError("INVALID_URDF", f"The mesh {name} was not found. Set packages to the folder that holds the package.")
        if found.suffix.lower() not in MESHES:
            raise DriverError("INVALID_URDF", f"{found.name}: the simulator reads STL and OBJ meshes, not {found.suffix}. Convert it, or remove it if it is only decoration.")
        return found

    def shape(self, element: ET.Element, visible: bool, solid: bool, name: str) -> str:
        geometry = element.find("geometry")
        kind = next(iter(geometry), None) if geometry is not None else None
        if kind is None:
            raise DriverError("INVALID_URDF", f"Link {name} has a shape without geometry.")
        origin = element.find("origin")
        place = f'pos="{_text(_numbers(origin, "xyz", (0, 0, 0)))}" quat="{_text(quaternion(_numbers(origin, "rpy", (0, 0, 0))))}"'
        material = element.find("material")
        colour = self.colours.get(str(material.get("name")) if material is not None else "", "0.82 0.84 0.88 1")
        if material is not None and material.find("color") is not None:
            colour = _text(_numbers(material.find("color"), "rgba", (0.8, 0.8, 0.8, 1)))
        look = f'rgba="{colour if visible else "0 0 0 0"}" mass="0"' + ("" if solid else ' contype="0" conaffinity="0"')
        if kind.tag == "box":
            return f'<geom type="box" size="{_text(_numbers(kind, "size", (0, 0, 0)) / 2)}" {place} {look}/>'
        if kind.tag == "sphere":
            return f'<geom type="sphere" size="{_text(_numbers(kind, "radius", (0,)))}" {place} {look}/>'
        if kind.tag == "cylinder":
            return f'<geom type="cylinder" size="{_text([_numbers(kind, "radius", (0,))[0], _numbers(kind, "length", (0,))[0] / 2])}" {place} {look}/>'
        if kind.tag == "mesh":
            path, scale = str(self.file(str(kind.get("filename")))), _text(_numbers(kind, "scale", (1, 1, 1)))
            asset = next((a for a, known in self.meshes.items() if known == (path, scale)), None) or f"mesh{len(self.meshes)}"
            self.meshes[asset] = (path, scale)
            return f'<geom type="mesh" mesh="{asset}" {place} {look}/>'
        raise DriverError("INVALID_URDF", f"Link {name} uses the shape <{kind.tag}>, which is not supported.")

    def contents(self, name: str) -> str:
        link = self.links[name]
        visuals, solids = link.findall("visual"), link.findall("collision")
        # Without collision shapes the visible ones are used, so that nothing passes through the robot.
        out = [self.shape(v, True, not solids, name) for v in visuals] + [self.shape(c, not visuals, True, name) for c in solids]
        inertial = link.find("inertial")
        weight = '<inertial mass="0.001" pos="0 0 0" diaginertia="0.000001 0.000001 0.000001"/>'  # for links that state none
        if inertial is not None:
            mass, i, origin = inertial.find("mass"), inertial.find("inertia"), inertial.find("origin")
            tensor = [float((i if i is not None else ET.Element("x")).get(k, 0)) for k in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")]
            m = float(mass.get("value", 0)) if mass is not None else 0.0
            if m > 0 and min(tensor[:3]) > 0:
                xx, yy, zz, xy, xz, yz = tensor
                turn = np.zeros(9)
                mujoco.mju_quat2Mat(turn, quaternion(_numbers(origin, "rpy", (0, 0, 0))))
                r = turn.reshape(3, 3)
                t = r @ np.array([[xx, xy, xz], [xy, yy, yz], [xz, yz, zz]]) @ r.T  # into the axes of the link
                weight = (f'<inertial mass="{m:.9g}" pos="{_text(_numbers(origin, "xyz", (0, 0, 0)))}" fullinertia="{_text([t[0, 0], t[1, 1], t[2, 2], t[0, 1], t[0, 2], t[1, 2]])}"/>')
        out.append(weight)
        return "\n".join(out)

    def below(self, name: str, tool: str, hand: str) -> str:
        out = [self.contents(name)]
        if name == tool:
            out.append(hand)
        for joint in self.children.get(name, []):
            out.append(self.joint(joint, tool, hand))
        return "\n".join(out)

    def joint(self, joint: ET.Element, tool: str, hand: str) -> str:
        name, kind = str(joint.get("name")), str(joint.get("type"))
        child = str(joint.find("child").get("link"))  # type: ignore[union-attr]
        if joint.find("mimic") is not None:
            raise DriverError("INVALID_URDF", f"Joint {name} mimics another joint, which is not supported. Remove the gripper from the file and set gripper=true instead.")
        origin, moves = joint.find("origin"), ""
        if kind in ("revolute", "continuous", "prismatic"):
            limit = joint.find("limit")
            effort, speed = (float(limit.get(k, 0)) if limit is not None else 0.0 for k in ("effort", "velocity"))
            low, high = (float(limit.get("lower", 0)), float(limit.get("upper", 0))) if limit is not None and kind != "continuous" else (-math.pi, math.pi)
            if kind != "continuous" and not low < high:
                raise DriverError("INVALID_URDF", f"Joint {name} needs a lower limit below its upper limit.")
            effort, speed = effort if effort > 0 else 100.0, speed if speed > 0 else 1.0
            axis = _numbers(joint.find("axis"), "xyz", (1, 0, 0))
            if np.linalg.norm(axis) < 1e-6:
                raise DriverError("INVALID_URDF", f"Joint {name} has no axis.")
            moves = f'<joint name={quoteattr(name)} type="{"slide" if kind == "prismatic" else "hinge"}" axis="{_text(axis)}" range="{low:.9g} {high:.9g}"/>'
            self.joints.append(name)
            self.speeds.append(speed)
            self.actuators.append(f'<position name={quoteattr(name)} joint={quoteattr(name)} kp="{max(150.0, effort * (30 if kind == "prismatic" else 20)):.6g}" dampratio="1" forcerange="{-effort:.6g} {effort:.6g}"/>')
        elif kind != "fixed":
            raise DriverError("INVALID_URDF", f"Joint {name} is {kind}. Only revolute, continuous, prismatic and fixed joints are supported.")
        return (f'<body name={quoteattr("robot/" + child)} pos="{_text(_numbers(origin, "xyz", (0, 0, 0)))}" quat="{_text(quaternion(_numbers(origin, "rpy", (0, 0, 0))))}" gravcomp="1">\n{moves}\n'
                f'{self.below(child, tool, hand)}\n</body>')

    def farthest(self) -> str:
        """The link at the end of the longest chain of moving joints."""
        best, tool = -1, self.base
        stack = [(self.base, 0)]
        while stack:
            name, moving = stack.pop()
            if moving > best:
                best, tool = moving, name
            stack += [(str(j.find("child").get("link")), moving + (j.get("type") != "fixed")) for j in self.children.get(name, [])]  # type: ignore[union-attr]
        return tool


FORWARD = {"z": "1 0 0 0", "x": "0.70710678 0 0.70710678 0", "-z": "0 1 0 0", "y": "0.70710678 -0.70710678 0 0"}


def load(path: str, *, tool: str = "", tool_axis: str = "z", gripper: bool = False, position: Sequence[float] = (*cell.BASE, 0.0), home: Sequence[float] = (), packages: Sequence[str] = ()) -> cell.Arm:
    """An arm for the work cell. ``tool_axis`` is the direction in which the tool link points forward."""
    r = Importer(Path(path).expanduser(), packages)
    tool = tool or r.farthest()
    if tool not in r.links:
        raise DriverError("INVALID_CONFIG", f"{r.path.name} has no link called {tool}. It has: {', '.join(r.links)}.")
    if tool_axis not in FORWARD:
        raise DriverError("INVALID_CONFIG", f"tool_axis is one of {', '.join(FORWARD)}.")
    end = cell.hand(FORWARD[tool_axis]) if gripper else f'<body name="hand" quat="{FORWARD[tool_axis]}"><site name="tcp" size="0.004" rgba="1 0.39 0.12 0"/></body>'
    body = f'<body name="base" pos="{_text(position)}">{r.below(r.base, tool, end)}</body>'
    if not r.joints:
        raise DriverError("INVALID_URDF", f"{r.path.name} has no moving joints.")
    assets = "".join(f'<mesh name="{a}" file={quoteattr(f)} scale="{s}" inertia="shell"/>' for a, (f, s) in r.meshes.items())
    arm = cell.Arm("urdf", f"{r.robot.get('name', r.path.stem)} (imported)", body, tuple(r.joints), tuple(r.speeds), "".join(r.actuators), "measured from the model", ((-9.0,) * 3, (9.0,) * 3), tuple(home), assets, gripper)
    return measured(arm)


def measured(arm: cell.Arm) -> cell.Arm:
    """Adds what URDF does not state: the reach, and a rest position without contact."""
    try:
        m = mujoco.MjModel.from_xml_string(cell.workcell(arm, {}))
    except ValueError as exc:
        raise DriverError("INVALID_URDF", f"The simulator does not accept this robot: {str(exc).splitlines()[0]}.") from None
    d = mujoco.MjData(m)
    at = np.array([m.jnt_qposadr[m.joint(j).id] for j in arm.joints])
    low, high = m.jnt_range[[m.joint(j).id for j in arm.joints]].T
    robot = {b for b in range(m.nbody) if m.body_rootid[b] == m.body("base").id}

    def touches(q: Array) -> str:
        d.qpos[at] = q
        mujoco.mj_forward(m, d)
        for c in d.contact[:d.ncon]:
            a, b = int(m.geom_bodyid[c.geom1]), int(m.geom_bodyid[c.geom2])
            if (a in robot) != (b in robot) and c.dist < 0:
                return str(m.geom(int(c.geom2 if a in robot else c.geom1)).name)
        return ""

    random = np.random.default_rng(3)
    points = []
    for q in random.uniform(low, high, (3000, len(at))):
        d.qpos[at] = q
        mujoco.mj_kinematics(m, d)
        points.append(d.site("tcp").xpos.copy())
    lowest, highest = np.min(points, axis=0), np.max(points, axis=0)
    bounds = (tuple(np.round([lowest[0], lowest[1], max(0.0, lowest[2])], 3).tolist()), tuple(np.round(highest, 3).tolist()))
    if arm.home:
        if len(arm.home) != len(at) or (np.array(arm.home) < low - 1e-6).any() or (np.array(arm.home) > high + 1e-6).any():
            raise DriverError("INVALID_CONFIG", f"home needs {len(at)} joint positions within their limits, in the order {', '.join(arm.joints)}.")
        if hit := touches(np.array(arm.home)):
            raise DriverError("INVALID_CONFIG", f"In the home position the robot touches {hit}.")
        home = np.array(arm.home)
    else:
        # The calmest free position: near the middle of the joint ranges, tool up and looking down.
        middle = np.clip(np.zeros(len(at)), low, high)

        def cost(q: Array) -> float:
            if touches(q):
                return math.inf
            site = d.site("tcp")
            return float(np.abs((q - middle) / (high - low)).sum()) + 1.5 * (1 + float(site.xmat[8])) + 4 * max(0.0, 0.25 - float(site.xpos[2]))
        home = min([middle, *random.uniform(low, high, (1500, len(at)))], key=cost)
        if math.isinf(cost(home)):
            raise DriverError("INVALID_URDF", "No position was found in which the robot does not touch the table. Check position and the joint limits.")
    return cell.Arm(arm.model, arm.title, arm.body, arm.joints, arm.speeds, arm.actuators, arm.reach, bounds, tuple(np.round(home, 6).tolist()), arm.assets, arm.gripper)


# --- Writing ---

def _origin(p: Any, q: Any) -> str:
    return f'<origin xyz="{_text(np.round(p, 7))}" rpy="{_text(np.round(angles(np.array(q)), 7))}"/>'


def _shapes(m: mujoco.MjModel, b: int) -> list[str]:
    made = []
    for g in range(m.body_geomadr[b], m.body_geomadr[b] + m.body_geomnum[b]):
        kind, size, p, q = int(m.geom_type[g]), m.geom_size[g], m.geom_pos[g], m.geom_quat[g]
        parts = []
        if kind == mujoco.mjtGeom.mjGEOM_BOX:
            parts.append((p, f'<box size="{_text(size * 2)}"/>'))
        elif kind == mujoco.mjtGeom.mjGEOM_SPHERE:
            parts.append((p, f'<sphere radius="{size[0]:.9g}"/>'))
        elif kind == mujoco.mjtGeom.mjGEOM_ELLIPSOID:  # URDF has none: a sphere of the same volume
            parts.append((p, f'<sphere radius="{float(np.prod(size)) ** (1 / 3):.6g}"/>'))
        elif kind in (mujoco.mjtGeom.mjGEOM_CYLINDER, mujoco.mjtGeom.mjGEOM_CAPSULE):
            parts.append((p, f'<cylinder radius="{size[0]:.9g}" length="{size[1] * 2:.9g}"/>'))
            if kind == mujoco.mjtGeom.mjGEOM_CAPSULE:  # URDF has no capsule: a cylinder with a sphere at each end
                r = np.zeros(9)
                mujoco.mju_quat2Mat(r, q)
                parts += [(p + s * size[1] * r.reshape(3, 3)[:, 2], f'<sphere radius="{size[0]:.9g}"/>') for s in (1, -1)]
        else:
            raise ValueError("Only simple shapes can be exported.")
        for at, geometry in parts:
            if m.geom_rgba[g][3] > 0:
                made.append(f'<visual>{_origin(at, q)}<geometry>{geometry}</geometry><material name="{_text(m.geom_rgba[g])}"><color rgba="{_text(m.geom_rgba[g])}"/></material></visual>')
            if m.geom_contype[g]:
                made.append(f"<collision>{_origin(at, q)}<geometry>{geometry}</geometry></collision>")
    return made


def _tree(m: mujoco.MjModel, root: int, root_name: str, speeds: dict[str, float], left_out: set[str]) -> list[str]:
    """Every link and joint of a robot, starting at the body ``root``."""
    out, names = [], {root: root_name}
    motors = {int(m.actuator_trnid[a][0]): float(m.actuator_forcerange[a][1]) for a in range(m.nu) if m.actuator_trntype[a] == mujoco.mjtTrn.mjTRN_JOINT}
    for b in range(root, m.nbody):
        if m.body_rootid[b] != root:
            continue
        name = names.get(b, m.body(b).name)
        if name in left_out:
            continue
        names[b] = name
        mass, held = float(m.body_mass[b]), b == root and not m.body_jntnum[b]
        inertia = f'<inertial>{_origin(m.body_ipos[b], m.body_iquat[b])}<mass value="{mass:.9g}"/><inertia ixx="{m.body_inertia[b][0]:.9g}" iyy="{m.body_inertia[b][1]:.9g}" izz="{m.body_inertia[b][2]:.9g}" ixy="0" ixz="0" iyz="0"/></inertial>' if mass > 0 and not held else ""
        out.append(f'<link name="{name}">\n  ' + "\n  ".join([*([inertia] if inertia else []), *_shapes(m, b)]) + "\n</link>")
        if b == root:
            continue
        where, parent = _origin(m.body_pos[b], m.body_quat[b]), names[int(m.body_parentid[b])]
        if not m.body_jntnum[b]:
            out.append(f'<joint name="{name}_fixed" type="fixed"><parent link="{parent}"/><child link="{name}"/>{where}</joint>')
            continue
        j = int(m.body_jntadr[b])
        joint, slide = m.joint(j).name, m.jnt_type[j] == mujoco.mjtJoint.mjJNT_SLIDE
        kind = "prismatic" if slide else "revolute" if m.jnt_limited[j] else "continuous"
        limits = f'lower="{m.jnt_range[j][0]:.9g}" upper="{m.jnt_range[j][1]:.9g}" ' if m.jnt_limited[j] else ""
        out.append(f'<joint name="{joint}" type="{kind}"><parent link="{parent}"/><child link="{name}"/>{where}<axis xyz="{_text(m.jnt_axis[j])}"/>'
                   f'<limit {limits}effort="{motors.get(j, 25.0):.9g}" velocity="{speeds.get(joint, 0.1 if slide else 12.0):.9g}"/>'
                   + ('<mimic joint="finger_left"/>' if joint == "finger_right" else "") + "</joint>")
    return out


def _head(name: str, what: str) -> str:
    return f'<?xml version="1.0"?>\n<!-- Written by "python -m yantra_sim.urdf {name}{what}" from the simulator\'s own model. Do not edit. -->\n'


def export(arm: cell.Arm, *, gripper: bool = True) -> str:
    """The arm as URDF, for ROS tools. Collision shapes are the ones the simulator uses.

    With a gripper, the link ``tool`` is the point between the fingertips. Without, it is the flange.
    """
    m = mujoco.MjModel.from_xml_string(cell.workcell(arm, {}))
    root = m.body("base").id
    out = [f'{_head(arm.model, "")}<robot name="yantra_{arm.model.replace("-", "_")}">',
           '<link name="world"/>\n<joint name="world_to_base" type="fixed"><parent link="world"/><child link="base"/>' + _origin(m.body_pos[root], m.body_quat[root]) + "</joint>",
           *_tree(m, root, "base", dict(zip(arm.joints, arm.speeds, strict=True)), set() if gripper else {"hand", "finger_left", "finger_right"})]
    hand, site = m.body("hand"), m.site("tcp")
    end = ("hand", _origin(site.pos, site.quat)) if gripper else (m.body(int(hand.parentid[0])).name, _origin(hand.pos, hand.quat))
    out.append(f'<link name="tool"/>\n<joint name="tool_fixed" type="fixed"><parent link="{end[0]}"/><child link="tool"/>{end[1]}</joint>')
    return "\n".join(out) + "\n</robot>\n"


def export_mobile(m: mujoco.MjModel, name: str) -> str:
    """A robot that moves about as URDF. Its body is the link ``base_link``.

    On wheels, that link has a fixed height over ``base_footprint``. On legs the height changes, so it comes from the robot.
    """
    root = int(m.jnt_bodyid[m.joint("robot").id])
    out = [f'{_head(name, "")}<robot name="yantra_{name}">']
    if name == "rover":
        out.append(f'<link name="base_footprint"/>\n<joint name="base_joint" type="fixed"><parent link="base_footprint"/><child link="base_link"/><origin xyz="0 0 {m.body_pos[root][2]:.6g}" rpy="0 0 0"/></joint>')
    return "\n".join([*out, *_tree(m, root, "base_link", {}, set())]) + "\n</robot>\n"


def control(arm: cell.Arm) -> str:
    """The part of the description that connects ros2_control to YantraStack, as a xacro macro."""
    m = mujoco.MjModel.from_xml_string(cell.workcell(arm, {}))
    faces = '\n      <command_interface name="position"/>\n      <state_interface name="position"/>\n      <state_interface name="velocity"/>\n    </joint>'
    joints = [f'<joint name="{j}">\n      <param name="unit">{"m" if m.jnt_type[m.joint(j).id] == mujoco.mjtJoint.mjJNT_SLIDE else "rad"}</param>{faces}' for j in arm.joints]
    if arm.gripper:  # the fingers stand 2 (offset - q) apart
        joints.append(f'<joint name="finger_left">\n      <param name="gripper_offset">{2 * OPEN:.6g}</param>\n      <param name="gripper_scale">-2</param>{faces}')
    body = "\n    ".join(joints)
    return f"""{_head(arm.model, " control")}<robot xmlns:xacro="http://www.ros.org/wiki/xacro">
<xacro:macro name="yantra_control" params="device hardware">
  <ros2_control name="yantra" type="system">
    <hardware>
      <plugin>yantra_hardware/YantraArm</plugin>
      <param name="device">${{device}}</param>
      <param name="hardware">${{hardware}}</param>
    </hardware>
    {body}
  </ros2_control>
</xacro:macro>
</robot>
"""


def semantics(arm: cell.Arm) -> str:
    """The SRDF that MoveIt needs: groups, the home position, and pairs of links that need no collision check."""
    m = mujoco.MjModel.from_xml_string(cell.workcell(arm, {}))
    d, root = mujoco.MjData(m), m.body("base").id
    ours = [b for b in range(m.nbody) if m.body_rootid[b] == root and m.body_geomnum[b]]
    pairs = {(a, b) for i, a in enumerate(ours) for b in ours[i + 1:]}
    touching: dict[tuple[int, int], int] = dict.fromkeys(pairs, 0)
    movable = [m.joint(j).id for j in (*arm.joints, *(("finger_left", "finger_right") if arm.gripper else ()))]
    random, rounds = np.random.default_rng(5), 20_000
    for _ in range(rounds):
        for j in movable:
            d.qpos[m.jnt_qposadr[j]] = random.uniform(*m.jnt_range[j])
        mujoco.mj_kinematics(m, d)
        mujoco.mj_collision(m, d)
        for pair in {tuple(sorted((int(m.geom_bodyid[c.geom1]), int(m.geom_bodyid[c.geom2])))) for c in d.contact[:d.ncon]}:
            if pair in touching:
                touching[pair] += 1
    lines = []
    for (a, b), times in sorted(touching.items()):
        near = int(m.body_parentid[b]) == a or int(m.body_parentid[a]) == b
        reason = "Adjacent" if near else "Never" if times == 0 else "Default" if times > 0.95 * rounds else None
        if reason:
            lines.append(f'<disable_collisions link1="{m.body(a).name}" link2="{m.body(b).name}" reason="{reason}"/>')
    home = "".join(f'<joint name="{j}" value="{v:.6g}"/>' for j, v in zip(arm.joints, arm.home, strict=True))
    fingers = """
  <group name="gripper"><joint name="finger_left"/><joint name="finger_right"/></group>
  <group_state name="open" group="gripper"><joint name="finger_left" value="0"/></group_state>
  <group_state name="closed" group="gripper"><joint name="finger_left" value="0.034"/></group_state>
  <end_effector name="hand" parent_link="hand" group="gripper" parent_group="arm"/>""" if arm.gripper else ""
    pairs_text = "\n  ".join(lines)
    return f"""{_head(arm.model, " srdf")}<robot name="yantra_{arm.model.replace("-", "_")}">
  <group name="arm"><chain base_link="base" tip_link="tool"/></group>
  <group_state name="home" group="arm">{home}</group_state>{fingers}
  {pairs_text}
</robot>
"""


def controllers(arm: cell.Arm) -> str:
    """Settings of the ros2_control controllers for this arm."""
    names = json.dumps(arm.joints)[1:-1]  # in quotes: without them, YAML takes a joint called y for "yes"
    goals = "\n".join(f'      "{j}": {{goal: 0.01}}' for j in arm.joints)
    return f"""# Written by "python -m yantra_sim.urdf {arm.model} controllers" from the simulator's own model. Do not edit.
/**/controller_manager:
  ros__parameters:
    update_rate: 50
    joint_state_broadcaster: {{type: joint_state_broadcaster/JointStateBroadcaster}}
    arm_controller: {{type: joint_trajectory_controller/JointTrajectoryController}}
    gripper_controller: {{type: parallel_gripper_action_controller/GripperActionController}}
/**/arm_controller:
  ros__parameters:
    joints: [{names}]
    command_interfaces: [position]
    state_interfaces: [position, velocity]
    constraints:
      stopped_velocity_tolerance: 0.03
      goal_time: 1.0
{goals}
/**/gripper_controller:
  ros__parameters:
    joint: finger_left
    goal_tolerance: 0.0015
    allow_stalling: true  # fingers that have closed on an object do not get any further
    stall_timeout: 0.4
    stall_velocity_threshold: 0.002
"""


def moveit(arm: cell.Arm) -> str:
    """What MoveIt needs to know besides the URDF and the SRDF."""
    limits = "\n".join(f'        "{j}": {{has_velocity_limits: true, max_velocity: {float(v)}, has_acceleration_limits: true, max_acceleration: {round(v / 0.35, 2)}}}' for j, v in zip(arm.joints, arm.speeds, strict=True))
    return f"""# Written by "python -m yantra_sim.urdf {arm.model} moveit" from the simulator's own model. Do not edit.
/**:
  ros__parameters:
    robot_description_kinematics:
      arm: {{kinematics_solver: kdl_kinematics_plugin/KDLKinematicsPlugin, kinematics_solver_search_resolution: 0.005, kinematics_solver_timeout: 0.05, position_only_ik: {str(len(arm.joints) < 6).lower()}}}
    robot_description_planning:
      default_velocity_scaling_factor: 0.8
      default_acceleration_scaling_factor: 0.8
      joint_limits:
{limits}
        finger_left: {{has_velocity_limits: true, max_velocity: 0.1, has_acceleration_limits: true, max_acceleration: 0.5}}
    moveit_controller_manager: moveit_simple_controller_manager/MoveItSimpleControllerManager
    moveit_simple_controller_manager:
      controller_names: [arm_controller, gripper_controller]
      arm_controller: {{type: FollowJointTrajectory, action_ns: follow_joint_trajectory, default: true, joints: {json.dumps(arm.joints)}}}
      gripper_controller: {{type: ParallelGripperCommand, action_ns: gripper_cmd, default: true, joints: [finger_left]}}
    trajectory_execution: {{allowed_execution_duration_scaling: 1.5, allowed_goal_duration_margin: 1.5, allowed_start_tolerance: 0.02}}
    planning_pipelines: [ompl]
    default_planning_pipeline: ompl
    ompl:
      planning_plugins: [ompl_interface/OMPLPlanner]
      request_adapters: [default_planning_request_adapters/ResolveConstraintFrames, default_planning_request_adapters/ValidateWorkspaceBounds, default_planning_request_adapters/CheckStartStateBounds, default_planning_request_adapters/CheckStartStateCollision]
      response_adapters: [default_planning_response_adapters/AddTimeOptimalParameterization, default_planning_response_adapters/ValidateSolution, default_planning_response_adapters/DisplayMotionPath]
      planner_configs:
        connect: {{type: "geometric::RRTConnect"}}
      arm: {{default_planner_config: connect, planner_configs: [connect], longest_valid_segment_fraction: 0.002}}
"""


OPEN = 0.036  # half the distance between the open fingers


def mobile(name: str) -> Any:
    """The driver of a robot that moves about, not connected."""
    from .humanoid import HumanoidDriver
    from .mobile import RoverDriver
    from .quadruped import QuadrupedDriver
    driver = {"rover": RoverDriver, "quadruped": QuadrupedDriver, "humanoid": HumanoidDriver}[name]()
    driver.initialize(name, {})
    return driver


def main(name: str, what: str = "urdf") -> str:
    if name in cell.ARMS:
        return {"urdf": export, "control": control, "srdf": semantics, "controllers": controllers, "moveit": moveit}[what](cell.ARMS[name])
    return export_mobile(mobile(name).build(), name)


if __name__ == "__main__":
    import sys

    print(main(*sys.argv[1:]), end="")
