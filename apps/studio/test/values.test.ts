import { describe, expect, it } from "vitest";
import type { Param } from "@/lib/api";
import { ago, bytes, duration, memory, num, quantity, type Units } from "@/lib/format";
import { encode, fill, limitsOf } from "@/lib/params";

const MM: Units = { length: "mm", angle: "deg" }, SI: Units = { length: "m", angle: "rad" };
const param = (p: Partial<Param>): Param => ({ type: "number", unit: null, frame: null, required: false, help: "", min: null, max: null, length: null, enum: null, default: null, ...p }) as Param;
const spaces = (text: string) => text.replaceAll("\u202f", " ");

describe("numbers for people", () => {
  it("shows as many digits as mean something, with a real minus sign", () => {
    expect([num(1234.5), num(12.345), num(1.2345), num(-0.0001), num(-3), num(NaN)]).toEqual(["1,235", "12.3", "1.23", "0", "−3", "–"]);
  });
  it("shows metres and radians in the units that were chosen", () => {
    expect(spaces(quantity({ value: 0.1234, unit: "m" }, MM))).toBe("123.4 mm");
    expect(spaces(quantity({ value: 0.1234, unit: "m" }, SI))).toBe("0.1234 m");
    expect(quantity({ value: Math.PI / 2, unit: "rad" }, MM)).toBe("90.0°"); // always the same digits, so that live values do not jump
    expect(spaces(quantity({ value: [0.1, 0, -0.25], unit: "m" }, MM))).toBe("100.0, 0.0, −250.0 mm");
    expect(spaces(quantity({ value: 24, unit: "degC" }, MM))).toBe("24 °C");
  });
  it("counts disks in thousands and memory in powers of two", () => {
    expect([bytes(999), bytes(1500), bytes(2.5e9)].map(spaces)).toEqual(["999 B", "1.5 kB", "2.5 GB"]);
    expect([memory(8 * 2 ** 30), memory(1.5 * 2 ** 30), memory(192 * 2 ** 20)].map(spaces)).toEqual(["8 GB", "1.5 GB", "192 MB"]);
  });
  it("shows durations and ages", () => {
    expect([0.12, 7.35, 42, 125, 7300, 300000].map((s) => spaces(duration(s)))).toEqual(["120 ms", "7.3 s", "42 s", "2 min 5 s", "2 h 1 min", "3 days 11 h"]);
    const now = 1e12;
    expect([1, 30, 600, 7200, 90000, 400000].map((s) => spaces(ago(now - s * 1000, now)))).toEqual(["now", "30 s ago", "10 min ago", "2 h ago", "yesterday", "4 days ago"]);
  });
});

describe("forms for arguments", () => {
  const params = { distance: param({ unit: "m", required: true, min: -2, max: 2 }), target: param({ type: "vector3", unit: "m", frame: "world", min: [-1, -1, 0], max: [1, 1, 1] }), times: param({ type: "integer", min: 1, default: 3 }), name: param({ type: "string" }), fast: param({ type: "boolean" }) };
  const filled = { distance: "500", target: ["100", "-200", "50"], times: "3", name: "", fast: false };

  it("sends SI units, written out, whatever is shown", () => {
    const wanted = { distance: { value: 0.5, unit: "m" }, target: { value: [0.1, -0.2, 0.05], unit: "m", frame: "world" }, times: 3 };
    expect(encode(params, filled, MM)).toEqual({ args: wanted, problems: {} });
    expect(encode(params, { ...filled, distance: "0.5", target: ["0.1", "-0.2", "0.05"] }, SI).args).toEqual(wanted);
  });
  it("explains every problem at its field", () => {
    const { problems } = encode(params, { distance: "9000", target: ["1", "", "3"], times: "2.5", name: "", fast: false }, MM);
    expect(spaces(problems["distance"]!)).toBe("Between −2,000 and 2,000 mm".replace("2,000 and", "2,000 mm and"));
    expect(problems["target"]).toBe("Enter every number");
    expect(problems["times"]).toBe("Enter a whole number");
    expect(encode(params, { ...filled, distance: " " }, MM).problems["distance"]).toBe("This is needed");
    expect(encode(params, { ...filled, target: ["0", "0", "-10"] }, MM).problems["target"]).toMatch(/^z: Between/);
  });
  it("accepts numbers at the limit in spite of rounding", () => {
    expect(encode({ a: param({ unit: "rad", min: -Math.PI, max: Math.PI }) }, { a: "180" }, MM).problems).toEqual({});
  });
  it("fills in defaults and earlier arguments, and reads them back unchanged", () => {
    expect(fill(params, MM)).toEqual({ distance: "", target: ["", "", ""], times: "3", name: "", fast: false });
    const args = { distance: { value: 0.5, unit: "m" }, target: { value: [0.1, -0.2, 0.05], unit: "m", frame: "world" }, times: 7, name: "x", fast: true };
    for (const units of [MM, SI]) expect(encode(params, fill(params, units, args), units).args).toEqual(args);
  });
  it("says what the limits are", () => {
    expect(spaces(limitsOf(params.distance, MM))).toBe("−2,000 to 2,000 mm");
    expect(limitsOf(params.name, MM)).toBe("");
  });
});
