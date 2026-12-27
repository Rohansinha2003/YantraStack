import { describe, expect, it } from "vitest";
import { arrange, type Name } from "@/components/viewport/model";

const name = (id: string, x: number, top: number, more: Partial<Name> = {}): Name => ({ id, x, top, half: 30, ...more });
/** Two names cover each other when they are closer than a line of text and than their widths. */
const covers = (a: { x: number; y: number }, b: { x: number; y: number }, half = 30) => Math.abs(a.x - b.x) < 2 * half && Math.abs(a.y - b.y) < 21;

describe("names in the 3D view", () => {
  it("stand above their objects when there is room", () => {
    const spots = arrange([name("a", 100, 100), name("b", 300, 100)]);
    expect([...spots.values()]).toEqual([{ x: 100, y: 100, line: 0, way: 0 }, { x: 300, y: 100, line: 0, way: 0 }]);
  });

  it("move aside, below, and only then up with a line to their object", () => {
    const beside = arrange([name("a", 100, 100), name("b", 150, 100)]).get("b")!;
    expect(beside).toMatchObject({ x: 171, y: 100, line: 0 });
    const between = arrange([name("a", 100, 100), name("c", 190, 100), name("b", 145, 100, { bottom: 140 })]).get("b")!;
    expect(between).toMatchObject({ x: 145, y: 164, line: 0 });
    const place = arrange([name("a", 100, 100), name("c", 190, 100), name("b", 145, 100)]).get("b")!;
    expect(place).toMatchObject({ x: 145, y: 75, line: 25 });
  });

  it("are left out rather than put on top of each other", () => {
    const names = Array.from({ length: 9 }, (_, i) => name(`n${i}`, 100 + i, 100, { bottom: 130 })), spots = [...arrange(names).values()];
    expect(spots.length).toBeGreaterThan(3);
    expect(spots.length).toBeLessThan(9);
    for (const [i, a] of spots.entries()) for (const b of spots.slice(i + 1)) expect(covers(a, b)).toBe(false);
  });

  it("do not jump to and fro while something moves past", () => {
    let spots = arrange([name("a", 100, 100), name("b", 162, 100)]), changes = 0;
    const first = spots.get("b")!.way;
    for (let i = 0; i < 40; i++) {
      const next = arrange([name("a", 100, 100), name("b", 160.5 + (i % 2) * 1.5, 100)], spots);
      changes += Number(next.get("b")!.way !== spots.get("b")!.way);
      spots = next;
    }
    expect(first).toBe(2);
    expect(changes).toBe(0);
    expect(arrange([name("a", 100, 100), name("b", 170, 100)], spots).get("b")!.way).toBe(0);
  });
});
