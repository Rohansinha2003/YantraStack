"use client";

import { Gauge, KeyRound, Trash2, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { Schemas } from "@yantrastack/sdk";
import { send } from "@/components/apps/list";
import { Button } from "@/components/ui/button";
import { Field, Input, Segmented, Switch } from "@/components/ui/input";
import { Dialog } from "@/components/ui/overlay";
import { Badge, Facts, Loaded, Note, State } from "@/components/ui/panel";
import { useAction, useCan, yantra } from "@/lib/api";
import { bytes, moment, num } from "@/lib/format";
import { cn } from "@/lib/utils";
import { owner } from "@/lib/words";
import { Row, Section } from "./parts.tsx";

type Ai = Schemas["AiSettings"];
type Model = Schemas["ModelOut"];

/** Who turns words into steps, and what leaves this computer for it. */
export function Privacy() {
  const admin = useCan("admin"), settings = useQuery({ queryKey: ["ai", "settings"], queryFn: () => yantra.get("/api/v1/ai/settings") }), providers = useQuery({ queryKey: ["ai", "providers"], queryFn: () => yantra.get("/api/v1/ai/providers") });
  const [draft, setDraft] = useState<Partial<Ai>>({}), saved = settings.data as Required<Ai> | undefined, now = saved && { ...saved, ...draft }, changed = saved && now && JSON.stringify(now) !== JSON.stringify(saved);
  const save = useAction((body: Ai) => yantra.put("/api/v1/ai/settings", { body }), { stale: ["ai"], done: "Saved", onDone: () => setDraft({}) });
  return (
    <>
      <Section title="Requests in words" note="Turns a sentence such as “put the red box on the second shelf” into a proposal. Whoever interprets it, the machine checks the plan, it is rehearsed, and a person approves it.">
        <Loaded query={{ data: now && providers.data, error: settings.error ?? providers.error, refetch: () => { void settings.refetch(); void providers.refetch(); } }} what="The settings">{(list) => (
          <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(now!); }}>
            <div role="radiogroup" aria-label="Who interprets requests" className="grid gap-2">{list.map((p) => {
              const active = now!.provider === p.name;
              return (
                <button key={p.name} type="button" role="radio" aria-checked={active} disabled={!admin} onClick={() => setDraft({ ...draft, provider: p.name })} className={cn("grid grid-cols-[1rem_minmax(0,1fr)_auto] gap-x-3 rounded-md border px-3 py-2.5 text-left transition-colors enabled:hover:bg-hover", active && "border-accent-line bg-accent-wash enabled:hover:bg-accent-wash")}>
                  <span className={cn("mt-0.5 grid size-4 place-items-center rounded-full border border-line-strong bg-surface", active && "border-accent-line")} aria-hidden>{active && <span className="size-2 rounded-full bg-accent-line" />}</span>
                  <span className="grid min-w-0 gap-0.5"><span className="font-medium">{p.title}</span><span className="text-ink-2">{p.sends}</span><span className="text-xs text-ink-3">{p.note}</span></span>
                  <State tone={p.ready ? "good" : "neutral"} className="self-start text-xs">{p.ready ? "Ready" : "Not set up"}</State>
                </button>
              );
            })}</div>
            {now!.provider === "claude" && <Field label="Model">{(ids) => <Input {...ids} disabled={!admin} className="max-w-sm font-mono text-xs" value={now!.claude_model} onChange={(e) => setDraft({ ...draft, claude_model: e.target.value })} />}</Field>}
            {now!.provider === "local" && <div className="grid gap-3 sm:grid-cols-2"><Field label="Address of the server" hint="Any server with an OpenAI-compatible interface">{(ids) => <Input {...ids} disabled={!admin} className="font-mono text-xs" value={now!.local_url} onChange={(e) => setDraft({ ...draft, local_url: e.target.value })} />}</Field><Field label="Name of the model">{(ids) => <Input {...ids} disabled={!admin} className="font-mono text-xs" value={now!.local_model} onChange={(e) => setDraft({ ...draft, local_model: e.target.value })} />}</Field></div>}
            {now!.provider !== "offline" && <Row id="share" label="Also send the camera picture" help="Helps with descriptions that the names of the objects do not cover. Everything in view of the camera is sent."><Switch id="share" disabled={!admin} checked={now!.share_picture} onCheckedChange={(v) => setDraft({ ...draft, share_picture: v })} /></Row>}
            {changed && <div className="flex justify-end gap-2 border-t pt-3"><Button onClick={() => setDraft({})}>Discard</Button><Button type="submit" variant="primary" busy={save.isPending}>Save</Button></div>}
          </form>
        )}</Loaded>
      </Section>
      {admin && <Credentials />}
      <Section title="What stays here" note="YantraStack sends no usage data and downloads nothing by itself. Sensor readings, pictures, programs and history stay on this computer unless you choose a provider above, connect a database elsewhere, or join a fleet." >{null}</Section>
    </>
  );
}

function Credentials() {
  const list = useQuery({ queryKey: ["ai", "credentials"], queryFn: () => yantra.get("/api/v1/credentials") }), [open, setOpen] = useState<string | null>(null), [secret, setSecret] = useState("");
  const store = useAction((name: string) => yantra.put("/api/v1/credentials/{name}", { path: { name }, body: { secret } }), { stale: ["ai"], done: "The key is stored", onDone: () => { setOpen(null); setSecret(""); } });
  const drop = useAction((name: string) => yantra.delete("/api/v1/credentials/{name}", { path: { name } }), { stale: ["ai"], done: "The key was deleted" });
  return (
    <Section title="Keys for outside services" note="Encrypted on this computer. A stored key can be replaced or deleted, but never shown again.">
      <Loaded query={list} what="The keys">{(all) => <>{all.map((c) => (
        <Row key={c.name} label={c.title} help={c.stored ? `Stored by ${owner(c.stored_by ?? "")}, ${moment(c.stored_at!)}` : "Not stored"}><Button size="sm" onClick={() => setOpen(c.name)}><KeyRound aria-hidden />{c.stored ? "Replace" : "Store a key"}</Button>{c.stored && <Button size="icon-sm" variant="ghost" aria-label={`Delete the ${c.title}`} busy={drop.isPending} onClick={() => drop.mutate(c.name)}><Trash2 /></Button>}</Row>
      ))}</>}</Loaded>
      <Dialog open={open !== null} onOpenChange={(v) => { if (!v) { setOpen(null); setSecret(""); } }} title="Store a key" description="Create it in the console of the service, then paste it here." footer={<><Button onClick={() => { setOpen(null); setSecret(""); }}>Cancel</Button><Button variant="primary" busy={store.isPending} disabled={secret.trim().length < 8} onClick={() => store.mutate(open!)}>Store</Button></>}>
        <Field label={list.data?.find((c) => c.name === open)?.title ?? "Key"}>{(ids) => <Input {...ids} type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} />}</Field>
      </Dialog>
    </Section>
  );
}

const TASKS: Record<string, string> = { classify: "Tells kinds of objects apart" };
const percent = (part: number) => `${(part * 100).toFixed(1)} %`;

export function Models() {
  const admin = useCan("admin"), models = useQuery({ queryKey: ["ai", "models"], queryFn: () => yantra.get("/api/v1/ai/models") }), hardware = useQuery({ queryKey: ["ai", "hardware"], queryFn: () => yantra.get("/api/v1/ai/hardware"), staleTime: Infinity }), file = useRef<HTMLInputElement>(null);
  const upload = useAction((f: File) => send<Model>("/api/v1/ai/models", f), { stale: ["ai"], done: (m) => `${m.title} ${m.version} is stored` });
  return (
    <>
      <Section title="Vision models" note="Run on this computer. They are loaded when they are first used." actions={admin && <><input ref={file} type="file" accept=".ymodel" hidden aria-label="Model file" onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} /><Button size="sm" busy={upload.isPending} onClick={() => file.current?.click()}><Upload aria-hidden />Add a model</Button></>}>
        <Loaded query={models} what="The models" empty={<p className="text-ink-2">No model is stored.</p>}>{(all) => <div className="grid gap-5">{all.map((m) => <One key={`${m.name} ${m.version}`} model={m} gpu={hardware.data?.gpu === true} />)}</div>}</Loaded>
      </Section>
      {hardware.data && <Section title="Where they can run"><Facts items={[["Processor", <State key="c" tone="good">Available</State>], ["Graphics or neural processor", hardware.data.gpu ? <State key="g" tone="good">Available ({hardware.data.gpu_provider?.replace("ExecutionProvider", "")})</State> : "None that ONNX Runtime can use"], ["ONNX Runtime", hardware.data.onnxruntime ?? "Not installed"]]} /></Section>}
    </>
  );
}

function One({ model: m, gpu }: { model: Model; gpu: boolean }) {
  const admin = useCan("admin"), [device, setDevice] = useState<"cpu" | "gpu">("cpu"), measured = Object.entries(m.measured as Record<string, unknown>).filter((e): e is [string, { objects: number; accuracy: number }] => typeof e[1] === "object" && e[1] !== null && "accuracy" in e[1]);
  const bench = useAction(() => yantra.post("/api/v1/ai/models/{name}/benchmark", { path: { name: m.name }, body: { version: m.version, device } })), remove = useAction(() => yantra.delete("/api/v1/ai/models/{name}/{version}", { path: { name: m.name, version: m.version } }), { stale: ["ai"], done: `${m.title} was removed` });
  useEffect(() => bench.reset(), [device]); // eslint-disable-line react-hooks/exhaustive-deps
  const result = bench.data as { runs: number; median_ms: number; p95_ms: number } | undefined, training = m.training as { samples?: number; simulated?: boolean };
  return (
    <div className="grid gap-3 border-t pt-4 first:border-t-0 first:pt-0">
      <div className="flex items-start justify-between gap-3"><div><h3 className="flex items-center gap-2 font-medium">{m.title}<span className="font-mono text-xs font-normal text-ink-3">{m.version}</span>{m.source === "bundled" && <Badge>Included</Badge>}</h3><p className="text-ink-2">{m.description}</p></div>{admin && m.source !== "bundled" && <Button size="icon-sm" variant="ghost" aria-label={`Remove ${m.title}`} busy={remove.isPending} onClick={() => remove.mutate()}><Trash2 /></Button>}</div>
      <Facts items={[["Job", TASKS[m.task] ?? m.task], ["Knows", m.labels.join(", ")], ["Size", bytes(m.bytes)], ["Trained on", `${num(training.samples ?? 0)} ${training.simulated ? "simulated" : "real"} pictures`],
        ...measured.map(([k, v]): [string, string] => [k === "on_new_random_pictures" ? "Right on new pictures" : k === "on_the_simulated_work_cell" ? "Right in the work cell" : k.replaceAll("_", " "), `${percent(v.accuracy)} of ${num(v.objects)} ${training.simulated ? "simulated " : ""}objects`])]} />
      {training.simulated && <Note title="Never tested with a real camera">These numbers come from simulated pictures only. Expect worse results in a real place until the model has been trained for it.</Note>}
      <div className="flex flex-wrap items-center gap-3">
        {gpu && <Segmented label="Run on" value={device} onChange={setDevice} options={[{ value: "cpu", label: "Processor" }, { value: "gpu", label: "Graphics" }]} />}<Button size="sm" busy={bench.isPending} onClick={() => bench.mutate()}><Gauge aria-hidden />Measure the speed</Button>
        {result && <span className="tabular text-ink-2">{result.median_ms.toFixed(2)} ms for one object, 95 % below {result.p95_ms.toFixed(2)} ms ({num(result.runs)} runs)</span>}
      </div>
    </div>
  );
}
