"""The work cell and its arms, written for this project from simple shapes.

World frame: the centre of the table top, x along its length, z up, metres. The ``table`` frame
is the corner used by the first prototype, so its task files keep their meaning.
"""

from __future__ import annotations

from dataclasses import dataclass

WHITE, NAVY, BLUE, ORANGE, STEEL, GRAPHITE = "0.93 0.94 0.96 1", "0.05 0.09 0.17 1", "0.14 0.31 1 1", "1 0.39 0.12 1", "0.62 0.66 0.72 1", "0.24 0.27 0.33 1"
TABLE_ORIGIN = (-0.45, -0.30, 0.0)
BASE = (-0.35, 0.0)


@dataclass(frozen=True)
class Location:
    """A named place to put things: the centre of its top surface, its size, and free spots along x."""

    position: tuple[float, float, float]
    size: tuple[float, float]
    slots: tuple[float, ...]
    label: str


LOCATIONS = {
    "shelf_1": Location((-0.02, 0.175, 0.04), (0.24, 0.055), (0.0, 0.075, -0.075), "First shelf"),
    "shelf_2": Location((-0.02, 0.235, 0.08), (0.24, 0.055), (0.0, 0.075, -0.075), "Second shelf"),
    "tray": Location((0.25, -0.14, 0.004), (0.22, 0.14), (0.0, 0.07, -0.07), "Tray at the far end"),
}

# name -> (shape, half sizes in metres, start position, colour, mass in kg)
OBJECTS: dict[str, tuple[str, tuple[float, ...], tuple[float, float], str, float]] = {
    "orange_block": ("box", (0.02, 0.02, 0.02), (-0.15, -0.14), "0.98 0.42 0.10 1", 0.06),
    "red_box": ("box", (0.02, 0.03, 0.025), (-0.02, -0.15), "0.85 0.10 0.12 1", 0.09),
    "blue_block": ("box", (0.02, 0.02, 0.02), (-0.19, 0.13), "0.12 0.35 0.95 1", 0.06),
    "green_cylinder": ("cylinder", (0.018, 0.03), (0.08, -0.06), "0.10 0.62 0.30 1", 0.06),
}


@dataclass(frozen=True)
class Arm:
    model: str
    title: str
    body: str
    joints: tuple[str, ...]
    speeds: tuple[float, ...]  # rad/s or m/s
    actuators: str
    reach: str
    bounds: tuple[tuple[float, float, float], tuple[float, float, float]]
    home: tuple[float, ...]
    assets: str = ""
    gripper: bool = True


def hand(quat: str) -> str:
    """A parallel gripper. Its z axis points at the work and its fingers close along x."""
    def finger(side: str, sign: int) -> str:
        return f"""
      <body name="finger_{side}" pos="{sign * 0.042} 0 0" gravcomp="1">
        <joint name="finger_{side}" type="slide" axis="{-sign} 0 0" range="0 0.034" damping="8" armature="0.05"/>
        <geom name="finger_{side}" type="box" size="0.006 0.010 0.037" pos="0 0 0.071" rgba="{GRAPHITE}" mass="0.03"/>
        <geom name="pad_{side}" type="box" size="0.0015 0.010 0.016" pos="{-sign * 0.0055} 0 0.095" rgba="{BLUE}" mass="0.005" friction="1.4 0.05 0.002" condim="6" solref="0.004 1" solimp="0.95 0.99 0.001"/>
      </body>"""
    return f"""
    <body name="hand" quat="{quat}" gravcomp="1">
      <geom name="coupling" type="cylinder" size="0.026 0.008" pos="0 0 0.004" rgba="{STEEL}" mass="0.05"/>
      <geom name="palm" type="box" size="0.050 0.022 0.011" pos="0 0 0.022" rgba="{NAVY}" mass="0.2"/>
      <site name="tcp" pos="0 0 0.100" size="0.004" rgba="1 0.39 0.12 0"/>
      <camera name="wrist" pos="0 -0.045 0.01" quat="0 0.9962 0.0872 0" fovy="70"/>{finger("left", 1)}{finger("right", -1)}
    </body>"""


SIX_AXIS = Arm(
    "six-axis", "Six-axis arm, 0.66 m reach", f"""
  <body name="base" pos="{BASE[0]} {BASE[1]} 0">
    <geom name="foot" type="cylinder" size="0.080 0.012" pos="0 0 0.012" rgba="{GRAPHITE}"/>
    <geom name="pedestal" type="cylinder" size="0.064 0.028" pos="0 0 0.050" rgba="{WHITE}"/>
    <body name="link1" pos="0 0 0.08" gravcomp="1">
      <joint name="j1" axis="0 0 1" range="-2.9 2.9"/>
      <geom name="ring1" type="cylinder" size="0.060 0.006" pos="0 0 0.006" rgba="{BLUE}" mass="0.2"/>
      <geom name="turret" type="cylinder" size="0.058 0.045" pos="0 0 0.055" rgba="{WHITE}" mass="2.5"/>
      <geom name="shoulder" type="cylinder" size="0.052 0.058" pos="0 0 0.12" euler="1.5708 0 0" rgba="{WHITE}" mass="1.5"/>
      <body name="link2" pos="0 0 0.12" gravcomp="1">
        <joint name="j2" axis="0 1 0" range="-1.8 2.2"/>
        <geom name="cap2" type="cylinder" size="0.036 0.062" euler="1.5708 0 0" rgba="{NAVY}" mass="0.3"/>
        <geom name="upper_arm" type="capsule" fromto="0 0 0.05 0 0 0.29" size="0.039" rgba="{WHITE}" mass="2.2"/>
        <geom name="elbow" type="cylinder" size="0.044 0.050" pos="0 0 0.34" euler="1.5708 0 0" rgba="{WHITE}" mass="0.8"/>
        <body name="link3" pos="0 0 0.34" gravcomp="1">
          <joint name="j3" axis="0 1 0" range="-2.6 2.7"/>
          <geom name="cap3" type="cylinder" size="0.030 0.054" euler="1.5708 0 0" rgba="{NAVY}" mass="0.2"/>
          <geom name="forearm" type="capsule" fromto="0.04 0 0 0.15 0 0" size="0.033" rgba="{WHITE}" mass="1.0"/>
          <body name="link4" pos="0.17 0 0" gravcomp="1">
            <joint name="j4" axis="1 0 0" range="-3.0 3.0"/>
            <geom name="ring4" type="cylinder" size="0.032 0.005" pos="0.020 0 0" euler="0 1.5708 0" rgba="{BLUE}" mass="0.05"/>
            <geom name="wrist_tube" type="cylinder" size="0.030 0.045" pos="0.070 0 0" euler="0 1.5708 0" rgba="{WHITE}" mass="0.5"/>
            <body name="link5" pos="0.15 0 0" gravcomp="1">
              <joint name="j5" axis="0 1 0" range="-2.2 2.2"/>
              <geom name="wrist" type="cylinder" size="0.030 0.034" euler="1.5708 0 0" rgba="{WHITE}" mass="0.4"/>
              <body name="link6" pos="0.045 0 0" gravcomp="1">
                <joint name="j6" axis="1 0 0" range="-3.1 3.1"/>
                <geom name="flange" type="cylinder" size="0.026 0.012" pos="0 0 0" euler="0 1.5708 0" rgba="{STEEL}" mass="0.15"/>
                <body name="mount" pos="0.012 0 0">{hand("0 0.70710678 0 0.70710678")}</body>
              </body>
            </body>
          </body>
        </body>
      </body>
    </body>
  </body>""",
    ("j1", "j2", "j3", "j4", "j5", "j6"), (2.0, 1.6, 2.0, 3.0, 3.0, 3.5),
    "".join(f'<position name="{j}" joint="{j}" kp="{kp}" dampratio="1" forcerange="-{f} {f}"/>' for j, kp, f in
            (("j1", 3000, 150), ("j2", 4000, 150), ("j3", 3000, 100), ("j4", 600, 30), ("j5", 600, 30), ("j6", 300, 15))),
    "0.66 m from the shoulder to the wrist centre", ((-0.45, -0.40, 0.0), (0.45, 0.40, 0.75)), (0.0, -0.5, 0.8, 0.0, 1.2708, 0.0))

SCARA = Arm(
    "scara", "SCARA arm, 0.50 m reach", f"""
  <body name="base" pos="{BASE[0]} {BASE[1]} 0">
    <geom name="foot" type="cylinder" size="0.080 0.012" pos="0 0 0.012" rgba="{GRAPHITE}"/>
    <geom name="column" type="cylinder" size="0.052 0.176" pos="0 0 0.200" rgba="{WHITE}"/>
    <body name="link1" pos="0 0 0.420" gravcomp="1">
      <joint name="shoulder" axis="0 0 1" range="-2.4 2.4"/>
      <geom name="ring1" type="cylinder" size="0.054 0.005" pos="0 0 -0.036" rgba="{BLUE}" mass="0.1"/>
      <geom name="arm1" type="capsule" fromto="0 0 0 0.28 0 0" size="0.034" rgba="{WHITE}" mass="2.0"/>
      <geom name="cap1" type="cylinder" size="0.030 0.037" rgba="{NAVY}" mass="0.2"/>
      <body name="link2" pos="0.28 0 -0.066" gravcomp="1">
        <joint name="elbow" axis="0 0 1" range="-2.8 2.8"/>
        <geom name="arm2" type="capsule" fromto="0 0 0 0.22 0 0" size="0.028" rgba="{WHITE}" mass="1.2"/>
        <geom name="ring2" type="cylinder" size="0.031 0.004" pos="0 0 0.030" rgba="{BLUE}" mass="0.05"/>
        <body name="quill" pos="0.22 0 0" gravcomp="1">
          <joint name="lift" type="slide" axis="0 0 -1" range="0 0.215"/>
          <geom name="rod" type="cylinder" size="0.012 0.135" pos="0 0 0.105" rgba="{STEEL}" mass="0.3" contype="0" conaffinity="0"/>
          <body name="spindle" gravcomp="1">
            <joint name="wrist" axis="0 0 -1" range="-3.1 3.1"/>
            <geom name="chuck" type="cylinder" size="0.018 0.004" pos="0 0 -0.030" rgba="{GRAPHITE}" mass="0.05" contype="0" conaffinity="0"/>
            <body name="mount" pos="0 0 -0.034">{hand("0 1 0 0")}</body>
          </body>
        </body>
      </body>
    </body>
  </body>""",
    ("shoulder", "elbow", "lift", "wrist"), (2.5, 2.8, 0.45, 4.0),
    "".join(f'<position name="{j}" joint="{j}" kp="{kp}" dampratio="1" forcerange="-{f} {f}"/>' for j, kp, f in
            (("shoulder", 2000, 100), ("elbow", 1200, 60), ("lift", 6000, 200), ("wrist", 200, 15))),
    "0.10 m to 0.50 m around its base", ((-0.45, -0.30, 0.0), (0.15, 0.30, 0.22)), (-0.87, 2.67, 0.0, 1.8))

GANTRY = Arm(
    "gantry", "Cartesian gantry, 0.66 x 0.48 m", f"""
  <body name="base">
    {"".join(f'<geom name="post{i}" type="box" size="0.018 0.018 0.24" pos="{x} {y} 0.20" rgba="{GRAPHITE}"/>' for i, (x, y) in enumerate(((-0.42, -0.36), (0.44, -0.36), (-0.42, 0.36), (0.44, 0.36))))}
    <geom name="rail_a" type="box" size="0.45 0.016 0.014" pos="0.01 -0.36 0.452" rgba="{STEEL}"/>
    <geom name="rail_b" type="box" size="0.45 0.016 0.014" pos="0.01 0.36 0.452" rgba="{STEEL}"/>
    <body name="bridge" pos="-0.096 0 0.49" gravcomp="1">
      <joint name="x" type="slide" axis="1 0 0" range="-0.30 0.40"/>
      <geom name="beam" type="box" size="0.026 0.375 0.022" rgba="{WHITE}" mass="3"/>
      <geom name="stripe" type="box" size="0.027 0.36 0.004" pos="0 0 0" rgba="{BLUE}" mass="0.1" contype="0" conaffinity="0"/>
      <body name="trolley" pos="0.052 0 0" gravcomp="1">
        <joint name="y" type="slide" axis="0 1 0" range="-0.25 0.25"/>
        <geom name="carriage" type="box" size="0.022 0.045 0.045" rgba="{NAVY}" mass="1"/>
        <body name="quill" pos="0.044 0 -0.170" gravcomp="1">
          <joint name="z" type="slide" axis="0 0 -1" range="0 0.21"/>
          <geom name="rod" type="box" size="0.013 0.013 0.17" pos="0 0 0.150" rgba="{STEEL}" mass="0.6"/>
          <body name="spindle" gravcomp="1">
            <joint name="wrist" axis="0 0 -1" range="-3.1 3.1"/>
            <geom name="chuck" type="cylinder" size="0.018 0.010" pos="0 0 -0.030" rgba="{GRAPHITE}" mass="0.05"/>
            <body name="mount" pos="0 0 -0.002">{hand("0 1 0 0")}</body>
          </body>
        </body>
      </body>
    </body>
  </body>""",
    ("x", "y", "z", "wrist"), (0.6, 0.6, 0.45, 4.0),
    "".join(f'<position name="{j}" joint="{j}" kp="{kp}" dampratio="1" forcerange="-{f} {f}"/>' for j, kp, f in
            (("x", 9000, 300), ("y", 7000, 250), ("z", 6000, 200), ("wrist", 200, 15))),
    "the whole table", ((-0.30, -0.25, 0.0), (0.40, 0.25, 0.22)), (-0.28, 0.0, 0.0, 0.0))

ARMS = {a.model: a for a in (SIX_AXIS, SCARA, GANTRY)}


def _object(name: str, shape: str, half: tuple[float, ...], position: tuple[float, float, float], colour: str, mass: float) -> str:
    size = " ".join(map(str, half))
    return (f'<body name="{name}" pos="{position[0]} {position[1]} {position[2]}"><freejoint name="{name}"/>'
            f'<geom name="{name}" type="{shape}" size="{size}" rgba="{colour}" mass="{mass}" friction="1.0 0.02 0.001" condim="4" solref="0.004 1" solimp="0.95 0.99 0.001"/></body>')


def object_height(shape: str, half: tuple[float, ...]) -> float:
    return half[1] if shape == "cylinder" else half[2]


def scenery() -> str:
    s1, s2, tray = LOCATIONS["shelf_1"], LOCATIONS["shelf_2"], LOCATIONS["tray"]

    def step(name: str, at: Location) -> str:
        x, y, top = at.position
        return (f'<geom name="{name}" type="box" size="{at.size[0] / 2} {at.size[1] / 2} {top / 2}" pos="{x} {y} {top / 2}" rgba="0.80 0.83 0.87 1"/>'
                f'<geom name="{name}_edge" type="box" size="{at.size[0] / 2} 0.0015 0.004" pos="{x} {y - at.size[1] / 2 - 0.0005} {top - 0.005}" rgba="{BLUE}" contype="0" conaffinity="0"/>')
    legs = "".join(f'<geom name="leg{i}" type="box" size="0.02 0.02 0.355" pos="{x} {y} -0.395" rgba="{GRAPHITE}" contype="0" conaffinity="0"/>' for i, (x, y) in enumerate(((-0.42, -0.27), (0.42, -0.27), (-0.42, 0.27), (0.42, 0.27))))
    return f"""
    <light pos="0.4 -0.8 1.8" dir="-0.2 0.45 -0.9" diffuse="0.48 0.48 0.48" specular="0.15 0.15 0.15" castshadow="true"/>
    <light pos="-1 1 2" dir="0.4 -0.4 -0.8" diffuse="0.18 0.19 0.22" castshadow="false"/>
    <geom name="floor" type="plane" size="3 3 0.1" pos="0 0 -0.75" rgba="0.55 0.58 0.63 1"/>
    <geom name="table" type="box" size="0.45 0.30 0.02" pos="0 0 -0.02" rgba="0.86 0.88 0.91 1" friction="0.9 0.01 0.001"/>
    <geom name="mat" type="box" size="0.30 0.225 0.0005" pos="0.05 -0.03 -0.0003" rgba="0.74 0.78 0.83 1" contype="0" conaffinity="0"/>{legs}
    {step("shelf_1", s1)}{step("shelf_2", s2)}
    <geom name="tray" type="box" size="{tray.size[0] / 2} {tray.size[1] / 2} 0.002" pos="{tray.position[0]} {tray.position[1]} 0.002" rgba="0.30 0.36 0.46 1"/>
    <camera name="overview" pos="0 -1.20 0.92" xyaxes="1 0 0 0 0.585 0.811" fovy="42"/>
    <camera name="top" pos="0 0 1.10" xyaxes="1 0 0 0 1 0" fovy="42"/>"""


def workcell(arm: Arm | None, objects: dict[str, tuple[str, tuple[float, ...], tuple[float, float], str, float]] | None = None) -> str:
    """The complete model as MuJoCo XML. Without an arm it is the empty cell, for imported robots."""
    bodies = "".join(_object(n, s, h, (*p, object_height(s, h)), c, m) for n, (s, h, p, c, m) in (OBJECTS if objects is None else objects).items())
    grip = """
  <equality><joint joint1="finger_left" joint2="finger_right" solref="0.004 1"/></equality>
  <tendon><fixed name="grip"><joint joint="finger_left" coef="0.5"/><joint joint="finger_right" coef="0.5"/></fixed></tendon>"""
    return f"""<mujoco model="{arm.model if arm else 'cell'}">
  <compiler angle="radian" autolimits="true"/>
  <option timestep="0.002" integrator="implicitfast" cone="elliptic" impratio="10"/>
  <statistic center="0 0 0.1" extent="1.2"/>
  <visual><global offwidth="1280" offheight="960"/><map znear="0.05" zfar="6"/><quality shadowsize="2048"/><headlight ambient="0.22 0.22 0.24" diffuse="0.14 0.14 0.14" specular="0 0 0"/></visual>
  <default><joint damping="2" armature="0.02"/><geom solref="0.006 1"/></default>
  <asset>{arm.assets if arm else ''}</asset>
  <worldbody>{scenery()}{arm.body if arm else ''}
  {bodies}</worldbody>{grip if arm and arm.gripper else ''}
  <actuator>{arm.actuators if arm else ''}{'<position name="grip" tendon="grip" kp="900" kv="40" ctrlrange="0 0.034" forcerange="-25 25"/>' if arm and arm.gripper else ''}</actuator>
</mujoco>"""
