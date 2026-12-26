"use client";

import { RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/input";
import { Empty } from "@/components/ui/panel";
import { refresh, useAction, useCan, yantra } from "@/lib/api";
import { num } from "@/lib/format";
import { title, type Device } from "@/lib/words";
import { Operation, type Suggestions } from "./operation.tsx";
import { useWorkspace } from "./store.ts";

const SPEEDS = ["0.25", "0.5", "1", "2", "5", "10"] as const;

/** Changes to the simulated world: its speed, its objects and its faults. */
export function Environment({ device, suggest }: { device: Device; suggest: Suggestions }) {
  const can = useCan("operator"), clear = useWorkspace((s) => s.set), has = (name: string) => device.capabilities.find((c) => c.name === name);
  const run = useAction((v: { capability: string; args: Record<string, unknown> }) => yantra.post("/api/v1/tasks/run", { body: { device: device.id, ...v, simulation: true } }), { stale: ["devices", "query"] });
  const simulation = (device.status as { simulation?: { speed: number; time_s: number } } | null)?.simulation, speed = simulation?.speed ?? 1;
  if (!device.simulated) return <Empty title="This is a physical machine">Its surroundings cannot be changed from here.</Empty>;
  if (device.link !== "online") return <Empty title="Not connected">Connect the simulated machine to change its world.</Empty>;
  const forms = ["sim.place_object", "sim.push", "sim.set_battery", "sim.inject_fault"].flatMap((name) => has(name) ?? []);
  return (
    <div className="divide-y">
      {has("sim.set_speed") && <section className="grid gap-2 px-4 py-3">
        <h2 className="text-xs font-medium text-ink-2">Speed</h2>
        <Segmented label="Simulation speed" value={(SPEEDS as readonly string[]).includes(String(speed)) ? (String(speed) as (typeof SPEEDS)[number]) : "1"} onChange={(v) => can && run.mutate({ capability: "sim.set_speed", args: { speed: Number(v) } }, { onSuccess: () => setTimeout(() => void refresh("devices"), 1200) })} options={SPEEDS.map((v) => ({ value: v, label: `${v}×` }))} />
        <p className="text-xs text-ink-3">{speed === 1 ? "Real time." : `${num(speed)} times real time.`} The physics takes the same steps at every speed.</p>
      </section>}
      {has("sim.reset") && <section className="grid gap-2 px-4 py-3">
        <h2 className="text-xs font-medium text-ink-2">Start again</h2>
        <Button className="justify-self-start" disabled={!can} busy={run.isPending && run.variables.capability === "sim.reset"} onClick={() => { clear({ path: null, chosen: null }); run.mutate({ capability: "sim.reset", args: {} }); }}><RotateCcw aria-hidden />Reset the world</Button>
        <p className="text-xs text-ink-3">Puts the robot and every object back where they started, and repairs all faults.</p>
      </section>}
      {forms.map((c) => <section key={c.name} className="grid gap-3 px-4 py-3"><div><h2 className="text-xs font-medium text-ink-2">{title(c.name)}</h2><p className="text-xs text-ink-3">{c.description}</p></div><Operation key={`${device.id}${c.name}`} device={device} capability={c} suggest={suggest} label={{ "sim.place_object": "Move the object", "sim.push": "Shove", "sim.inject_fault": "Apply", "sim.set_battery": "Set" }[c.name] ?? "Run"} /></section>)}
    </div>
  );
}
