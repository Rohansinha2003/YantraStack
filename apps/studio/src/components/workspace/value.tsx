"use client";

import { isQuantity, num, quantity } from "@/lib/format";
import { useUi } from "@/lib/store";
import { plain } from "@/lib/words";

/** Any value a driver sends, readable: quantities with their unit, names without underscores. */
export function Value({ value }: { value: unknown }) {
  const units = useUi((s) => s.units);
  if (value === null || value === undefined) return <span className="text-ink-3">none</span>;
  if (isQuantity(value)) return <span className="tabular font-mono text-xs">{Array.isArray(value.value) && value.value.length > 12 ? `${value.value.length} values` : quantity(value, units)}</span>;
  if (typeof value === "boolean") return <>{value ? "yes" : "no"}</>;
  if (typeof value === "number") return <span className="tabular font-mono text-xs">{num(value)}</span>;
  if (typeof value === "string") return <>{plain(value) || "none"}</>;
  if (Array.isArray(value)) return value.length > 12 || value.some((v) => typeof v === "object") ? <>{num(value.length)} entries</> : <>{value.map((v) => (typeof v === "number" ? num(v) : String(v))).join(", ") || "none"}</>;
  return <Values of={value as Record<string, unknown>} />;
}

/** Named values below each other. */
export function Values({ of, skip = [] }: { of: Record<string, unknown>; skip?: string[] }) {
  return (
    <dl className="grid grid-cols-[minmax(5.5rem,auto)_1fr] gap-x-3 gap-y-1">
      {Object.entries(of).filter(([name]) => !skip.includes(name)).map(([name, v]) => <div key={name} className="col-span-2 grid grid-cols-subgrid items-baseline"><dt className="text-ink-3">{plain(name)}</dt><dd className="min-w-0 break-words"><Value value={v} /></dd></div>)}
    </dl>
  );
}
