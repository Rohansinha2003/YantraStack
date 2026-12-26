"use client";

import { Download, FolderOpen, KeyRound, Play, Square } from "lucide-react";
import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ended, lastRun, Output, useOutput } from "@/components/apps/output";
import { Button } from "@/components/ui/button";
import { Checkbox, Select } from "@/components/ui/input";
import { Popover, Tooltip } from "@/components/ui/overlay";
import { Keycap, Loading, Note, State } from "@/components/ui/panel";
import { refresh, useAction, useCan, useDevices, useMe, yantra } from "@/lib/api";
import { duration } from "@/lib/format";
import { save } from "@/lib/utils";
import { capital, permission, plain as words } from "@/lib/words";
import type { EditorHandle } from "./editor.tsx";

const Editor = dynamic(() => import("./editor.tsx").then((m) => m.Editor), { ssr: false, loading: () => <Loading>Opening the editor</Loading> });
export interface Example { name: string; title: string; needs: string; code: string }

export const DRAFT = "yantra.console.program";
const GRANTS = ["devices.read", "tasks.read", "tasks.run", "tasks.cancel", "resources.lease"];
/** The name under which the service installs what a person runs here. */
const appOf = (user: string) => `console-${user}`.slice(0, 62).replace(/[-._]+$/, "").replace(/[._]/g, "-");

/** Writes and runs a program in the same sandbox as an installed application. */
export function Program({ examples }: { examples: Example[] }) {
  const me = useMe().data, admin = useCan("admin"), devices = useDevices().data, editor = useRef<EditorHandle>(null), file = useRef<HTMLInputElement>(null);
  const [code, setCode] = useState<string | null>(null), [device, setDevice] = useState<string | null>(null), [grants, setGrants] = useState(GRANTS);
  useEffect(() => { setCode(localStorage.getItem(DRAFT) ?? examples[0]?.code ?? ""); setDevice(localStorage.getItem(`${DRAFT}.device`)); }, [examples]);
  const write = (text: string) => { setCode(text); localStorage.setItem(DRAFT, text); };
  const machine = devices?.some((d) => d.id === device) ? device! : (devices?.find((d) => d.link === "online")?.id ?? devices?.[0]?.id ?? "");

  const name = me ? appOf(me.name) : "", app = useQuery({ queryKey: ["apps", "console", name], queryFn: () => yantra.get("/api/v1/apps/{name}", { path: { name } }), enabled: admin && !!name, refetchInterval: (q) => (q.state.data?.run ? 1_000 : false), retry: false });
  const running = app.data?.run ?? null, last = app.data?.runs?.[0];
  const [every, clear] = useOutput(app.data ? name : null), lines = lastRun(every);
  const run = useAction(() => yantra.post("/api/v1/console/run", { body: { code: code ?? "", device: machine, permissions: grants } }), { stale: ["apps", "devices"], quiet: true });
  const stop = useAction(() => yantra.post("/api/v1/apps/{name}/stop", { path: { name } }), { stale: ["apps"], onDone: () => setTimeout(() => void refresh("apps"), 500) });
  const start = () => { if (admin && !running && !run.isPending && code?.trim()) { clear(); editor.current?.clear(); run.mutate(); } };
  const wrong = lines.findLast((l) => l.jump)?.jump ?? null;
  useEffect(() => { if (wrong) editor.current?.show(wrong, true); }, [wrong]);
  const mac = typeof navigator !== "undefined" && /Mac/.test(navigator.platform);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b bg-surface px-4 py-2">
        <Select aria-label="Load an example" className="w-56" value="" placeholder="Load an example" onChange={(v) => { const e = examples.find((x) => x.name === v); if (e) { write(e.code); const able = devices?.filter((d) => d.interfaces.includes(e.needs)) ?? [], fits = able.find((d) => d.id === machine) ?? able.find((d) => d.link === "online") ?? able[0]; if (fits) setDevice(fits.id); } }} options={examples.map((e) => ({ value: e.name, label: capital(words(e.name)), note: e.title }))} />
        <Select aria-label="Machine for the program" className="w-44" value={machine} onChange={(v) => { setDevice(v); localStorage.setItem(`${DRAFT}.device`, v); }} options={(devices ?? []).map((d) => ({ value: d.id, label: d.id, note: d.simulated ? "Simulated" : "Hardware" }))} placeholder="No machine" />
        <Popover align="start" className="grid w-80 gap-3 p-4" trigger={<Button><KeyRound aria-hidden />{grants.length === GRANTS.length ? "All permissions" : `${grants.length} permissions`}</Button>}>
          <p className="text-ink-2">What the program may do. It never has access to your files.</p>
          {GRANTS.map((g) => <Checkbox key={g} label={permission(g)} checked={grants.includes(g)} onCheckedChange={(v) => setGrants((old) => (v ? GRANTS.filter((x) => x === g || old.includes(x)) : old.filter((x) => x !== g)))} />)}
        </Popover>
        <input ref={file} type="file" accept=".py,text/x-python" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) void f.text().then(write); e.target.value = ""; }} />
        <Tooltip text="Open a file"><Button size="icon" variant="ghost" aria-label="Open a file" onClick={() => file.current?.click()}><FolderOpen /></Button></Tooltip>
        <Tooltip text="Save as a file"><Button size="icon" variant="ghost" aria-label="Save as a file" onClick={() => save("main.py", code ?? "", "text/x-python")}><Download /></Button></Tooltip>
        <div className="ml-auto flex items-center gap-2">
          <span className="flex items-center gap-1 text-ink-3 max-xl:hidden"><Keycap>{mac ? "⌘" : "Ctrl"}</Keycap><Keycap>↵</Keycap></span>
          {running ? <Button variant="danger" busy={stop.isPending} onClick={() => stop.mutate()}><Square className="fill-current" aria-hidden />Stop</Button> : <Button variant="primary" busy={run.isPending} disabled={!admin || !machine} onClick={start}><Play aria-hidden />Run</Button>}
        </div>
      </div>
      <div className="grid min-h-0 flex-1 max-xl:grid-rows-[3fr_2fr] xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        {code === null ? <Loading /> : <Editor ref={editor} value={code} onChange={write} onRun={start} label="Program" />}
        <section aria-label="Output" className="flex min-h-0 flex-col border-line bg-inset max-xl:border-t xl:border-l">
          <header className="flex h-9 shrink-0 items-center justify-between gap-3 border-b px-4"><h2 className="text-xs font-medium text-ink-2">Output</h2>
            {running ? <State tone="accent" className="text-xs">Running on {running.device}</State> : last && lines.length > 0 && <State tone={ended(last).tone} className="text-xs">{ended(last).text}{last.finished_at && `, ${duration((last.finished_at - last.started_at) / 1000)}`}</State>}</header>
          <Output lines={lines} onJump={(line) => editor.current?.show(line)}>
            {run.error && <Note tone="crit" title="It was not started">{run.error.message}</Note>}
            {!admin && <Note title="Only administrators can run programs">You can read the examples and write a program here.</Note>}
            {admin && !lines.length && !run.error && !running && <p className="text-ink-3">What the program prints appears here.</p>}
          </Output>
        </section>
      </div>
    </div>
  );
}
