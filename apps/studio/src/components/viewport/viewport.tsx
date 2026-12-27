"use client";

import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { useShade } from "@/components/shell/theme";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import { arrange, around, standpoint, type Label, type Name, type Poses, type Scene, type Spot, type Vec3, type View } from "./model.ts";
import { Bodies, Lights, UP } from "./parts.tsx";

const FOV = 32;

/** A room to reflect, made on this computer, so metal looks like metal. */
function Surroundings({ dark }: { dark: boolean }) {
  const { gl, scene, invalidate } = useThree();
  useEffect(() => {
    const maker = new THREE.PMREMGenerator(gl), room = new RoomEnvironment(), map = maker.fromScene(room, 0.04).texture;
    scene.environment = map;
    scene.environmentRotation.x = Math.PI / 2;
    invalidate();
    return () => { scene.environment = null; map.dispose(); maker.dispose(); room.dispose(); };
  }, [gl, scene, invalidate]);
  useEffect(() => { scene.environmentIntensity = dark ? 0.42 : 0.5; invalidate(); }, [dark, scene, invalidate]);
  return null;
}

function Eye({ scene, poses, view, still }: { scene: Scene; poses: Poses; view: { name: View; turn: number }; still: boolean }) {
  const { bounds } = scene, leader = view.name === "follow" ? scene.follow : undefined, spot = useRef<THREE.Vector3 | null>(null), step = useMemo(() => new THREE.Vector3(), []);
  const { camera, gl, invalidate, size } = useThree(), controls = useRef<OrbitControls | null>(null), flight = useRef<{ eye: THREE.Vector3; target: THREE.Vector3 } | null>(null), first = useRef(true);
  const aspect = size.width / Math.max(1, size.height), wide = Math.round(aspect * 10);
  useEffect(() => {
    camera.up.copy(UP);
    const c = new OrbitControls(camera, gl.domElement);
    Object.assign(c, { enableDamping: true, dampingFactor: 0.12, maxPolarAngle: Math.PI * 0.93, enabled: !still });
    const moved = () => invalidate(), stop = () => { flight.current = null; };
    c.addEventListener("change", moved);
    c.addEventListener("start", stop);
    controls.current = c;
    return () => { c.removeEventListener("change", moved); c.removeEventListener("start", stop); c.dispose(); };
  }, [camera, gl, invalidate, still]);
  useEffect(() => {
    const start = leader ? (poses.of(leader) ?? scene.bodies.find((b) => b.name === leader)?.position) : undefined;
    spot.current = start ? new THREE.Vector3(start[0], start[1], 0) : null;
    const { eye, target } = standpoint(start ? around(start) : bounds, start || view.name !== "follow" ? view.name : "home", wide / 10, FOV), far = Math.hypot(...eye.map((v, i) => v - target[i]!));
    Object.assign(controls.current!, { minDistance: far * 0.12, maxDistance: far * 3 });
    if (first.current) { camera.position.set(...eye); controls.current!.target.set(...target); controls.current!.update(); first.current = false; }
    else flight.current = { eye: new THREE.Vector3(...eye), target: new THREE.Vector3(...target) };
    invalidate();
  }, [scene, bounds, poses, leader, view, wide, camera, invalidate]);
  useFrame((_, dt) => {
    const c = controls.current, to = flight.current, now = leader && poses.of(leader);
    if (!c) return;
    if (now && spot.current) { // go with the robot, and leave the angle to the person who looks
      step.set(now[0]!, now[1]!, 0).sub(spot.current).multiplyScalar(1 - Math.exp(-Math.min(dt, 0.1) * 6));
      spot.current.add(step);
      for (const p of [camera.position, c.target, ...(to ? [to.eye, to.target] : [])]) p.add(step);
      if (step.length() > 1e-4) invalidate();
    }
    if (to) {
      const part = 1 - Math.exp(-Math.min(dt, 0.1) * 9);
      camera.position.lerp(to.eye, part);
      c.target.lerp(to.target, part);
      if (camera.position.distanceTo(to.eye) < 1e-3) flight.current = null; else invalidate();
    }
    c.update();
  });
  return null;
}

/** Writes label positions straight into the page, so that names stay sharp and React is not asked 60 times a second. */
function Labels({ labels, box, axes }: { labels: Label[]; box: React.RefObject<HTMLDivElement | null>; axes: React.RefObject<SVGSVGElement | null> }) {
  const { camera, size } = useThree(), v = useMemo(() => new THREE.Vector3(), []), widths = useRef(new Map<string, number>()), spots = useRef(new Map<string, Spot>());
  const ordered = useMemo(() => [...labels].sort((a, b) => Number(b.strong ?? false) - Number(a.strong ?? false)), [labels]);
  useFrame(() => {
    const names: Name[] = [], elements = new Map<string, HTMLElement>();
    for (const l of ordered) {
      const el = box.current?.querySelector<HTMLElement>(`[data-label="${CSS.escape(l.id)}"]`), at = typeof l.at === "function" ? l.at() : l.at;
      if (!el) continue;
      elements.set(l.id, el);
      if (!at || v.set(...at).project(camera).z >= 1 || Math.abs(v.x) >= 1.02 || Math.abs(v.y) >= 1.02) continue;
      const half = (widths.current.get(l.text) ?? widths.current.set(l.text, el.offsetWidth).get(l.text)!) / 2 + 2, x = ((v.x + 1) / 2) * size.width, top = ((1 - v.y) / 2) * size.height - 6, low = l.below?.();
      names.push({ id: l.id, x, top, half, bottom: low && ((1 - v.set(...low).project(camera).y) / 2) * size.height });
    }
    spots.current = arrange(names, spots.current);
    for (const [id, el] of elements) {
      const spot = spots.current.get(id);
      el.style.opacity = spot ? "1" : "0";
      if (!spot) continue;
      el.style.transform = `translate(-50%, -100%) translate(${spot.x}px, ${spot.y}px)`;
      el.style.setProperty("--line", `${spot.line}px`);
    }
    axes.current?.querySelectorAll<SVGGElement>("[data-axis]").forEach((g) => {
      const axis = Number(g.dataset["axis"]);
      v.set(axis === 0 ? 1 : 0, axis === 1 ? 1 : 0, axis === 2 ? 1 : 0).transformDirection(camera.matrixWorldInverse);
      g.querySelector("line")!.setAttribute("x2", String(v.x * 17));
      g.querySelector("line")!.setAttribute("y2", String(-v.y * 17));
      const t = g.querySelector("text")!;
      t.setAttribute("x", String(v.x * 24));
      t.setAttribute("y", String(-v.y * 24));
    });
  }, 1);
  useFrame(({ gl, scene, camera: c }) => gl.render(scene, c), 2); // a frame loop with priorities draws itself
  return null;
}

export interface ViewportProps {
  scene: Scene; poses: Poses; simulated: boolean; view?: { name: View; turn: number }; labels?: Label[]; chosen?: string | null; onChoose?: (name: string | null, point: Vec3) => void;
  /** Bodies whose coordinate frame is shown. It moves with them. */
  frames?: { bodies: string[]; size: number } | undefined;
  /** Picking a point: the next click is a position, not a selection. */
  aiming?: boolean; still?: boolean; className?: string; children?: ReactNode; overlay?: ReactNode;
}
const HOME = { name: "home" as View, turn: 0 };

export default function Viewport({ scene, poses, simulated, view = HOME, labels = [], chosen = null, frames, onChoose, aiming, still, className, children, overlay }: ViewportProps) {
  const box = useRef<HTMLDivElement>(null), axes = useRef<SVGSVGElement>(null), shade = useShade(), [lost, setLost] = useState(false);
  useUi((s) => s.theme);
  const span = Math.max(...scene.bounds.max.map((v, i) => v - scene.bounds.min[i]!)) * 0.75;
  if (lost) return <div className={cn("grid place-items-center text-ink-2", className)}><button type="button" className="text-accent-ink underline" onClick={() => setLost(false)}>The graphics processor stopped. Draw again</button></div>;
  return (
    <div className={cn("relative isolate overflow-hidden bg-linear-to-b from-(--view-top) to-(--view-bottom)", aiming && "cursor-crosshair", className)} data-testid="viewport" role="img" aria-label={`${simulated ? "Simulated" : "Physical"} machine in three dimensions`}>
      <Canvas key={shade} frameloop="demand" dpr={[1, 2]} shadows="percentage" gl={{ alpha: true, antialias: true, powerPreference: "high-performance" }} camera={{ fov: FOV, near: span / 200, far: span * 60, up: [0, 0, 1] }}
        onCreated={({ gl }) => { gl.toneMapping = THREE.ACESFilmicToneMapping; gl.toneMappingExposure = 1.05; gl.domElement.addEventListener("webglcontextlost", () => setLost(true)); }}
        onPointerMissed={(e) => { if (e.type === "click") onChoose?.(null, [NaN, NaN, NaN]); }}>
        <Eye scene={scene} poses={poses} view={view} still={still ?? false} />
        <Surroundings dark={shade === "dark"} />
        <Lights span={span} />
        <Bodies scene={scene} poses={poses} chosen={chosen} frames={frames} onChoose={onChoose ?? (() => {})} />
        {children}
        <Labels labels={labels} box={box} axes={axes} />
      </Canvas>
      <div ref={box} className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden>
        {labels.map((l) => <span key={l.id} data-label={l.id} className={cn("absolute top-0 left-0 rounded-sm px-1.5 py-0.5 text-xs whitespace-nowrap opacity-0 will-change-transform after:absolute after:top-full after:left-1/2 after:h-(--line) after:w-px after:bg-ink-3", l.strong ? "bg-accent text-white" : "bg-surface/85 text-ink-2 ring-1 ring-line")}>{l.text}</span>)}
      </div>
      <svg ref={axes} viewBox="-32 -32 64 64" className="pointer-events-none absolute bottom-3 left-3 size-16 font-mono text-[10px]" aria-hidden>
        {(["#dc3c3d", "#0aac23", "#5b7dff"] as const).map((color, i) => <g key={color} data-axis={i}><line x1="0" y1="0" x2="0" y2="0" stroke={color} strokeWidth="1.75" strokeLinecap="round" /><text textAnchor="middle" dominantBaseline="central" className="fill-ink-2">{"xyz"[i]}</text></g>)}
      </svg>
      {overlay}
    </div>
  );
}
