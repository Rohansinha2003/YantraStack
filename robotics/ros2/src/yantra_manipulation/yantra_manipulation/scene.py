"""Shows MoveIt what YantraStack knows about the surroundings of an arm: fixed shapes, objects, and what the gripper holds."""

from __future__ import annotations

import math
import sys
from typing import Any

import rclpy
from geometry_msgs.msg import Point, Pose, Quaternion
from moveit_msgs.msg import (
    AllowedCollisionEntry,
    AllowedCollisionMatrix,
    AttachedCollisionObject,
    CollisionObject,
    PlanningScene,
    PlanningSceneComponents,
)
from moveit_msgs.srv import ApplyPlanningScene, GetPlanningScene
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from shape_msgs.msg import SolidPrimitive
from yantra_bridge.conversions import seen_from
from yantrastack import Robot, YantraError

Json = dict[str, Any]
HAND = ["hand", "finger_left", "finger_right", "tool"]


def pose(position: Any, quaternion: Any = (1, 0, 0, 0)) -> Any:
    x, y, z = map(float, position)
    w, i, j, k = map(float, quaternion)
    return Pose(position=Point(x=x, y=y, z=z), orientation=Quaternion(w=w, x=i, y=j, z=k))


def shapes(geom: Json) -> list[tuple[Any, Any]]:
    """A shape of YantraStack as primitives of ROS, with their poses. Sizes there are half sizes."""
    kind, size, p, q = geom["type"], [float(v) for v in geom["size"]], geom["position"], geom["quaternion"]
    if kind == "box":
        return [(SolidPrimitive(type=SolidPrimitive.BOX, dimensions=[2 * v for v in size]), pose(p, q))]
    if kind == "plane":  # a thick plate under it
        return [(SolidPrimitive(type=SolidPrimitive.BOX, dimensions=[2 * size[0], 2 * size[1], 0.1]), pose([p[0], p[1], p[2] - 0.05], q))]
    if kind == "sphere":
        return [(SolidPrimitive(type=SolidPrimitive.SPHERE, dimensions=[size[0]]), pose(p, q))]
    if kind == "ellipsoid":  # the sphere around it
        return [(SolidPrimitive(type=SolidPrimitive.SPHERE, dimensions=[max(size)]), pose(p, q))]
    if kind in ("cylinder", "capsule"):
        length = 2 * size[1] + (2 * size[0] if kind == "capsule" else 0)
        return [(SolidPrimitive(type=SolidPrimitive.CYLINDER, dimensions=[length, size[0]]), pose(p, q))]
    raise ValueError(f"The shape {kind} cannot be shown to MoveIt.")


def solid(body: Json, at: Any = None) -> Any:
    made = [part for geom in body["geoms"] for part in shapes(geom)]
    out = CollisionObject(id=body["name"], operation=CollisionObject.ADD, primitives=[a for a, _ in made], primitive_poses=[b for _, b in made])
    out.header.frame_id = "world"
    out.pose = at or pose(body["position"], body["quaternion"])
    return out


class Scene(Node):  # type: ignore[misc]
    """Keeps MoveIt's scene equal to what the device reports."""

    def __init__(self, name: str = "yantra_scene", device: str = "") -> None:
        super().__init__(name)
        self.robot = Robot.connect(device or self.declare_parameter("device", "sim-arm-01").value)
        self.get_scene = self.create_client(GetPlanningScene, "get_planning_scene")
        self.apply_scene = self.create_client(ApplyPlanningScene, "apply_planning_scene")
        self.held: str | None = None
        self.places: dict[str, Any] = {}

    def ask(self, client: Any, request: Any) -> Any:
        """Call a service of MoveIt. Repeated without an answer, because one can get lost while MoveIt starts; every call here may be repeated."""
        if client.wait_for_service(60):
            for _ in range(10):
                future = client.call_async(request)
                rclpy.spin_until_future_complete(self, future, timeout_sec=5)
                if future.done():
                    return future.result()
                client.remove_pending_request(future)
        raise YantraError("MOVEIT_UNREACHABLE", "MoveIt does not answer. Start it with: ros2 launch yantra_manipulation moveit.launch.py")

    def apply(self, scene: Any) -> None:
        scene.is_diff = scene.robot_state.is_diff = True
        if not self.ask(self.apply_scene, ApplyPlanningScene.Request(scene=scene)).success:
            raise YantraError("SCENE_REFUSED", "MoveIt did not accept the scene.")

    def collisions(self) -> Any:
        wanted = PlanningSceneComponents(components=PlanningSceneComponents.ALLOWED_COLLISION_MATRIX)
        return self.ask(self.get_scene, GetPlanningScene.Request(components=wanted)).scene.allowed_collision_matrix

    def allow(self, name: str, links: list[str], allowed: bool = True) -> None:
        """Let some links touch an object, or forbid it again."""
        old = self.collisions()
        names = list(old.entry_names) + [n for n in (name, *links) if n not in old.entry_names]
        table = [[old.entry_values[i].enabled[j] if i < len(old.entry_names) and j < len(old.entry_names) else False for j in range(len(names))] for i in range(len(names))]
        for link in links:
            i, j = names.index(name), names.index(link)
            table[i][j] = table[j][i] = allowed
        self.apply(PlanningScene(allowed_collision_matrix=AllowedCollisionMatrix(entry_names=names, entry_values=[AllowedCollisionEntry(enabled=row) for row in table])))

    def build(self) -> None:
        """The fixed surroundings, once. The arm stands on them, so its base may touch them."""
        links, scene = set(self.collisions().entry_names) | set(HAND), self.robot.query("scene")
        self.objects = self.robot.read("objects")["objects"]
        self.bodies = {b["name"]: b for b in scene["bodies"] if b["name"] in self.objects}
        around = [b for b in scene["bodies"] if b["name"] not in links and b["name"] not in self.objects]
        update = PlanningScene()
        update.world.collision_objects = [solid(b) for b in around]
        self.apply(update)
        for b in around:
            self.allow(b["name"], ["base"])
        self.refresh()

    def refresh(self) -> None:
        """Objects where they are now, and the one in the gripper fixed to the hand."""
        state = self.robot.read("objects", "tool")
        held, update = state["tool"].get("holding"), PlanningScene()
        for name, body in self.bodies.items():
            here = state["objects"][name]
            p, q = here["position"]["value"], here["orientation"]["value"]
            if name == self.held and name != held:  # it was put down
                update.robot_state.attached_collision_objects.append(AttachedCollisionObject(link_name="tool", object=CollisionObject(id=name, operation=CollisionObject.REMOVE)))
                self.places.pop(name, None)
            if name == held:
                if self.held != held:  # as seen from the tool, because the arm may already be on its way
                    in_hand = solid(body, pose(*seen_from(state["tool"]["position"]["value"], state["tool"]["orientation"]["value"], p, q)))
                    in_hand.header.frame_id = "tool"
                    update.robot_state.attached_collision_objects.append(AttachedCollisionObject(link_name="tool", touch_links=HAND, object=in_hand))
                continue
            if name not in self.places or math.dist(self.places[name], (*p, *q)) > 0.001:
                self.places[name] = (*p, *q)
                update.world.collision_objects.append(solid(body, pose(p, q)))
        self.held = held
        if update.world.collision_objects or update.robot_state.attached_collision_objects:
            self.apply(update)


def main() -> None:
    rclpy.init()
    try:
        node = Scene()
        node.build()
        node.get_logger().info(f"MoveIt knows the surroundings of {node.robot.id} and {len(node.bodies)} objects.")
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.5)
            node.refresh()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except YantraError as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
