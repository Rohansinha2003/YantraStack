"use client";

import { useEffect, useMemo, useState } from "react";
import type { StateMessage } from "@yantrastack/sdk";
import { Button } from "@/components/ui/button";
import { Empty, Loading, Meter } from "@/components/ui/panel";
import type { Lidar } from "@/components/viewport/model";
import { useDeviceState } from "@/lib/api";
import { display, isQuantity, num, quantity, withUnit, type Quantity } from "@/lib/format";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import { plain, type Device } from "@/lib/words";
import { OperationActions, useOperation } from "./operation.tsx";
import { Value, Values } from "./value.tsx";

const HIDDEN = new Set(["poses", "objects", "joints", "sensors", "lidar", "battery"]), ALL: string[] = [];

/** Everything the machine reports about itself, live. */
export function MachineState({ device }: { device: Device }) {
  const state = useDeviceState(device.link === "online" ? device.id : null, ALL, 8), c = state?.channels as Record<string, any> | undefined;
  if (device.link !== "online") return <Empty title="Not connected">Connect the machine to see its state.</Empty>;
  if (!c) return <Loading>Waiting for values</Loading>;
  return (
    <div className="divide-y">
      {c["joints"] && Object.keys(c["joints"]).length > 0 && <Joints device={device} joints={c["joints"]} />}
      {c["battery"] && <Section title="Battery"><Battery battery={c["battery"]} /></Section>}
      {c["lidar"]?.ranges && <Section title="Laser scan"><Scan scan={c["lidar"]} /></Section>}
      {Object.entries(c).filter(([name]) => !HIDDEN.has(name)).map(([name, v]) => <Section key={name} title={plain(name).replace(/^./, (x) => x.toUpperCase())}>{isQuantity(v) ? <Value value={v} /> : <Values of={v as Record<string, unknown>} skip={["orientation"]} />}</Section>)}
      {c["sensors"] && <Section title="Sensors"><Sensors sensors={c["sensors"]} /></Section>}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="grid gap-2 px-4 py-3"><h2 className="text-xs font-medium text-ink-2">{title}</h2>{children}</section>;
}

type JointValues = Record<string, { value: number; unit: string; limits: [number, number] }>;
/** Where every joint is between its limits, and where it should go. */
function Joints({ device, joints }: { device: Device; joints: JointValues }) {
  const units = useUi((s) => s.units), [targets, setTargets] = useState<Record<string, number>>({}), move = device.capabilities.find((c) => c.name === "arm.move_joints"), op = useOperation(device, move), changed = Object.keys(targets), named = Object.keys(joints).some((name) => name.length > 4), Name = move ? "label" : "span";
  const finished = op.result?.ok === true;
  useEffect(() => { if (finished) setTargets({}); }, [finished]);
  return (
    <section className="grid gap-3 px-4 py-3">
      <h2 className="text-xs font-medium text-ink-2">Joints</h2>
      <ul className={cn("grid", named ? "gap-1" : "gap-2.5")}>
        {Object.entries(joints).map(([name, j]) => {
          const [low, high] = j.limits, d = display(j.unit, units), goal = targets[name], at = (v: number) => `${((v - low) / (high - low)) * 100}%`, say = (v: number) => withUnit(num(v * d.factor, d.digits ?? 2), d.unit);
          return (
            <li key={name} className={cn("grid items-center gap-2", named ? "grid-cols-[7.5rem_1fr_4.75rem]" : "grid-cols-[2rem_1fr_4.75rem]")}>
              <Name {...(move && { htmlFor: `joint-${name}` })} className={cn("text-xs", named ? "truncate text-ink-2" : "font-mono")}>{plain(name)}</Name>
              <div className="relative h-5">
                <div className="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded-full bg-line" />
                {low < 0 && high > 0 && <div className="absolute top-1/2 h-2.5 w-px -translate-y-1/2 bg-line-strong" style={{ left: at(0) }} />}
                <div className="absolute top-1/2 size-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-ink ring-2 ring-surface" style={{ left: at(j.value) }} title={`Now at ${say(j.value)}`} />
                {move && <input id={`joint-${name}`} type="range" min={low} max={high} step={(high - low) / 400} value={goal ?? j.value} aria-label={`Target of ${name}`} aria-valuetext={say(goal ?? j.value)}
                  onChange={(e) => { setTargets({ ...targets, [name]: Number(e.target.value) }); op.reset(); }} className={cn("slider slider-bare absolute inset-0 w-full", goal === undefined && "slider-idle")} />}
              </div>
              <span className="tabular text-right font-mono text-xs">{goal === undefined ? say(j.value) : <span className="text-accent-ink">{say(goal)}</span>}</span>
            </li>
          );
        })}
      </ul>
      {move && changed.length > 0 && <>
        <OperationActions device={device} capability={move} op={op} label="Move joints" args={() => Object.fromEntries(changed.map((name) => [name, { value: Number(targets[name]!.toFixed(5)), unit: joints[name]!.unit }]))} />
        <Button size="sm" variant="ghost" className="justify-self-start" onClick={() => { setTargets({}); op.reset(); }}>Forget the targets</Button>
      </>}
      {move && changed.length === 0 && <p className="text-xs text-ink-3">Drag a joint to choose where it should go. Nothing moves until you run it.</p>}
    </section>
  );
}

function Battery({ battery }: { battery: Record<string, unknown> }) {
  const charge = (battery["charge"] as Quantity | undefined)?.value as number | undefined, low = charge !== undefined && charge < 15;
  return <div className="grid gap-2">{charge !== undefined && <><div className="flex items-baseline justify-between"><span className="text-xl font-semibold">{num(charge, 0)}{"\u202f"}%</span><span className="text-ink-2">{battery["charging"] ? "Charging" : low ? "Low" : "In use"}</span></div><Meter value={charge / 100} tone={low ? "crit" : charge < 30 ? "warn" : "accent"} label="Battery charge" /></>}<Values of={battery} skip={["charge", "charging"]} /></div>;
}

/** Sensor values, each with an honest word about how good it is. */
export function Sensors({ sensors }: { sensors: Record<string, Quantity & { quality?: string; uncertainty?: number }> }) {
  const units = useUi((s) => s.units);
  return (
    <ul className="grid gap-1">{Object.entries(sensors).map(([name, s]) => (
      <li key={name} className="flex items-baseline justify-between gap-3"><span className="truncate text-ink-2">{plain(name)}</span>
        <span className="flex items-baseline gap-2 whitespace-nowrap"><span className="tabular font-mono text-xs">{quantity(s, units)}{s.uncertainty ? ` ±\u202f${num(s.uncertainty)}` : ""}</span>{s.quality && <span className="text-xs text-ink-3">{s.quality}</span>}</span></li>
    ))}</ul>
  );
}

/** The scan from above, with the robot in the middle and its nose to the right. */
function Scan({ scan }: { scan: Lidar }) {
  const size = 280, middle = size / 2, reach = scan.range_max.value, r = middle - 14, units = useUi((s) => s.units);
  const nearest = useMemo(() => Math.min(...scan.ranges.value.filter((v): v is number => v !== null)), [scan]);
  const step = reach > 5 ? 2 : 1, rings = Array.from({ length: Math.floor(reach / step) }, (_, i) => (i + 1) * step);
  return (
    <figure className="grid gap-1.5">
      <svg viewBox={`0 0 ${size} ${size}`} className="w-full max-w-72 justify-self-center" role="img" aria-label={`Distances around the robot. The nearest obstacle is ${num(nearest)} metres away.`}>
        {rings.map((m) => <g key={m}><circle cx={middle} cy={middle} r={(m / reach) * r} fill="none" stroke="var(--grid)" /><text x={middle + 3} y={middle - (m / reach) * r - 3} className="fill-ink-3 font-mono text-[10px]">{m} m</text></g>)}
        <line x1={middle} y1={middle} x2={size - 6} y2={middle} stroke="var(--axis)" />
        {scan.ranges.value.map((v, i) => { if (v === null) return null; const a = scan.first_angle.value + i * scan.step.value; return <circle key={i} cx={middle + (v / reach) * r * Math.cos(a)} cy={middle - (v / reach) * r * Math.sin(a)} r={1.8} fill="var(--series-3)" />; })}
        <path d={`M${middle + 7} ${middle}l-11 -6v12z`} fill="var(--ink)" />
      </svg>
      <figcaption className="text-xs text-ink-3">{Number.isFinite(nearest) ? `Nearest obstacle ${quantity({ value: nearest, unit: "m" }, units, units.length === "mm" ? 0 : 2)}` : "Nothing in range"}</figcaption>
    </figure>
  );
}
export type { StateMessage };
