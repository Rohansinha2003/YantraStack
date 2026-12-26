import { InvalidArguments } from "./errors.ts";

/** A physical quantity as every part of YantraStack exchanges it. Nothing converts units on its own. */
export interface Quantity<T extends number | number[] = number | number[]> {
  value: T;
  unit: string;
  frame?: string;
}

const UNITS: Record<string, [dimension: string, factor: number]> = {
  m: ["length", 1], cm: ["length", 0.01], mm: ["length", 0.001],
  rad: ["angle", 1], deg: ["angle", Math.PI / 180],
  "m/s": ["speed", 1], "mm/s": ["speed", 0.001],
  "rad/s": ["turn rate", 1], "deg/s": ["turn rate", Math.PI / 180],
  s: ["time", 1], ms: ["time", 0.001],
};

function make<T extends number | number[]>(value: T, unit: string, frame?: string): Quantity<T> {
  return frame === undefined ? { value, unit } : { value, unit, frame };
}

export const metres = <T extends number | number[]>(value: T, frame?: string) => make(value, "m", frame);
export const millimetres = <T extends number | number[]>(value: T, frame?: string) => make(value, "mm", frame);
export const radians = <T extends number | number[]>(value: T) => make(value, "rad");
export const degrees = <T extends number | number[]>(value: T) => make(value, "deg");

/** Convert on purpose, for example `convert(millimetres([300, 0, 20], "world"), "m")`. */
export function convert<T extends number | number[]>(q: Quantity<T>, unit: string): Quantity<T> {
  if (q.unit === unit) return q;
  const here = UNITS[q.unit], there = UNITS[unit];
  if (!here || !there || here[0] !== there[0]) throw new InvalidArguments("UNIT_MISMATCH", `Cannot convert ${q.unit} to ${unit}.`);
  const one = (v: number) => Number(((v * here[1]) / there[1]).toFixed(12));
  return make((Array.isArray(q.value) ? q.value.map(one) : one(q.value as number)) as T, unit, q.frame);
}
