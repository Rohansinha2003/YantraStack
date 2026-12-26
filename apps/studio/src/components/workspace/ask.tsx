"use client";

import { Check, CircleDashed, CircleHelp, CircleX, LoaderCircle, MessageSquareText, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { Schemas } from "@yantrastack/sdk";
import { Button } from "@/components/ui/button";
import { Field, Select, Textarea } from "@/components/ui/input";
import { Dialog } from "@/components/ui/overlay";
import { Empty, Note } from "@/components/ui/panel";
import { queries, refresh, useAction, useCan, yantra } from "@/lib/api";
import { ago, duration, quantity } from "@/lib/format";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import { owner, type Device } from "@/lib/words";
import { isArmed } from "./operation.tsx";
import { useWorkspace } from "./store.ts";

type Proposal = Schemas["ProposalOut"];
type Step = Schemas["StepOut"];
type Provider = NonNullable<Schemas["NewProposal"]["provider"]>;
const EXAMPLES: Record<string, string[]> = {
  RoboticArm: ["Find the red box and place it on the second shelf", "Put all blocks on the first shelf", "Which objects are on the table?"],
  HumanoidRobot: ["Go to station A and wave", "Go to station B, then back to the dock", "How full is the battery?"],
  MobileBase: ["Go to station B, then back to the dock", "Go to station A", "How full is the battery?"],
};
const FINAL = new Set(["completed", "failed", "rejected", "expired", "question", "answered", "impossible"]);

/** Requests in words. The interpreter only suggests steps. The device checks them, a simulation rehearses them, and a person decides. */
export function Ask({ device }: { device: Device }) {
  const [text, setText] = useState(""), [provider, setProvider] = useState<Provider>(""), [current, setCurrent] = useState<string | null>(null), can = useCan("operator"), show = useWorkspace((s) => s.set);
  const providers = useQuery({ queryKey: ["ai", "providers"], queryFn: () => yantra.get("/api/v1/ai/providers") }), settings = useQuery({ queryKey: ["ai", "settings"], queryFn: () => yantra.get("/api/v1/ai/settings") });
  const using: Provider = provider || (settings.data?.provider as Provider | undefined) || "offline", about = providers.data?.find((p) => p.name === using);
  const history = useQuery({ queryKey: ["ai", "proposals"], queryFn: () => yantra.get("/api/v1/ai/proposals", { query: { limit: 30 } }) });
  const proposal = useQuery({ queryKey: ["ai", "proposal", current], queryFn: () => yantra.get("/api/v1/ai/proposals/{proposal}", { path: { proposal: current! } }), enabled: !!current, refetchInterval: (q) => (q.state.data?.state === "running" ? 500 : false) });
  const ask = useAction((words: string) => yantra.post("/api/v1/ai/proposals", { body: { device: device.id, text: words, provider: using } }), { quiet: true, onDone: (p) => { queries.setQueryData(["ai", "proposal", p.id], p); setCurrent(p.id); void refresh("ai"); } });
  const p = proposal.data, state = p?.state;
  useEffect(() => { if (p && p.state === "ready") show({ path: pathOf(p.steps[0]) }); }, [p, show]);
  useEffect(() => { if (state && FINAL.has(state)) void refresh("tasks", "query"); }, [state]);
  const examples = EXAMPLES[device.interfaces.find((i) => i in EXAMPLES) ?? ""] ?? [];
  const earlier = history.data?.filter((h) => h.device === device.id && h.id !== current).slice(0, 6) ?? [];
  if (device.link !== "online") return <Empty title="Not connected" icon={<MessageSquareText />}>Connect the machine, then say what it should do.</Empty>;
  return (
    <div className="grid gap-4 p-4">
      <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); if (text.trim()) ask.mutate(text.trim()); }}>
        <Field label="What should it do?">{(ids) => <Textarea {...ids} rows={3} maxLength={600} value={text} placeholder={examples[0]} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} />}</Field>
        <div className="flex items-center gap-2">
          <Button type="submit" variant="primary" busy={ask.isPending} disabled={!can || !text.trim()}>{ask.isPending ? "Looking and rehearsing" : "Suggest steps"}</Button>
          {providers.data && <Select aria-label="Who interprets the words" size="md" className="min-w-0 flex-1" value={using} onChange={(v) => setProvider(v as Provider)} options={providers.data.map((o) => ({ value: o.name, label: o.title, disabled: !o.ready, ...(o.ready ? {} : { note: o.note }) }))} />}
        </div>
        <p className="text-xs text-ink-3">{about?.sends} Nothing moves before you approve the steps.</p>
      </form>
      {ask.error && <Note tone="crit" title="No suggestion">{ask.error.message}</Note>}
      {p ? <Review key={p.id} proposal={p} device={device} close={() => { setCurrent(null); show({ path: null }); }} />
        : !ask.isPending && examples.length > 0 && <div className="grid gap-1"><p className="text-xs font-medium text-ink-2">Try one of these</p>{examples.map((e) => <button key={e} type="button" onClick={() => setText(e)} className="-mx-2 rounded-md px-2 py-1.5 text-left text-accent-ink hover:bg-hover">{e}</button>)}</div>}
      {earlier.length > 0 && <div className="grid gap-1 border-t pt-3"><p className="text-xs font-medium text-ink-2">Earlier requests</p>{earlier.map((h) => <button key={h.id} type="button" onClick={() => { setCurrent(h.id); }} className="-mx-2 grid rounded-md px-2 py-1.5 text-left hover:bg-hover"><span className="truncate">{h.text}</span><span className="text-xs text-ink-3">{WORD[h.state] ?? h.state}, {ago(h.at)}</span></button>)}</div>}
    </div>
  );
}

const WORD: Record<string, string> = { ready: "Waiting for a decision", question: "A question", answered: "Answered", impossible: "Not possible", running: "Running", completed: "Completed", failed: "Failed", rejected: "Rejected", expired: "Too old" };
const pathOf = (step: Step | undefined) => (step?.plan as { tool_path?: { value: number[][] } } | null | undefined)?.tool_path?.value ?? null;

function Review({ proposal: p, device, close }: { proposal: Proposal; device: Device; close: () => void }) {
  const can = useCan("operator"), show = useWorkspace((s) => s.set), units = useUi((s) => s.units), [asking, setAsking] = useState(false), [seen, setSeen] = useState(false);
  const decide = useAction(() => yantra.post("/api/v1/ai/proposals/{proposal}/run", { path: { proposal: p.id }, body: { simulation: device.simulated } }), { stale: ["ai"] });
  const reject = useAction(() => yantra.post("/api/v1/ai/proposals/{proposal}/reject", { path: { proposal: p.id } }), { stale: ["ai"], onDone: () => show({ path: null }) });
  const hot = !device.simulated && p.steps.length > 0, tone = { completed: "good", failed: "crit", impossible: "warn", expired: "warn", question: "neutral", answered: "neutral", rejected: "neutral" }[p.state as string] as "good" | "crit" | "warn" | "neutral" | undefined;
  return (
    <section className="grid gap-3 rounded-md border bg-inset p-3" aria-label="Suggestion">
      <header className="flex items-start justify-between gap-2"><p className="font-medium">{p.text}</p><Button size="icon-sm" variant="ghost" className="-mt-1 -mr-1" aria-label="Close the suggestion" onClick={close}><X /></Button></header>
      {p.message && <Note tone={tone ?? "neutral"} title={p.state === "question" ? "One question" : undefined}>{p.message}</Note>}
      {p.steps.length > 0 && <ol className="grid gap-1">{p.steps.map((s, i) => (
        <li key={i}><button type="button" onClick={() => show({ path: pathOf(s) })} className="grid w-full grid-cols-[1rem_1fr] gap-x-2 rounded-sm px-1 py-1 text-left hover:bg-hover"><StepMark step={s} /><span className="grid gap-0.5"><span>{s.text}</span><span className="text-xs text-ink-3">{about(s)}</span>{s.error && <span className="text-xs text-crit-ink">{s.error.message}</span>}</span></button></li>
      ))}</ol>}
      {p.seen.length > 0 && <div><button type="button" className="text-xs text-accent-ink hover:underline" aria-expanded={seen} onClick={() => setSeen(!seen)}>{p.seen.length} objects seen by the camera</button>
        {seen && <ul className="mt-1 grid gap-0.5 text-xs">{(p.seen as { number: number; label: string; place: string; position: { value: number[]; unit: string } }[]).map((o) => <li key={o.number} className="flex justify-between gap-2"><span>{o.label}<span className="text-ink-3">, {o.place.replaceAll("_", " ")}</span></span><span className="tabular font-mono text-ink-2">{quantity(o.position, units, units.length === "mm" ? 0 : 3)}</span></li>)}</ul>}</div>}
      {p.state === "ready" && <>
        {hot && !isArmed(device) && <Note tone="hot" title="This machine is not armed"><Link className="font-medium text-ink underline" href={`/devices/?device=${encodeURIComponent(device.id)}&tab=safety`}>Open safety</Link></Note>}
        <div className="flex gap-2"><Button variant={hot ? "hot" : "primary"} busy={decide.isPending} disabled={!can || (hot && !isArmed(device))} onClick={() => (hot ? setAsking(true) : decide.mutate())}>{hot ? "Approve for hardware" : "Approve and run"}</Button><Button busy={reject.isPending} disabled={!can} onClick={() => reject.mutate()}>Reject</Button></div>
      </>}
      {p.report && <p className="border-t pt-2 whitespace-pre-line">{p.report}</p>}
      {p.approved_by && <p className="text-xs text-ink-3">Approved by {owner(p.approved_by)}{p.approved_at ? `, ${ago(p.approved_at)}` : ""}</p>}
      <Dialog open={asking} onOpenChange={setAsking} title={`Run ${p.steps.length} steps on ${device.id}`} description="This moves a physical machine." footer={<><Button onClick={() => setAsking(false)}>Do not move</Button><Button variant="hot" onClick={() => { setAsking(false); decide.mutate(); }}>Move the machine</Button></>}>
        <p className="text-ink-2">Make sure nobody is within reach, and keep the hardware emergency stop at hand. Studio cannot replace it.</p>
      </Dialog>
    </section>
  );
}

function StepMark({ step }: { step: Step }) {
  const look = "mt-0.5 size-4 stroke-[1.5]";
  if (step.state === "running") return <LoaderCircle className={cn(look, "animate-spin text-accent-ink")} aria-label="running" />;
  if (step.state === "completed") return step.confirmed === false ? <CircleHelp className={cn(look, "text-warn-ink")} aria-label="finished, but not confirmed by the camera" /> : <Check className={cn(look, "text-good-ink")} aria-label="completed" />;
  if (step.state === "failed" || step.state === "faulted" || step.state === "unknown") return <CircleX className={cn(look, "text-crit-ink")} aria-label={step.state} />;
  return <CircleDashed className={cn(look, "text-ink-3")} aria-label={step.state} />;
}
function about(s: Step): string {
  const rehearsal = s.rehearsal as { ok?: boolean; duration_s?: number } | null, plan = s.plan as { duration_s?: number } | null;
  if (s.state === "completed") return [s.duration_s ? `Took ${duration(s.duration_s)}` : "Done", s.confirmed === true ? "seen by the camera" : s.confirmed === false ? "not seen by the camera" : ""].filter(Boolean).join(", ");
  if (s.state === "skipped") return "Not started";
  if (rehearsal) return rehearsal.ok ? `Worked in the rehearsal, ${duration(rehearsal.duration_s ?? 0)}` : "Did not work in the rehearsal";
  return plan?.duration_s ? `About ${duration(plan.duration_s)}` : "";
}
