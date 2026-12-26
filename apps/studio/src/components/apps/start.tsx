"use client";

import { Play, Square } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import type { Schemas } from "@yantrastack/sdk";
import { ParamFields } from "@/components/machine/param-fields";
import { useNow } from "@/components/shell/hooks";
import { Button } from "@/components/ui/button";
import { Field, Select } from "@/components/ui/input";
import { Facts, Meter, Note, Panel } from "@/components/ui/panel";
import { refresh, useAction, useCan, useDevices, useDrivers, yantra, type App } from "@/lib/api";
import { duration, memory, plural } from "@/lib/format";
import { encode, fill } from "@/lib/params";
import { useUi } from "@/lib/store";
import { title, type Device } from "@/lib/words";

type Requires = Schemas["Requires"];
const covers = (pattern: string, name: string) => pattern === name || (pattern.endsWith(".*") && name.startsWith(pattern.slice(0, -1)));
/** Whether a machine has what an application needs. Before its first connection only its driver can tell what is possible: "maybe". */
export function fits(d: Device, needs: Requires, declared: string[] = []): "yes" | "maybe" | "no" {
  if (!needs.interfaces.every((i) => d.interfaces.includes(i))) return "no";
  if (needs.capabilities.every((c) => d.capabilities.some((x) => x.name === c))) return "yes";
  return !d.capabilities.length && d.link !== "online" && needs.capabilities.every((c) => declared.some((p) => covers(p, c))) ? "maybe" : "no";
}
/** Every machine, and the ones that an application can use, the certain ones first. */
export function useFitting(needs: Requires) {
  const all = useDevices().data ?? [], drivers = useDrivers().data, judged = all.map((device) => ({ device, sure: fits(device, needs, drivers?.find((x) => x.name === device.driver)?.capabilities) }));
  return { all, able: judged.filter((j) => j.sure !== "no").sort((a, b) => Number(b.sure === "yes") - Number(a.sure === "yes")) };
}
const PART: Record<string, string> = { Sensor: "sensors", Camera: "a camera", Battery: "a battery", RoboticArm: "an arm", MobileBase: "a mobile base", HumanoidRobot: "a humanoid body", Gripper: "a gripper", LiDAR: "a laser scanner", IMU: "an inertial unit" };
/** "a camera and Pick and place" */
export const needsOf = (needs: Requires) => [...needs.interfaces.map((i) => PART[i] ?? i), ...needs.capabilities.map((c) => `"${title(c)}"`)].join(" and ");

/** Arguments of applications are plain numbers in SI units; those of devices carry their unit. */
const bare = (args: Record<string, unknown>) => Object.fromEntries(Object.entries(args).map(([k, v]) => [k, typeof v === "object" && v !== null && "value" in v ? v.value : v]));

export function Start({ app }: { app: App }) {
  const operator = useCan("operator"), units = useUi((s) => s.units), { all, able } = useFitting(app.manifest.requires);
  const [wanted, setWanted] = useState(""), machine = (able.find((a) => a.device.id === wanted) ?? able.find((a) => a.device.link === "online") ?? able[0])?.device, params = app.manifest.args, [form, setForm] = useState(() => fill(params, units)), [problems, setProblems] = useState<Record<string, string>>({});
  const start = useAction((args: Record<string, unknown>) => yantra.post("/api/v1/apps/{name}/start", { path: { name: app.name }, body: { device: machine?.id ?? "", args } }), { stale: ["apps", "devices"], quiet: true });
  const submit = () => { const { args, problems: found } = encode(params, form, units); setProblems(found); if (!Object.keys(found).length) start.mutate(bare(args)); };
  if (app.run) return <Running app={app} run={app.run} />;
  return (
    <Panel title="Start">
      <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        {able.length ? <Field label="Machine" hint={all.length > able.length ? `${plural(all.length - able.length, "other machine")} without ${needsOf(app.manifest.requires)}` : undefined}>{(ids) => <Select {...ids} value={machine?.id ?? ""} onChange={setWanted} options={able.map(({ device: d, sure }) => ({ value: d.id, label: d.id, note: `${d.simulated ? "Simulated" : "Hardware"}${d.link === "online" ? "" : `, is connected${sure === "yes" ? "" : " and checked"} when it starts`}` }))} />}</Field>
          : <Note tone="warn" title="No machine fits">It needs {needsOf(app.manifest.requires) || "a machine"}. <Link className="text-accent-ink hover:underline" href="/devices/?add=1">Add a machine</Link></Note>}
        <ParamFields params={params} form={form} onChange={setForm} problems={problems} />
        {start.error && <Note tone="crit" title="It was not started">{start.error.message}</Note>}
        <div className="flex items-center gap-3"><Button type="submit" variant="primary" busy={start.isPending} disabled={!operator || !machine}><Play aria-hidden />Start</Button>{!operator && <span className="text-ink-3">Your role can only look</span>}</div>
      </form>
    </Panel>
  );
}

function Running({ app, run }: { app: App; run: NonNullable<App["run"]> }) {
  const operator = useCan("operator"), now = useNow(1000), part = run.memory_limit_bytes ? run.memory_bytes / run.memory_limit_bytes : 0;
  const stop = useAction(() => yantra.post("/api/v1/apps/{name}/stop", { path: { name: app.name } }), { onDone: () => setTimeout(() => void refresh("apps"), 400) });
  return (
    <Panel title="Running" actions={operator && <Button variant="danger" busy={stop.isPending} onClick={() => stop.mutate()}><Square className="fill-current" aria-hidden />Stop</Button>}>
      <Facts items={[
        ["Machine", run.device ? <Link className="text-accent-ink hover:underline" href={`/devices/?device=${encodeURIComponent(run.device)}`}>{run.device}</Link> : "None"], ["For", <span key="t" className="tabular">{duration(Math.max(0, (now - run.started_at) / 1000))}</span>],
        ["Memory", <span key="m" className="grid gap-1.5"><span className="tabular">{memory(run.memory_bytes)} of {memory(run.memory_limit_bytes)}</span><Meter value={part} tone={part > 0.9 ? "crit" : part > 0.75 ? "warn" : "accent"} label="Memory" /></span>], ["Processor", <span key="c" className="tabular">{duration(run.cpu_seconds)} used so far</span>],
      ]} />
      <p className="border-t pt-3 text-xs text-ink-3">Stopping ends its tasks first, then the program.</p>
    </Panel>
  );
}
