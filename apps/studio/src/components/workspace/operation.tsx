"use client";

import { CircleCheck, Play, Route, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Robot, type Plan, type Result } from "@yantrastack/sdk";
import { ParamFields } from "@/components/machine/param-fields";
import { Button } from "@/components/ui/button";
import type { Option } from "@/components/ui/input";
import { Dialog } from "@/components/ui/overlay";
import { Note } from "@/components/ui/panel";
import { refresh, say, useCan, yantra, type Capability } from "@/lib/api";
import { display, duration } from "@/lib/format";
import { encode, fill } from "@/lib/params";
import { useUi } from "@/lib/store";
import { title, type Device } from "@/lib/words";
import { useWorkspace } from "./store.ts";
import { Values } from "./value.tsx";

export type Suggestions = Record<string, Option[]>;
export const isArmed = (d: Device) => d.armed_until !== null && d.armed_until > Date.now();

/** Checks and runs one operation. Hardware has to be armed, and every run on it is confirmed by a person. */
export function useOperation(device: Device | undefined, capability: Capability | undefined) {
  const [phase, setPhase] = useState<"idle" | "checking" | "running">("idle"), [plan, setPlan] = useState<Plan | null>(null), [result, setResult] = useState<Result | null>(null), [error, setError] = useState("");
  const show = useWorkspace((s) => s.set), hot = capability?.physical_motion === true && device?.simulated === false;
  const reset = () => { setPlan(null); setResult(null); setError(""); };
  async function go(args: Record<string, unknown>, run: boolean): Promise<void> {
    if (!capability || !device) return;
    reset();
    setPhase("checking");
    try {
      const task = new Robot(yantra, device).tasks.create(capability.name, args, { timeout_s: 600 }), planned = await task.plan();
      setPlan(planned);
      show({ path: (planned.data["tool_path"] as { value: number[][] } | undefined)?.value ?? null });
      if (!run || !planned.valid) return;
      setPhase("running");
      setResult(await task.run({ simulation: device.simulated }));
    } catch (e) { setError(say(e)); } finally { setPhase("idle"); void refresh("tasks", "query"); }
  }
  return { phase, plan, result, error, hot, reset, check: (args: Record<string, unknown>) => go(args, false), run: (args: Record<string, unknown>) => go(args, true) };
}
export type Operating = ReturnType<typeof useOperation>;

export const NotArmed = ({ device }: { device: Device }) => (
  <Note tone="hot" title="This machine is not armed">Physical motion needs commissioning and arming first. <Link href={`/devices/?device=${encodeURIComponent(device.id)}&tab=safety`} className="font-medium text-ink underline">Open safety</Link></Note>
);

/** A person confirms that a physical machine may move now. */
export function ConfirmMotion({ open, onOpenChange, title, action, onConfirm }: { open: boolean; onOpenChange: (open: boolean) => void; title: string; action: string; onConfirm: () => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={title} description="This moves a physical machine."
      footer={<><Button onClick={() => onOpenChange(false)}>Do not move</Button><Button variant="hot" onClick={() => { onOpenChange(false); onConfirm(); }}>{action}</Button></>}>
      <div className="grid gap-2 text-ink-2"><p className="flex gap-2"><ShieldAlert className="mt-0.5 size-4 shrink-0 stroke-[1.5] text-hot-ink" aria-hidden />Make sure nobody is within reach, and keep the hardware emergency stop at hand.</p><p>Stopping a task in Studio is a software stop. It does not replace the emergency stop.</p></div>
    </Dialog>
  );
}

/** The buttons and the outcome of an operation. */
export function OperationActions({ device, capability, op, args, label }: { device: Device; capability: Capability; op: Operating; args: () => Record<string, unknown> | null; label?: string }) {
  const can = useCan("operator"), [asking, setAsking] = useState(false), ready = device.link === "online" && can, armed = isArmed(device);
  const run = () => { const a = args(); if (!a) return; if (op.hot) setAsking(true); else void op.run(a); };
  return (
    <div className="grid gap-3">
      <div className="flex gap-2">
        <Button variant={op.hot ? "hot" : "primary"} busy={op.phase === "running"} disabled={!ready || op.phase !== "idle" || (op.hot && !armed)} onClick={run}>{op.phase === "running" ? "Running" : <><Play aria-hidden />{label ?? (op.hot ? "Run on hardware" : "Run")}</>}</Button>
        {capability.physical_motion && <Button busy={op.phase === "checking"} disabled={!ready || op.phase !== "idle"} onClick={() => { const a = args(); if (a) void op.check(a); }}>{op.phase !== "checking" && <Route aria-hidden />}Check only</Button>}
      </div>
      {!can && <p className="text-ink-3">Your role can watch, but not run tasks.</p>}
      {op.hot && !armed && <NotArmed device={device} />}
      {op.error && <Note tone="crit" title="It was refused">{op.error}</Note>}
      {op.plan && !op.plan.valid && <Note tone="warn" title="This cannot be done">{op.plan.reason}</Note>}
      {op.plan?.valid && op.phase === "idle" && !op.result && !op.error && <Note tone="good" title="This can be done">{op.plan.duration_s ? `It should take ${duration(op.plan.duration_s)}. The dashed line shows the way.` : "The device accepts it."}</Note>}
      {op.result && (op.result.ok
        ? <Note tone="good" title={`Completed${op.result.duration_s ? ` in ${duration(op.result.duration_s)}` : ""}`}>{op.result.data && typeof op.result.data === "object" && Object.keys(op.result.data as object).length > 0 && <Values of={op.result.data as Record<string, unknown>} />}</Note>
        : <Note tone={op.result.state === "cancelled" ? "neutral" : "crit"} title={{ cancelled: "Cancelled", faulted: "Control was lost" }[op.result.state as string] ?? "It failed"}>{op.result.error?.message}</Note>)}
      <ConfirmMotion open={asking} onOpenChange={setAsking} title={`${title(capability.name)} on ${device.id}`} action="Move the machine" onConfirm={() => { const a = args(); if (a) void op.run(a); }} />
    </div>
  );
}

/** A form for one capability, made from what the driver says about it. */
export function Operation({ device, capability, suggest, label }: { device: Device; capability: Capability; suggest: Suggestions; label?: string }) {
  const units = useUi((s) => s.units), { chosen, aim, set } = useWorkspace(), op = useOperation(device, capability);
  const [form, setForm] = useState(() => fill(capability.params, units)), [problems, setProblems] = useState<Record<string, string>>({}), groups = capability.one_of ?? [], [choice, setChoice] = useState(() => groups.map((g) => g[0]!));
  const known = useMemo(() => { const out = { ...suggest }; for (const [name, options] of Object.entries(out)) if (!options.length) delete out[name]; return out; }, [suggest]);
  // The value a person sees changes with the unit, so the fields start again.
  useEffect(() => { setForm(fill(capability.params, units)); setProblems({}); }, [units, capability.name]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (chosen && "object_id" in capability.params && known["object_id"]?.some((o) => o.value === chosen)) setForm((f) => ({ ...f, object_id: chosen })); }, [chosen, known, capability]);

  const args = () => {
    const skip = new Set(groups.flatMap((g, i) => g.filter((name) => name !== choice[i]))), made = encode(capability.params, form, units, skip, new Set(choice));
    setProblems(made.problems);
    return Object.keys(made.problems).length ? null : made.args;
  };
  const point = (name: string) => {
    if (aim?.name === name) return set({ aim: null });
    set({ aim: { name, title: title(name), done: (at) => {
      const { factor } = display("m", units), lift = capability.name === "arm.move_to" ? 0.08 : 0; // the tool stops above what was clicked
      setForm((f) => ({ ...f, [name]: [at[0], at[1], at[2] + lift].slice(0, (f[name] as string[]).length).map((v) => String(Number((v * factor).toFixed(factor === 1 ? 4 : 1)))) }));
      set({ aim: null });
    } } });
  };
  return (
    <div className="grid gap-4">
      {Object.keys(capability.params).length > 0 && <ParamFields params={capability.params} form={form} onChange={(f) => { setForm(f); setProblems({}); if (op.plan || op.result) op.reset(); }} problems={problems} groups={groups} chosen={choice} onChoose={setChoice} suggest={known} onAim={point} aiming={aim?.name ?? null} />}
      <OperationActions device={device} capability={capability} op={op} args={args} {...(label ? { label } : {})} />
    </div>
  );
}

export const Done = () => <CircleCheck className="size-4 stroke-[1.5] text-good-ink" aria-hidden />;
