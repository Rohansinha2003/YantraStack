/** How values are written. Nothing here changes data; conversions are for display only. */

export type Units = { angle: "deg" | "rad"; length: "mm" | "m" };
export interface Quantity { value: unknown; unit: string; frame?: string }

const SYMBOLS: Record<string, string> = { degC: "°C", "N m": "N·m", "m/s^2": "m/s²", deg: "°", "%": "%", "1": "" };
export const symbol = (unit: string) => SYMBOLS[unit] ?? unit;

/** A number with a sensible number of digits and a real minus sign. */
export function num(value: number, digits?: number): string {
  if (!Number.isFinite(value)) return "–";
  const size = Math.abs(value);
  const places = digits ?? (size >= 100 || Number.isInteger(value) ? 0 : size >= 10 ? 1 : 2);
  const text = value.toLocaleString("en-US", { minimumFractionDigits: digits ?? 0, maximumFractionDigits: places });
  return /^-0(\.0+)?$/.test(text) ? text.slice(1) : text.replace("-", "−");
}

const DISPLAY: Record<string, (units: Units) => [unit: string, factor: number, digits: number]> = {
  rad: (u) => (u.angle === "deg" ? ["deg", 180 / Math.PI, 1] : ["rad", 1, 3]),
  "rad/s": (u) => (u.angle === "deg" ? ["°/s", 180 / Math.PI, 1] : ["rad/s", 1, 3]),
  m: (u) => (u.length === "mm" ? ["mm", 1000, 1] : ["m", 1, 4]),
};
/** The unit in which a person sees a value, and the factor from the stored one. */
export function display(unit: string, units: Units): { unit: string; factor: number; digits: number | undefined } {
  const found = DISPLAY[unit]?.(units);
  return found ? { unit: found[0], factor: found[1], digits: found[2] } : { unit, factor: 1, digits: undefined };
}

export function withUnit(text: string, unit: string): string {
  const s = symbol(unit);
  return s ? (s === "°" ? `${text}${s}` : `${text}\u202f${s}`) : text;
}

/** Any quantity the runtime sends, such as 5.01 V or a position. */
export function quantity(q: Quantity, units: Units, digits?: number): string {
  const d = display(q.unit, units);
  const one = (v: unknown) => (typeof v === "number" ? num(v * d.factor, digits ?? d.digits) : String(v ?? "–"));
  if (Array.isArray(q.value)) return withUnit(q.value.map(one).join(", "), d.unit);
  return withUnit(one(q.value), d.unit);
}

export function isQuantity(v: unknown): v is Quantity {
  return typeof v === "object" && v !== null && "value" in v && "unit" in v;
}

export function bytes(n: number): string {
  if (n < 1000) return `${Math.round(n)}\u202fB`;
  const step = Math.min(4, Math.floor(Math.log10(n) / 3));
  const value = n / 1000 ** step;
  return `${value.toFixed(value < 10 ? 1 : 0)}\u202f${["B", "kB", "MB", "GB", "TB"][step]}`;
}

/** Working memory is counted in powers of two: a computer sold with 8 GB has 8 GB. */
export function memory(n: number): string {
  const gb = n / 2 ** 30;
  return gb >= 1 ? `${gb.toFixed(1).replace(/\.0$/, "")}\u202fGB` : `${Math.round(n / 2 ** 20)}\u202fMB`;
}

export function duration(seconds: number): string {
  if (seconds < 1) return `${Math.round(seconds * 1000)}\u202fms`;
  if (seconds < 60) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)}\u202fs`;
  const m = Math.floor(seconds / 60);
  if (m < 60) return `${m}\u202fmin ${Math.round(seconds % 60)}\u202fs`;
  const h = Math.floor(m / 60);
  return h < 48 ? `${h}\u202fh ${m % 60}\u202fmin` : `${Math.floor(h / 24)} days ${h % 24}\u202fh`;
}

export const toDate = (at: string | number) => new Date(at);
export const clock = (at: string | number) => toDate(at).toLocaleTimeString("en-GB");
export function moment(at: string | number, now = Date.now()): string {
  const d = toDate(at), today = new Date(now);
  const day = d.toDateString() === today.toDateString() ? "" : `${d.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(d.getFullYear() === today.getFullYear() ? {} : { year: "numeric" }) })}, `;
  return `${day}${clock(at)}`;
}
export function ago(at: string | number, now = Date.now()): string {
  const s = Math.max(0, (now - toDate(at).getTime()) / 1000);
  if (s < 5) return "now";
  if (s < 60) return `${Math.floor(s)}\u202fs ago`;
  if (s < 3600) return `${Math.floor(s / 60)}\u202fmin ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}\u202fh ago`;
  const days = Math.floor(s / 86400);
  return days === 1 ? "yesterday" : `${days} days ago`;
}
export const plural = (n: number, one: string, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`;
