"""Importing robots from URDF, and exporting the built-in ones."""

import xml.etree.ElementTree as ET

import mujoco
import numpy as np
import pytest
from conftest import ROOT
from yantra_sim import cell, urdf
from yantra_sim.arm import ArmDriver
from yantrastack.driver import DriverError, Execution

TWO_JOINTS = """<robot name="two">
  <link name="base_link"><visual><geometry><cylinder radius="0.05" length="0.1"/></geometry><origin xyz="0 0 0.05"/></visual></link>
  <joint name="turn" type="revolute"><parent link="base_link"/><child link="arm"/><origin xyz="0 0 0.3"/><axis xyz="0 0 1"/><limit lower="-1" upper="2" effort="40" velocity="1.5"/></joint>
  <link name="arm"><inertial><mass value="1"/><inertia ixx="0.01" iyy="0.01" izz="0.01" ixy="0" ixz="0" iyz="0"/></inertial><collision><origin xyz="0.1 0 0"/><geometry><box size="0.2 0.04 0.04"/></geometry></collision></link>
  <joint name="slide" type="prismatic"><parent link="arm"/><child link="tip"/><origin xyz="0.2 0 0" rpy="0 3.14159265 0"/><axis xyz="0 0 1"/><limit lower="0" upper="0.1" effort="50" velocity="0.2"/></joint>
  <link name="tip"/>
</robot>"""


def model(arm):
    return mujoco.MjModel.from_xml_string(cell.workcell(arm, {}))


@pytest.mark.parametrize("name", list(cell.ARMS))
def test_exported_robots_come_back_with_the_same_kinematics(tmp_path, name):
    arm = cell.ARMS[name]
    path = tmp_path / "robot.urdf"
    path.write_text(urdf.export(arm, gripper=False))
    back = urdf.load(str(path), tool="tool", gripper=True, position=(0, 0, 0), home=arm.home)
    assert back.joints == arm.joints and back.speeds == pytest.approx(arm.speeds)
    models = [model(arm), model(back)]
    data = [mujoco.MjData(m) for m in models]
    random = np.random.default_rng(1)
    for _ in range(100):
        q = {j: random.uniform(*models[0].joint(j).range) for j in arm.joints}
        for m, d in zip(models, data, strict=True):
            for j, v in q.items():
                d.joint(j).qpos[0] = v
            mujoco.mj_kinematics(m, d)
        assert np.abs(data[0].site("tcp").xpos - data[1].site("tcp").xpos).max() < 1e-6
        assert np.abs(data[0].site("tcp").xmat - data[1].site("tcp").xmat).max() < 1e-6


ROS = ROOT / "robotics/ros2/src"
FILES = [(n, "urdf", "yantra_description/urdf/{}.urdf") for n in (*cell.ARMS, "rover", "quadruped", "humanoid")] + [
    (n, what, where) for n in cell.ARMS for what, where in (("control", "yantra_description/urdf/{}.control.xacro"), ("srdf", "yantra_manipulation/config/{}.srdf"), ("controllers", "yantra_manipulation/config/{}.controllers.yaml"), ("moveit", "yantra_manipulation/config/{}.moveit.yaml"))]


@pytest.mark.parametrize(("name", "what", "where"), FILES)
def test_the_files_for_ros_are_up_to_date(name, what, where):
    path = ROS / where.format(name.replace("-", "_"))
    assert path.read_text() == urdf.main(name, what), "Run scripts/generate.sh"


@pytest.mark.parametrize("name", ["rover", "quadruped", "humanoid"])
def test_a_robot_that_moves_about_is_described_completely(name):
    """Every joint, link and position in the file is the one of the physics model."""
    d = urdf.mobile(name)
    m = d.build()
    robot = ET.fromstring(urdf.main(name))
    root = int(m.jnt_bodyid[m.joint("robot").id])
    assert {j.get("name") for j in robot.findall("joint") if j.get("type") != "fixed"} == {m.joint(j).name for j in range(m.njnt) if m.body_rootid[m.jnt_bodyid[j]] == root and m.jnt_type[j] != mujoco.mjtJoint.mjJNT_FREE}
    assert sum(float(e.get("value")) for e in robot.iter("mass")) == pytest.approx(float(m.body_subtreemass[root]), rel=1e-6)
    assert not [e for e in robot.findall("link/visual/material/color") if float(e.get("rgba").split()[3]) == 0], "invisible helper shapes are not part of the picture"
    data, random = mujoco.MjData(m), np.random.default_rng(3)
    parent = {j.find("child").get("link"): j for j in robot.findall("joint")}
    names = {b: "base_link" if b == root else m.body(b).name for b in range(m.nbody) if m.body_rootid[b] == root}
    for _ in range(20):
        q = {}
        for j in range(m.njnt):
            if m.body_rootid[m.jnt_bodyid[j]] == root and m.jnt_type[j] != mujoco.mjtJoint.mjJNT_FREE:
                q[m.joint(j).name] = data.qpos[m.jnt_qposadr[j]] = random.uniform(*(m.jnt_range[j] if m.jnt_limited[j] else (-3, 3)))
        mujoco.mj_kinematics(m, data)

        def place(link):
            if link == "base_link":
                return np.eye(4)
            joint = parent[link]
            origin, moved = joint.find("origin"), np.eye(4)
            moved[:3, 3] = [float(v) for v in origin.get("xyz").split()]
            turn = np.zeros(9)
            mujoco.mju_quat2Mat(turn, urdf.quaternion(np.array([float(v) for v in origin.get("rpy").split()])))
            moved[:3, :3] = turn.reshape(3, 3)
            if joint.get("type") != "fixed":
                quat = np.zeros(4)
                mujoco.mju_axisAngle2Quat(quat, np.array([float(v) for v in joint.find("axis").get("xyz").split()]), q[joint.get("name")])
                mujoco.mju_quat2Mat(turn, quat)
                spin = np.eye(4)
                spin[:3, :3] = turn.reshape(3, 3)
                moved = moved @ spin
            return place(joint.find("parent").get("link")) @ moved

        base = data.xmat[root].reshape(3, 3)
        for b, link in names.items():
            at = place(link)
            assert np.abs(base @ at[:3, 3] + data.xpos[root] - data.xpos[b]).max() < 1e-6, link
            assert np.abs(base @ at[:3, :3] - data.xmat[b].reshape(3, 3)).max() < 1e-6, link


def test_moveit_checks_every_pair_of_links_that_can_touch():
    """The table may only leave out pairs that are neighbours or never touched in the samples."""
    robot = ET.fromstring(urdf.main("six-axis", "srdf"))
    left_out = {(e.get("link1"), e.get("link2")): e.get("reason") for e in robot.findall("disable_collisions")}
    assert left_out["link1", "link2"] == "Adjacent" and left_out["finger_left", "finger_right"] == "Never"
    assert ("base", "link5") not in left_out and ("link1", "hand") not in left_out, "a folded arm can hit its own base"


def test_an_imported_arm_runs_the_same_task(tmp_path):
    path = tmp_path / "robot.urdf"
    path.write_text(urdf.export(cell.ARMS["six-axis"], gripper=False))
    d = ArmDriver()
    d.initialize("imported", {"model": "urdf", "urdf": str(path), "tool": "tool", "gripper": True, "speed": 0, "position": {"value": [0, 0, 0], "unit": "m", "frame": "world"}})
    d.connect()
    try:
        args = {"object_id": "red_box", "destination": "shelf_1"}
        plan = d.validate_command("arm.pick_and_place", args)
        assert plan["valid"], plan["issues"]
        assert d.execute(Execution("t", "arm.pick_and_place", args, plan["basis"]))["at"] == "shelf_1"
    finally:
        d.disconnect()


def test_a_simple_file_is_read_completely(tmp_path):
    path = tmp_path / "two.urdf"
    path.write_text(TWO_JOINTS)
    d = ArmDriver()
    d.initialize("two", {"model": "urdf", "urdf": str(path), "speed": 0})
    d.connect()
    try:
        names = [c["name"] for c in d.discover_capabilities()]
        assert "arm.move_joints" in names and "arm.pick_and_place" not in names, "a robot without a gripper must not claim to pick things up"
        params = next(c for c in d.discover_capabilities() if c["name"] == "arm.move_joints")["params"]
        assert params["turn"] == {"type": "number", "unit": "rad", "min": -1, "max": 2} and params["slide"]["unit"] == "m"
        d.execute(Execution("t", "arm.move_joints", {"turn": {"value": 1.0, "unit": "rad"}, "slide": {"value": 0.05, "unit": "m"}}))
        x, y, z = d.read_state(["tool"])["channels"]["tool"]["position"]["value"]
        # 0.2 m out along the turned arm, and 0.05 m down because the last frame is turned over.
        assert (x, y, z) == pytest.approx((cell.BASE[0] + 0.2 * np.cos(1), 0.2 * np.sin(1), 0.25), abs=0.002)
    finally:
        d.disconnect()


@pytest.mark.parametrize(("change", "says"), [
    (("two.urdf", "two.urdf.xacro"), "Expand the xacro file first"),
    (('type="revolute"', 'type="floating"'), "Only revolute"),
    (('<child link="tip"/>', '<child link="nothing"/>'), "does not exist"),
    (('<child link="tip"/>', '<child link="arm"/>'), "two parents"),
    (('lower="-1" upper="2"', 'lower="2" upper="-1"'), "lower limit below"),
    (('<box size="0.2 0.04 0.04"/>', '<mesh filename="package://a/arm.dae"/>'), "was not found"),
    (('<box size="0.2 0.04 0.04"/>', '<box size="0.2 0.04"/>'), "needs 3 finite numbers"),
    (('<box size="0.2 0.04 0.04"/>', '<box size="0.2 nan 0.04"/>'), "needs 3 finite numbers"),
    (("</robot>", ""), "cannot be read"),
])
def test_files_that_cannot_be_represented_are_refused_with_a_reason(tmp_path, change, says):
    old, new = change
    path = tmp_path / ("two.urdf" if old != "two.urdf" else new)
    path.write_text(TWO_JOINTS.replace(old, new))
    with pytest.raises(DriverError, match=says):
        urdf.load(str(path))


def test_collada_meshes_are_refused_by_name(tmp_path):
    (tmp_path / "arm.dae").write_text("x")
    path = tmp_path / "two.urdf"
    path.write_text(TWO_JOINTS.replace('<box size="0.2 0.04 0.04"/>', '<mesh filename="arm.dae"/>'))
    with pytest.raises(DriverError, match="STL and OBJ"):
        urdf.load(str(path))


def test_meshes_are_found_through_packages(tmp_path):
    mesh = tmp_path / "my_robot/meshes/arm.obj"
    mesh.parent.mkdir(parents=True)
    corners = [(x, y, z) for x in (0, 200) for y in (-20, 20) for z in (-20, 20)]
    faces = [(1, 2, 4), (1, 4, 3), (5, 7, 8), (5, 8, 6), (1, 5, 6), (1, 6, 2), (3, 4, 8), (3, 8, 7), (1, 3, 7), (1, 7, 5), (2, 6, 8), (2, 8, 4)]
    mesh.write_text("\n".join([f"v {x} {y} {z}" for x, y, z in corners] + [f"f {a} {b} {c}" for a, b, c in faces]))
    path = tmp_path / "my_robot/urdf/two.urdf"
    path.parent.mkdir()
    path.write_text(TWO_JOINTS.replace('<origin xyz="0.1 0 0"/><geometry><box size="0.2 0.04 0.04"/>', '<geometry><mesh filename="package://my_robot/meshes/arm.obj" scale="0.001 0.001 0.001"/>'))
    m = model(urdf.load(str(path)))
    d = mujoco.MjData(m)
    mujoco.mj_kinematics(m, d)
    g = int(np.nonzero(m.geom_type == mujoco.mjtGeom.mjGEOM_MESH)[0][0])
    corners = m.mesh_vert @ d.geom_xmat[g].reshape(3, 3).T + d.geom_xpos[g]  # MuJoCo turns meshes to their main axes
    assert np.ptp(corners, axis=0) == pytest.approx((0.2, 0.04, 0.04), abs=1e-5), "millimetres scaled to metres"
    assert corners.min(axis=0) == pytest.approx((cell.BASE[0], -0.02, 0.28), abs=1e-5)
