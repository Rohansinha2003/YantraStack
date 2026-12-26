/** The arithmetic behind the charts. */

/** The size of a round step (1, 2 or 5 times a power of ten) that cuts a span into about `count` parts. */
function stepOf(span: number, count: number): number {
  const rough = span / count, size = 10 ** Math.floor(Math.log10(rough));
  return [1, 2, 5, 10].map((m) => m * size).find((s) => s >= rough - rough * 1e-9)!;
}
const round = (v: number) => Number(v.toPrecision(12));

/** Round marks that cover a range. */
export function ticks(min: number, max: number, count = 4): number[] {
  if (!(max > min)) return [min];
  const step = stepOf(max - min, count), out: number[] = [];
  for (let v = Math.ceil(min / step - 1e-9) * step; v <= max + step * 1e-6; v += step) out.push(round(v));
  return out;
}

/** Digits that keep neighbouring marks of an axis apart. */
export const digitsFor = (step: number) => (step > 0 ? Math.min(6, Math.max(0, -Math.floor(Math.log10(step) + 1e-9))) : 0);

/** A range that shows changes without exaggerating noise: at least `span` wide, ending on round numbers. */
export function range(values: number[], span = 0, count = 4): [number, number] {
  let min = Math.min(...values), max = Math.max(...values);
  if (!Number.isFinite(min) || (Math.abs(min) < 1e-6 && Math.abs(max) < 1e-6 && !span)) return [0, 1];
  const wide = Math.max(max - min, span, Math.max(Math.abs(min), Math.abs(max)) * 0.02), middle = (min + max) / 2, positive = min >= 0;
  if (max - min < wide) { min = middle - wide / 2; max = middle + wide / 2; }
  if (positive && min < 0) { max -= min; min = 0; } // a quantity that is never negative has no negative axis
  // Wider limits can need a wider step, so this is repeated until the limits are marks themselves.
  for (let step = stepOf(max - min, count), last = 0; step !== last; last = step, step = stepOf(max - min, count)) [min, max] = [round(Math.floor(min / step + 1e-9) * step), round(Math.ceil(max / step - 1e-9) * step)];
  return [min, max];
}

const STEPS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800].map((s) => s * 1000);
export function timeTicks(from: number, to: number, count = 5): number[] {
  const step = STEPS.find((s) => (to - from) / s <= count) ?? STEPS.at(-1)!, offset = new Date(from).getTimezoneOffset() * 60_000, out: number[] = [];
  for (let t = Math.ceil((from - offset) / step) * step + offset; t <= to; t += step) out.push(t);
  return out;
}
export function timeLabel(at: number, spread: number): string {
  const d = new Date(at);
  if (spread > 2 * 86_400_000) return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", ...(spread < 300_000 ? { second: "2-digit" } : {}) });
}

export interface At { at: number; value: number }
/** Pieces of a series without its interruptions: a pause of several intervals is a gap, not a line. */
export function pieces<T extends At>(points: T[]): T[][] {
  if (points.length < 3) return points.length ? [points] : [];
  const steps = points.slice(1).map((p, i) => p.at - points[i]!.at).sort((a, b) => a - b), pause = Math.max(steps[Math.floor(steps.length / 2)]! * 4, 2500);
  const out: T[][] = [[points[0]!]];
  for (let i = 1; i < points.length; i++) (points[i]!.at - points[i - 1]!.at > pause ? out[out.push([]) - 1]! : out.at(-1)!).push(points[i]!);
  return out;
}

/** The point closest in time. The points are in order. */
export function nearest<T extends At>(points: T[], at: number): T | undefined {
  let low = 0, high = points.length - 1;
  while (low < high) { const mid = (low + high) >> 1; if (points[mid]!.at < at) low = mid + 1; else high = mid; }
  const a = points[low - 1], b = points[low];
  return a && b ? (at - a.at < b.at - at ? a : b) : b ?? a;
}
