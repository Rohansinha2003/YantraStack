import type { Place } from "@/lib/api";

export type Vec3 = [number, number, number];
export type Quat = [w: number, x: number, y: number, z: number];
export interface Geom { type: "plane" | "sphere" | "capsule" | "ellipsoid" | "cylinder" | "box" | "mesh"; size: Vec3; position: Vec3; quaternion: Quat; rgba: [number, number, number, number]; vertices?: number[]; faces?: number[] }
export interface Body { name: string; static: boolean; position: Vec3; quaternion: Quat; geoms: Geom[] }
/** What a device answers to the query "scene": every shape, in metres, with z pointing up. */
export interface Scene { unit: "m"; frame: string; bodies: Body[]; moving: string[]; cameras: string[]; bounds: { min: Vec3; max: Vec3 }; joints: string[]; locations: Record<string, Place>; /** The body that carries a robot around. */ follow?: string }
export interface Lidar { ranges: { value: (number | null)[] }; first_angle: { value: number }; step: { value: number }; range_max: { value: number } }

/** Where the moving bodies are: seven numbers each (x y z, w x y z). Read by the picture, written by live data or a replay. */
export class Poses {
  names: string[] = [];
  rows: number[][] = [];
  /** Live data arrives in steps, so the picture glides to it. A replay sets every frame itself. */
  glide = true;
  private readonly listeners = new Set<() => void>();

  set(names: string[], rows: number[][], glide = true) {
    this.names = names;
    this.rows = rows;
    this.glide = glide;
    for (const tell of this.listeners) tell();
  }
  of(name: string): number[] | undefined { return this.rows[this.names.indexOf(name)]; }
  on(listener: () => void): () => void { this.listeners.add(listener); return () => this.listeners.delete(listener); }
}

/** Points of a laser scan on the floor map. `mount` is where the scanner sits on the robot. */
export function scanPoints(scan: Lidar, base: [number, number], heading: number, mount: readonly number[] = [0, 0]): [number, number][] {
  const out: [number, number][] = [], [ahead, left] = [mount[0]!, mount[1]!], c = Math.cos(heading), s = Math.sin(heading), at = [base[0] + c * ahead - s * left, base[1] + s * ahead + c * left] as const;
  scan.ranges.value.forEach((r, i) => {
    if (r === null) return;
    const a = heading + scan.first_angle.value + i * scan.step.value;
    out.push([at[0] + r * Math.cos(a), at[1] + r * Math.sin(a)]);
  });
  return out;
}

/** A name shown at a point of the scene. `below` is where it may stand instead if another name is in the way. */
export interface Label { id: string; text: string; at: Vec3 | (() => Vec3 | undefined); below?: () => Vec3 | undefined; strong?: boolean }

/** A name on the screen: the middle of its object, the object's upper and lower edge, and half the width of the text. */
export interface Name { id: string; x: number; top: number; bottom?: number | undefined; half: number }
/** `y` is the lower edge of the name, `line` the length of a line from there to its object, and `way` the choice that was made. */
export interface Spot { x: number; y: number; line: number; way: number }
const HEIGHT = 21;
/** Finds room for names, the first ones first. A name belongs above its object. If another name is in the way it moves
 * aside a little, below the object, or further up with a line that leads back, and without any room it is left out. It
 * leaves the place it had `before` only for a better one with some room to spare, so that names do not jump to and fro. */
export function arrange(names: Name[], before: ReadonlyMap<string, Spot> = new Map()): Map<string, Spot> {
  const out = new Map<string, Spot>(), taken: { x: number; y: number; half: number }[] = [];
  for (const { id, x, top, bottom, half } of names) {
    const aside = half * 0.7, under = bottom === undefined ? undefined : { x, y: bottom + HEIGHT + 3, line: 0 };
    const ways = [{ x, y: top, line: 0 }, { x: x - aside, y: top, line: 0 }, { x: x + aside, y: top, line: 0 }, under, { x, y: top - 25, line: 25 }, { x, y: top - 50, line: 50 }];
    const way = ways.findIndex((w, i) => { const spare = before.get(id)?.way === i ? 0 : 3; return w && taken.every((t) => Math.abs(t.x - w.x) > t.half + half + spare || Math.abs(t.y - w.y) > HEIGHT + spare); });
    if (way < 0) continue;
    const spot = { ...ways[way]!, way };
    out.set(id, spot);
    taken.push({ x: spot.x, y: spot.y, half });
  }
  return out;
}

export type View = "home" | "top" | "front" | "side" | "follow";
const TOWARDS: Record<View, Vec3> = { home: [0.55, -1, 0.62], follow: [0.75, -1, 0.5], top: [0, -0.001, 1], front: [0, -1, 0.12], side: [1, 0, 0.12] };
const cross = (a: Vec3, b: Vec3): Vec3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const unit = (a: Vec3): Vec3 => { const n = Math.hypot(...a); return [a[0] / n, a[1] / n, a[2] / n]; };

/** The space around a robot that moves, for a picture that goes with it. */
export const around = ([x, y]: readonly number[]): Scene["bounds"] => ({ min: [x! - 0.75, y! - 0.75, 0], max: [x! + 0.75, y! + 0.75, 1.35] });

/** Where the camera stands so that every corner of the workspace is in the picture. */
export function standpoint(bounds: Scene["bounds"], view: View, aspect: number, fov: number): { eye: Vec3; target: Vec3 } {
  const { min, max } = bounds, flat = max[0] - min[0] > 4; // a floor plan rather than a table
  const back = unit(flat && view === "home" ? [0.28, -0.75, 0.95] : TOWARDS[view]), right = unit(cross([0, 0, 1], back)), up = cross(back, right);
  const high = Math.tan((fov / 2) * (Math.PI / 180)) * 0.9, wide = high * aspect;
  const corners = [0, 1, 2, 3, 4, 5, 6, 7].map((i): Vec3 => [i & 1 ? max[0] : min[0], i & 2 ? max[1] : min[1], i & 4 ? max[2] : min[2]]);
  let target: Vec3 = [(min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2], distance = 1;
  // Things nearby look larger, so the middle of the picture is not the middle of the room: move there step by step.
  for (let round = 0; round < 6; round++) {
    const seen = corners.map((c): Vec3 => { const p: Vec3 = [c[0] - target[0], c[1] - target[1], c[2] - target[2]]; return [dot(p, right), dot(p, up), dot(p, back)]; });
    distance = Math.max(...seen.map(([x, y, z]) => z + Math.max(Math.abs(x) / wide, Math.abs(y) / high)));
    const middle = (k: 0 | 1) => { const at = seen.map((p) => p[k] / (distance - p[2])); return ((Math.min(...at) + Math.max(...at)) / 2) * distance; };
    const [dx, dy] = [middle(0), middle(1)];
    target = target.map((v, i) => v + right[i]! * dx + up[i]! * dy) as Vec3;
  }
  return { target, eye: target.map((v, i) => v + back[i]! * distance) as Vec3 };
}
