"use client";

import { extend, useFrame, useThree, type ThreeElement, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { Line2 } from "three/addons/lines/Line2.js";
import { LineGeometry } from "three/addons/lines/LineGeometry.js";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import type { Body as BodyData, Geom, Poses, Scene, Vec3 } from "./model.ts";

extend({ Line2 });
declare module "@react-three/fiber" { interface ThreeElements { line2: ThreeElement<typeof Line2> } }

const UP = new THREE.Vector3(0, 0, 1);
/** MuJoCo's cylinders and capsules point along z, three's along y. */
const UPRIGHT = new THREE.Matrix4().makeRotationX(Math.PI / 2);

function geometry(g: Geom): THREE.BufferGeometry {
  const [a, b, c] = g.size;
  switch (g.type) {
    case "box": { const r = Math.min(a, b, c); return r > 0.002 ? new RoundedBoxGeometry(2 * a, 2 * b, 2 * c, 3, Math.min(r * 0.35, 0.004)) : new THREE.BoxGeometry(2 * a, 2 * b, 2 * c); }
    case "sphere": return new THREE.SphereGeometry(a, 40, 24);
    case "ellipsoid": return new THREE.SphereGeometry(1, 40, 24).scale(a, b, c);
    case "cylinder": return new THREE.CylinderGeometry(a, a, 2 * b, 56).applyMatrix4(UPRIGHT);
    case "capsule": return new THREE.CapsuleGeometry(a, 2 * b, 12, 40).applyMatrix4(UPRIGHT);
    case "plane": return new THREE.PlaneGeometry(2 * (a || 10), 2 * (b || 10));
    case "mesh": {
      const m = new THREE.BufferGeometry();
      m.setAttribute("position", new THREE.Float32BufferAttribute(g.vertices ?? [], 3));
      m.setIndex(g.faces ?? []);
      const flat = m.toNonIndexed(); // flat faces: the exported vertices carry no normals
      flat.computeVertexNormals();
      return flat;
    }
  }
}

function Shape({ geom, glow }: { geom: Geom; glow: boolean }) {
  const shape = useMemo(() => geometry(geom), [geom]);
  useEffect(() => () => shape.dispose(), [shape]);
  const [r, g, b, alpha] = geom.rgba, grey = Math.max(r, g, b) - Math.min(r, g, b) < 0.12;
  const color = useMemo(() => new THREE.Color().setRGB(r, g, b, THREE.SRGBColorSpace), [r, g, b]);
  return (
    <mesh geometry={shape} position={geom.position} quaternion={[geom.quaternion[1], geom.quaternion[2], geom.quaternion[3], geom.quaternion[0]]} castShadow receiveShadow>
      <meshStandardMaterial color={color} roughness={grey ? 0.42 : 0.55} metalness={grey ? 0.18 : 0} transparent={alpha < 1} opacity={alpha} side={geom.type === "mesh" ? THREE.DoubleSide : THREE.FrontSide} emissive={glow ? "#244fff" : "#000000"} emissiveIntensity={glow ? 0.55 : 0} />
    </mesh>
  );
}

const target = { p: new THREE.Vector3(), q: new THREE.Quaternion() };
export function Bodies({ scene, poses, chosen, frames, onChoose }: { scene: Scene; poses: Poses; chosen: string | null; frames?: { bodies: string[]; size: number } | undefined; onChoose: (name: string | null, point: Vec3) => void }) {
  const groups = useRef(new Map<string, THREE.Group>()), invalidate = useThree((s) => s.invalidate), placed = useRef(false);
  useEffect(() => { placed.current = false; const off = poses.on(() => invalidate()); invalidate(); return () => { off(); }; }, [poses, scene, invalidate]);
  useFrame((_, dt) => {
    if (!poses.rows.length) return;
    const part = poses.glide && placed.current ? 1 - Math.exp(-Math.min(dt, 0.1) * 30) : 1;
    let far = 0;
    poses.names.forEach((name, i) => {
      const group = groups.current.get(name), row = poses.rows[i];
      if (!group || !row) return;
      target.p.set(row[0]!, row[1]!, row[2]!);
      target.q.set(row[4]!, row[5]!, row[6]!, row[3]!);
      group.position.lerp(target.p, part);
      group.quaternion.slerp(target.q, part);
      far = Math.max(far, group.position.distanceTo(target.p), group.quaternion.angleTo(target.q));
    });
    placed.current = true;
    if (far > 1e-4) invalidate();
  });
  const press = (e: ThreeEvent<MouseEvent>, body: BodyData) => {
    if (e.delta > 4) return; // the end of a camera movement
    e.stopPropagation();
    onChoose(body.static ? null : body.name, e.point.toArray() as Vec3);
  };
  return scene.bodies.map((body) => (
    <group key={body.name} position={body.position} quaternion={[body.quaternion[1], body.quaternion[2], body.quaternion[3], body.quaternion[0]]} onClick={(e) => press(e, body)}
      ref={(g) => { if (g && !body.static) groups.current.set(body.name, g); else groups.current.delete(body.name); }}>
      {body.geoms.map((g, i) => (g.type === "plane" ? <Floor key={i} geom={g} /> : <Shape key={i} geom={g} glow={chosen === body.name} />))}
      {frames?.bodies.includes(body.name) && <Triad size={frames.size} />}
    </group>
  ));
}

const GRID = {
  vertex: "varying vec2 at; void main() { at = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
  fragment: `varying vec2 at; uniform vec3 color; uniform float cell; uniform float reach;
    float lines(float size, float width) { vec2 g = abs(fract(at / size - 0.5) - 0.5) / fwidth(at / size); return 1.0 - min(min(g.x, g.y) / width, 1.0); }
    void main() { float fade = 1.0 - smoothstep(0.35, 1.0, length(at) / reach); float a = max(lines(cell, 1.0) * 0.35, lines(cell * 5.0, 1.2) * 0.8) * fade; if (a < 0.004) discard; gl_FragColor = vec4(color, a);
      #include <colorspace_fragment>
    }`,
};
/** The ground: a grid that fades out, and the shadows on it. */
function Floor({ geom }: { geom: Geom }) {
  const small = Math.max(geom.size[0], geom.size[1]) <= 4 && geom.position[2] < 0, reach = small ? 2.6 : Math.max(geom.size[0], geom.size[1]) * 1.6;
  const color = useThemeColor("--view-grid");
  const uniforms = useMemo(() => ({ color: { value: new THREE.Color() }, cell: { value: small ? 0.1 : 0.5 }, reach: { value: reach } }), [small, reach]);
  uniforms.color.value.set(color);
  return (
    <group position={geom.position}>
      <mesh receiveShadow><planeGeometry args={[2 * reach, 2 * reach]} /><shadowMaterial transparent opacity={0.13} /></mesh>
      <mesh position={[0, 0, 0.001]}><planeGeometry args={[2 * reach, 2 * reach]} /><shaderMaterial transparent depthWrite={false} uniforms={uniforms} vertexShader={GRID.vertex} fragmentShader={GRID.fragment} /></mesh>
    </group>
  );
}

/** The current value of a CSS colour. The page redraws when the theme changes, and this with it. */
export function useThemeColor(name: string): string {
  const canvas = useThree((s) => s.gl.domElement);
  return getComputedStyle(canvas).getPropertyValue(name).trim() || "#888888";
}

export function Lights({ span }: { span: number }) {
  const light = useRef<THREE.DirectionalLight>(null);
  useEffect(() => {
    const c = light.current?.shadow.camera;
    if (!c) return;
    Object.assign(c, { left: -span, right: span, top: span, bottom: -span, near: 0.1, far: span * 6 });
    c.updateProjectionMatrix();
  }, [span]);
  return (
    <>
      <hemisphereLight args={["#ffffff", "#8794ab", 0.55]} position={[0, 0, 1]} />
      <directionalLight ref={light} position={[span * 0.9, -span * 1.1, span * 2.2]} intensity={2.1} castShadow shadow-mapSize={[2048, 2048]} shadow-bias={-0.0002} shadow-normalBias={0.004} />
    </>
  );
}

/** A line with the same width at every distance. Dashed is planned, solid is done. */
export function Path({ points, color, dashed, width = 2.5 }: { points: number[][]; color: string; dashed?: boolean; width?: number }) {
  const invalidate = useThree((s) => s.invalidate), paint = useThemeColor(color);
  const line = useMemo(() => {
    const flat = points.flatMap((p) => [p[0]!, p[1]!, p[2] ?? 0.02]);
    let length = 0;
    for (let i = 1; i < points.length; i++) length += Math.hypot(...[0, 1, 2].map((k) => (points[i]![k] ?? 0) - (points[i - 1]![k] ?? 0)));
    const dash = Math.max(length / 90, 0.006);
    const made = new Line2(new LineGeometry().setPositions(flat), new LineMaterial({ linewidth: width, dashed: dashed ?? false, dashSize: dash, gapSize: dash * 0.7, depthTest: true, transparent: true, opacity: 0.95 }));
    made.computeLineDistances();
    return made;
  }, [points, dashed, width]);
  useEffect(() => { invalidate(); return () => { line.geometry.dispose(); line.material.dispose(); }; }, [line, invalidate]);
  line.material.color.set(paint);
  return points.length > 1 ? <primitive object={line} renderOrder={2} /> : null;
}

export function Bounds({ bounds }: { bounds: Scene["bounds"] }) {
  const color = useThemeColor("--accent-line"), { min, max } = bounds;
  const line = useMemo(() => {
    const size = new THREE.Vector3(max[0] - min[0], max[1] - min[1], max[2] - min[2]), box = new THREE.BoxGeometry(size.x, size.y, size.z), dash = Math.max(size.x, size.y) / 70;
    const made = new THREE.LineSegments(new THREE.EdgesGeometry(box), new THREE.LineDashedMaterial({ dashSize: dash, gapSize: dash * 0.8, transparent: true, opacity: 0.8 }));
    box.dispose();
    made.position.set(min[0] + size.x / 2, min[1] + size.y / 2, min[2] + size.z / 2);
    made.computeLineDistances();
    return made;
  }, [min, max]);
  useEffect(() => () => { line.geometry.dispose(); (line.material as THREE.Material).dispose(); }, [line]);
  (line.material as THREE.LineDashedMaterial).color.set(color);
  return <primitive object={line} />;
}

/** The three axes of a coordinate frame: x red, y green, z blue, as everywhere in robotics. */
export function Triad({ size, position = [0, 0, 0], quaternion = [1, 0, 0, 0] }: { size: number; position?: Vec3; quaternion?: number[] }) {
  return (
    <group position={position} quaternion={[quaternion[1]!, quaternion[2]!, quaternion[3]!, quaternion[0]!]}>
      {([["#dc3c3d", [1, 0, 0]], ["#0aac23", [0, 1, 0]], ["#244fff", [0, 0, 1]]] as [string, Vec3][]).map(([color, axis]) => {
        const turn = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(...axis));
        return (
          <group key={color} quaternion={turn} renderOrder={3}>
            <mesh position={[0, size / 2, 0]}><cylinderGeometry args={[size * 0.022, size * 0.022, size, 10]} /><meshBasicMaterial color={color} depthTest={false} transparent /></mesh>
            <mesh position={[0, size * 1.06, 0]}><coneGeometry args={[size * 0.06, size * 0.17, 14]} /><meshBasicMaterial color={color} depthTest={false} transparent /></mesh>
          </group>
        );
      })}
    </group>
  );
}

/** A place with a size is a surface, one with a heading is where a vehicle stands, and any other is a point for a tool. */
export function PlaceMark({ position, size, heading }: { position: Vec3; size?: number[] | undefined; heading?: number | undefined }) {
  const color = useThemeColor("--accent-line"), stands = heading !== undefined;
  const line = useMemo(() => {
    const material = new THREE.LineBasicMaterial({ transparent: true, opacity: 0.9 }), shape = (points: Vec3[]) => new THREE.BufferGeometry().setFromPoints(points.map((p) => new THREE.Vector3(...p)));
    if (size) { const [w, d] = [size[0]! / 2, size[1]! / 2]; return new THREE.Line(shape([[-w, -d, 0], [w, -d, 0], [w, d, 0], [-w, d, 0], [-w, -d, 0]]), material); }
    if (!stands) return new THREE.LineSegments(shape([[-0.04, 0, 0], [0.04, 0, 0], [0, -0.04, 0], [0, 0.04, 0], [0, 0, -0.04], [0, 0, 0.04]]), material);
    const ring = Array.from({ length: 49 }, (_, i): Vec3 => [0.33 * Math.cos((i * Math.PI) / 24), 0.33 * Math.sin((i * Math.PI) / 24), 0]);
    return new THREE.Line(shape([...ring, [0.33, 0, 0], [0.46, 0, 0]]), material);
  }, [size, stands]);
  useEffect(() => () => { line.geometry.dispose(); (line.material as THREE.Material).dispose(); }, [line]);
  (line.material as THREE.LineBasicMaterial).color.set(color);
  return <primitive object={line} position={[position[0], position[1], position[2] + 0.002]} rotation={[0, 0, heading ?? 0]} />;
}

export function Dots({ points, z, size }: { points: [number, number][]; z: number; size: number }) {
  const color = useThemeColor("--series-3"), invalidate = useThree((s) => s.invalidate);
  const cloud = useMemo(() => new THREE.Points(new THREE.BufferGeometry(), new THREE.PointsMaterial({ sizeAttenuation: false, transparent: true })), []);
  useEffect(() => () => { cloud.geometry.dispose(); (cloud.material as THREE.Material).dispose(); }, [cloud]);
  useEffect(() => {
    cloud.geometry.dispose();
    cloud.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(points.flatMap((p) => [p[0], p[1], z]), 3));
    invalidate();
  }, [cloud, points, z, invalidate]);
  Object.assign(cloud.material, { size: size * devicePixelRatio });
  (cloud.material as THREE.PointsMaterial).color.set(color);
  return <primitive object={cloud} />;
}

/** An occupancy grid as a picture on the floor. */
export function FloorMap({ map }: { map: { resolution: { value: number }; origin: { value: number[] }; width: number; height: number; rows: string[] } }) {
  const color = useThemeColor("--ink"), { width: w, height: h } = map, cell = map.resolution.value;
  const texture = useMemo(() => {
    const data = new Uint8Array(w * h * 4), c = new THREE.Color(color);
    map.rows.forEach((row, y) => { for (let x = 0; x < w; x++) data.set([c.r * 255, c.g * 255, c.b * 255, row[x] === "1" ? 110 : 0], (y * w + x) * 4); });
    const made = new THREE.DataTexture(data, w, h);
    made.needsUpdate = true;
    return made;
  }, [map, color, w, h]);
  useEffect(() => () => texture.dispose(), [texture]);
  return <mesh position={[map.origin.value[0]! + (w * cell) / 2, map.origin.value[1]! + (h * cell) / 2, 0.004]}><planeGeometry args={[w * cell, h * cell]} /><meshBasicMaterial map={texture} transparent depthWrite={false} /></mesh>;
}

export { UP };
