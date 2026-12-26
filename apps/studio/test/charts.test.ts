import { describe, expect, it } from "vitest";
import { standpoint, scanPoints, type Vec3 } from "@/components/viewport/model";
import { digitsFor, nearest, pieces, range, ticks, timeTicks } from "@/lib/chart";

describe("axes", () => {
  it("have round steps inside the range", () => {
    expect(ticks(0, 10)).toEqual([0, 5, 10]);
    expect(ticks(0.12, 0.31)).toEqual([0.15, 0.2, 0.25, 0.3]);
    expect(ticks(3, 3)).toEqual([3]);
  });
  it("do not exaggerate noise, and have no negative side for what is never negative", () => {
    const [low, high] = range([25, 25, 26], 10);
    expect(high - low).toBeGreaterThanOrEqual(10);
    expect([range([0, 0, 0]), range([0, 0.4])[0], range([1, 2, 3])[0]! >= 0]).toEqual([[0, 1], 0, true]);
    expect(range([-1, 1])[0]).toBeLessThanOrEqual(-1);
  });
  it("begin and end at a mark, also in small charts", () => {
    for (const count of [2, 4]) for (const values of [[21.3, 28.9], [0.4, 3.7], [-12, 5]]) {
      const [low, high] = range(values, 0, count), marks = ticks(low, high, count);
      expect([marks[0], marks.at(-1)]).toEqual([low, high]);
    }
  });
  it("have enough digits to tell neighbouring marks apart", () => {
    expect([5, 0.5, 0.02, 0].map(digitsFor)).toEqual([0, 1, 2, 0]);
  });
  it("mark whole minutes and hours", () => {
    const from = Date.UTC(2026, 0, 1, 10, 0, 7), marks = timeTicks(from, from + 3_600_000);
    expect(marks.length).toBeGreaterThan(2);
    expect(marks.every((t) => t % 60_000 === 0)).toBe(true);
  });
});

describe("series", () => {
  const at = (...times: number[]) => times.map((t) => ({ at: t * 1000, value: t }));
  it("are interrupted where nothing was measured", () => {
    expect(pieces(at(0, 1, 2, 60, 61, 62)).map((p) => p.length)).toEqual([3, 3]);
    expect(pieces(at(0, 1, 2, 3))).toHaveLength(1);
    expect(pieces([])).toEqual([]);
  });
  it("find the point under the pointer", () => {
    const points = at(0, 10, 20);
    expect([-5, 4, 6, 14, 99].map((t) => nearest(points, t * 1000)?.value)).toEqual([0, 0, 10, 10, 20]);
    expect(nearest([], 5)).toBeUndefined();
  });
});

describe("the camera", () => {
  const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], minus = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], unit = (a: Vec3): Vec3 => { const n = Math.hypot(...a); return [a[0] / n, a[1] / n, a[2] / n]; };
  const cross = (a: Vec3, b: Vec3): Vec3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const rooms: { min: Vec3; max: Vec3 }[] = [{ min: [-0.6, -0.4, 0], max: [0.9, 0.7, 0.9] }, { min: [-5, -4, 0], max: [5, 4, 1] }];
  it.each(rooms.flatMap((room) => (["home", "top", "front", "side"] as const).flatMap((view) => [0.6, 1.8].map((aspect) => ({ room, view, aspect })))))("sees every corner of $room.max from $view at $aspect", ({ room, view, aspect }) => {
    const fov = 40, { eye, target } = standpoint(room, view, aspect, fov), forward = unit(minus(target, eye)), right = unit(cross(forward, [0, 0, 1])), up = cross(right, forward), high = Math.tan((fov / 2) * (Math.PI / 180));
    for (let i = 0; i < 8; i++) {
      const p = minus([i & 1 ? room.max[0] : room.min[0], i & 2 ? room.max[1] : room.min[1], i & 4 ? room.max[2] : room.min[2]], eye), depth = dot(p, forward);
      expect(depth).toBeGreaterThan(0);
      expect(Math.abs(dot(p, up)) / depth).toBeLessThanOrEqual(high);
      expect(Math.abs(dot(p, right)) / depth).toBeLessThanOrEqual(high * aspect);
    }
  });
  it("draws a laser scan where the walls are", () => {
    const [ahead, left] = scanPoints({ ranges: { value: [2, 1, null] }, first_angle: { value: 0 }, step: { value: Math.PI / 2 }, range_max: { value: 8 } }, [1, 1], Math.PI / 2) as [[number, number], [number, number]];
    expect(ahead[0]).toBeCloseTo(1); expect(ahead[1]).toBeCloseTo(3);
    expect(left[0]).toBeCloseTo(0); expect(left[1]).toBeCloseTo(1);
    const [mounted] = scanPoints({ ranges: { value: [2] }, first_angle: { value: 0 }, step: { value: 0.1 }, range_max: { value: 8 } }, [1, 1], Math.PI / 2, [0.2, 0.1, 0.3]) as [[number, number]]; // the scanner sits in front of the middle, and to the left
    expect(mounted[0]).toBeCloseTo(0.9); expect(mounted[1]).toBeCloseTo(3.2);
  });
});
