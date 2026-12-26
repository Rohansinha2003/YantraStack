"use client";

import { Crosshair } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Field, Input, Segmented, Select, Switch, type Option } from "@/components/ui/input";
import { Tooltip } from "@/components/ui/overlay";
import type { Param, Params } from "@/lib/api";
import { limitsOf, unitOf, type Form } from "@/lib/params";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import { capital, plain } from "@/lib/words";

/** "object_id" is an "Object" to a person. */
const heading = (name: string) => capital(plain(name.replace(/_id$/, "")));
const choice = (name: string, p: Param | undefined) => (p?.type === "string" || /position|point|target/.test(name) ? heading(name) : `${heading(name)} at a point`);

interface Props {
  params: Params; form: Form; onChange: (form: Form) => void; problems?: Record<string, string>;
  /** Groups of which exactly one argument is given, and which one is chosen in each. */
  groups?: string[][]; chosen?: string[]; onChoose?: (chosen: string[]) => void;
  /** Known values for a name, such as the objects on the table. */
  suggest?: Record<string, Option[]>;
  /** Lets a person point at a position in the picture. */
  onAim?: (name: string, param: Param) => void; aiming?: string | null;
}

/** Fields for the arguments that a driver or an application describes. */
export function ParamFields({ params, form, onChange, problems = {}, groups = [], chosen = [], onChoose, suggest = {}, onAim, aiming }: Props) {
  const grouped = new Set(groups.flat());
  const field = (name: string, needed = false) => <One key={name} name={name} param={params[name]!} needed={needed} value={form[name]} onChange={(v) => onChange({ ...form, [name]: v })} problem={problems[name]} options={suggest[name]} onAim={onAim} aiming={aiming === name} />;
  return (
    <div className="grid gap-3">
      {groups.map((group, i) => (
        <div key={group.join()} className="grid gap-1.5">
          {group.length > 1 && <Segmented label="How to say it" className="h-7 justify-self-start" value={chosen[i] ?? group[0]!} onChange={(v) => onChoose?.(groups.map((g, k) => (k === i ? v : chosen[k] ?? g[0]!)))} options={group.map((name) => ({ value: name, label: choice(name, params[name]) }))} />}
          {field(chosen[i] ?? group[0]!, true)}
        </div>
      ))}
      {Object.keys(params).filter((name) => !grouped.has(name)).map((name) => field(name))}
    </div>
  );
}

function One({ name, param: p, needed, value, onChange, problem, options, onAim, aiming }: { name: string; param: Param; needed: boolean; value: Form[string] | undefined; onChange: (value: Form[string]) => void; problem?: string | undefined; options?: Option[] | undefined; onAim?: Props["onAim"]; aiming: boolean }) {
  const units = useUi((s) => s.units), unit = unitOf(p, units), hint = [options && p.type === "string" ? "" : p.help, limitsOf(p, units)].filter(Boolean).join(". ");
  const list = p.enum?.map((v): Option => ({ value: String(v), label: plain(String(v)) })) ?? options;
  const text = (v: string, set: (v: string) => void, extra: object, tag?: string) => (
    <div className="relative min-w-0 flex-1">
      {tag && <span className="pointer-events-none absolute inset-y-0 left-2 grid place-items-center font-mono text-xs text-ink-3" aria-hidden>{tag}</span>}
      <Input value={v} onChange={(e) => set(e.target.value)} inputMode={p.type === "string" ? "text" : "decimal"} className={cn(p.type !== "string" && "tabular font-mono text-xs", tag && "pl-6", unit && !tag && "pr-10")} {...extra} />
      {unit && !tag && <span className="pointer-events-none absolute inset-y-0 right-2.5 grid place-items-center text-xs text-ink-3" aria-hidden>{unit}</span>}
    </div>
  );
  return (
    <Field label={<>{heading(name)}{p.required !== true && !needed && p.type !== "boolean" && p.default == null && <span className="font-normal text-ink-3"> optional</span>}{Array.isArray(value) && <span className="font-normal text-ink-3"> in {unit}{p.frame ? `, ${p.frame} frame` : ""}</span>}</>} hint={hint} error={problem}>
      {(ids) => p.type === "boolean" ? <Switch {...ids} checked={value === true} onCheckedChange={onChange} />
        : list ? <Select {...ids} value={String(value ?? "")} onChange={onChange} options={p.required || !p.enum ? list : [{ value: "", label: "As the driver decides" }, ...list]} />
        : Array.isArray(value) ? (
          <div className="flex gap-1.5">
            {value.map((v, i) => <div key={i} className="contents">{text(v, (t) => onChange(value.map((old, k) => (k === i ? t : old))), { ...(i === 0 ? ids : { "aria-invalid": ids["aria-invalid"] }), "aria-label": `${heading(name)} ${"xyz"[i] ?? i + 1}` }, "xyz"[i] ?? String(i + 1))}</div>)}
            {onAim && p.unit === "m" && <Tooltip text="Point at it in the picture"><Button size="icon" variant={aiming ? "primary" : "secondary"} aria-label={`Point at ${plain(name)} in the picture`} aria-pressed={aiming} onClick={() => onAim(name, p)}><Crosshair /></Button></Tooltip>}
          </div>
        ) : text(String(value ?? ""), onChange, ids)}
    </Field>
  );
}
