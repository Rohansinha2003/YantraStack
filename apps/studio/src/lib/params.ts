import type { Param, Params } from "./api.ts";
import { display, num, withUnit, type Units } from "./format.ts";

/** What stands in the fields of a form: always text, in the units a person chose. */
export type Form = Record<string, string | string[] | boolean>;

const isNumeric = (p: Param) => p.type !== "string" && p.type !== "boolean";
const size = (p: Param) => (p.type === "vector3" ? 3 : p.type === "numbers" ? (p.length ?? 0) : 1);
const clean = (v: number) => Number(v.toPrecision(12));
const scale = (p: Param, units: Units) => display(p.unit ?? "1", units);
const shown = (v: number, p: Param, units: Units) => { const { factor, digits } = scale(p, units); return String(Number((v * factor).toFixed(digits ?? 4))); };

/** Fields filled with earlier arguments or with defaults. */
export function fill(params: Params, units: Units, args: Record<string, unknown> = {}): Form {
  return Object.fromEntries(Object.entries(params).map(([name, p]) => {
    const given = args[name] ?? p.default, v = typeof given === "object" && given !== null && "value" in given ? given.value : given;
    if (p.type === "boolean") return [name, v === true];
    if (p.type === "numbers" && !p.length) return [name, Array.isArray(v) ? v.map((x) => shown(x as number, p, units)).join(", ") : ""];
    if (size(p) > 1) return [name, Array.from({ length: size(p) }, (_, i) => (Array.isArray(v) && typeof v[i] === "number" ? shown(v[i] as number, p, units) : ""))];
    return [name, typeof v === "number" ? shown(v, p, units) : typeof v === "string" ? v : ""];
  }));
}

const bound = (limit: number | number[] | null | undefined, i: number) => (Array.isArray(limit) ? limit[i] : limit ?? undefined);

/** The arguments as the runtime wants them: SI units, written out. Every problem is reported at its field. */
export function encode(params: Params, form: Form, units: Units, skip: ReadonlySet<string> = new Set(), needed: ReadonlySet<string> = new Set()): { args: Record<string, unknown>; problems: Record<string, string> } {
  const args: Record<string, unknown> = {}, problems: Record<string, string> = {};
  for (const [name, p] of Object.entries(params)) {
    if (skip.has(name)) continue;
    const raw = form[name], must = p.required === true || needed.has(name);
    if (p.type === "boolean") { if (raw === true || must) args[name] = raw === true; continue; }
    const texts = p.type === "numbers" && !p.length ? String(raw ?? "").split(/[\s,;]+/).filter(Boolean) : Array.isArray(raw) ? raw.map((t) => t.trim()) : [String(raw ?? "").trim()];
    if (texts.every((t) => t === "")) { if (must) problems[name] = "This is needed"; continue; }
    if (p.type === "string") { args[name] = texts[0]; continue; }
    const { factor, unit } = scale(p, units), values = texts.map((t) => (t === "" ? NaN : clean(Number(t.replace("−", "-")) / factor)));
    if (values.some((v) => !Number.isFinite(v))) { problems[name] = size(p) > 1 ? "Enter every number" : "Enter a number"; continue; }
    if (p.type === "integer" && !Number.isInteger(values[0])) { problems[name] = "Enter a whole number"; continue; }
    const wrong = values.findIndex((v, i) => v < (bound(p.min, i) ?? -Infinity) - 1e-9 || v > (bound(p.max, i) ?? Infinity) + 1e-9);
    if (wrong >= 0) {
      const say = (v: number | undefined) => withUnit(num(v! * factor), unit), low = bound(p.min, wrong), high = bound(p.max, wrong);
      problems[name] = `${size(p) > 1 ? `${"xyz"[wrong] ?? wrong + 1}: ` : ""}${low !== undefined && high !== undefined ? `Between ${say(low)} and ${say(high)}` : low !== undefined ? `At least ${say(low)}` : `At most ${say(high)}`}`;
      continue;
    }
    const value = p.type === "vector3" || p.type === "numbers" ? values : values[0]!;
    args[name] = isNumeric(p) && p.unit && p.unit !== "1" ? { value, unit: p.unit, ...(p.frame ? { frame: p.frame } : {}) } : value;
  }
  return { args, problems };
}

/** "−180 to 180°", or nothing when there are no limits. */
export function limitsOf(p: Param, units: Units): string {
  if (!isNumeric(p) || Array.isArray(p.min) || Array.isArray(p.max)) return "";
  const { factor, unit } = scale(p, units), say = (v: number) => num(v * factor);
  if (typeof p.min === "number" && typeof p.max === "number") return `${say(p.min)} to ${withUnit(say(p.max), unit)}`;
  if (typeof p.min === "number") return `at least ${withUnit(say(p.min), unit)}`;
  return typeof p.max === "number" ? `at most ${withUnit(say(p.max), unit)}` : "";
}
export const unitOf = (p: Param, units: Units) => (isNumeric(p) ? withUnit("", scale(p, units).unit).trim() : "");
