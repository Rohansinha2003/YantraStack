"use client";

import { Download, Trash2 } from "lucide-react";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/input";
import { Dialog } from "@/components/ui/overlay";
import { Badge, Empty, Facts, Loaded, Note, Panel, State, Table } from "@/components/ui/panel";
import { useAction, useCan, yantra } from "@/lib/api";
import { ago, duration, memory, moment } from "@/lib/format";
import { save } from "@/lib/utils";
import { permission } from "@/lib/words";
import { ended, Output, useOutput } from "./output.tsx";
import { needsOf, Start, useFitting } from "./start.tsx";
import type { Package } from "./list.tsx";

const newer = (a: string, b: string) => a.localeCompare(b, "en", { numeric: true }) > 0;

function Permissions({ grants, known }: { grants: string[]; known?: string[] | undefined }) {
  if (!grants.length) return <p className="text-ink-2">Nothing on any machine.</p>;
  return <ul className="grid gap-1.5">{grants.map((g) => <li key={g} className="flex items-baseline gap-2 before:relative before:top-[-0.2em] before:size-1 before:shrink-0 before:rounded-full before:bg-ink-3"><span>{permission(g)}{known && !known.includes(g) && <Badge className="ml-2">New in this version</Badge>}</span></li>)}</ul>;
}
const LIMITS = "It runs in a sandbox: it cannot use the network or open files outside its own folder.";

/** An installed application: start it, read what it writes, and manage its versions. */
export function Installed({ name, packages, onRemoved }: { name: string; packages: Package[] | undefined; onRemoved: () => void }) {
  const [removing, setRemoving] = useState(false), [data, setData] = useState(false), remove = useAction(() => yantra.delete("/api/v1/apps/{name}", { path: { name }, query: { delete_data: data } }), { stale: ["apps", "registry"], done: "The application was removed", onDone: onRemoved });
  const detail = useQuery({ queryKey: ["apps", "one", name], queryFn: () => yantra.get("/api/v1/apps/{name}", { path: { name } }), refetchInterval: (q) => (q.state.data?.run ? 1_000 : 10_000), enabled: remove.isIdle || remove.isError });
  const admin = useCan("admin"), [lines] = useOutput(detail.data ? name : null);
  const install = useAction((version: string) => yantra.post("/api/v1/apps/{name}/install", { path: { name }, body: { version } }), { stale: ["apps", "registry"], done: (a) => `${a.manifest.title || a.name} ${a.version} is installed` });
  const back = useAction(() => yantra.post("/api/v1/apps/{name}/rollback", { path: { name } }), { stale: ["apps", "registry"], done: (a) => `${a.manifest.title || a.name} is back at ${a.version}` });
  return (
    <Loaded query={detail} what="The application">{(app) => {
      const m = app.manifest, running = !!app.run, update = packages?.find((p) => p.name === name && newer(p.version, app.version)), older = app.versions.findLast((v) => newer(app.version, v));
      return (
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          <header className="flex flex-wrap items-start justify-between gap-3 border-b bg-surface px-5 py-4">
            <div className="grid max-w-2xl min-w-0 gap-0.5"><h2 className="flex items-center gap-2 text-lg">{m.title || app.name}<span className="font-mono text-xs font-normal text-ink-3">{app.version}</span></h2><p className="text-ink-2">{m.description}</p></div>
            {admin && <Button variant="ghost" disabled={running} title={running ? "Stop it first" : undefined} onClick={() => setRemoving(true)}><Trash2 aria-hidden />Remove</Button>}
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto p-5">
            <div className="grid items-start gap-5 2xl:grid-cols-[minmax(0,1fr)_22rem]">
              <div className="grid min-w-0 gap-5">
                {update && <Note tone="good" title={`Version ${update.version} is on this computer`}><div className="grid gap-3">{update.permissions.some((p) => !m.permissions.includes(p)) && <><p>It asks for more than the installed one:</p><Permissions grants={update.permissions} known={m.permissions} /></>}{admin && <Button size="sm" className="justify-self-start" busy={install.isPending} disabled={running} onClick={() => install.mutate(update.version)}>Update to {update.version}</Button>}</div></Note>}
                <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
                  <Start key={`${app.name} ${app.version}`} app={app} />
                  <Panel flush title="Output" className="h-96" actions={<Button size="icon-sm" variant="ghost" aria-label="Save the output" title="Save the output" disabled={!lines.length} onClick={() => save(`${name}.txt`, lines.map((l) => `${l.at} ${l.kind === "error" ? "! " : ""}${l.text}${l.fields ? ` ${JSON.stringify(l.fields)}` : ""}`).join("\n"), "text/plain")}><Download /></Button>}>
                    <Output lines={lines} className="h-[21rem] border-t">{!lines.length && <p className="text-ink-3">What the application writes appears here.</p>}</Output>
                  </Panel>
                </div>
                <Panel flush title="Earlier runs">
                  {app.runs.some((r) => r.outcome) ? <Table><thead><tr><th>Started</th><th>Machine</th><th>Result</th><th className="text-right">Took</th><th className="text-right">Most memory</th><th className="text-right">Version</th></tr></thead><tbody>
                    {app.runs.filter((r) => r.outcome).map((r) => { const e = ended(r); return <tr key={r.id}><td className="tabular whitespace-nowrap" title={ago(r.started_at)}>{moment(r.started_at)}</td><td>{r.details.device || "None"}</td><td><State tone={e.tone}>{e.text}</State></td><td className="tabular text-right">{r.finished_at ? duration((r.finished_at - r.started_at) / 1000) : ""}</td><td className="tabular text-right">{r.details.peak_memory_bytes ? memory(r.details.peak_memory_bytes) : ""}</td><td className="text-right font-mono text-xs">{r.version}</td></tr>; })}
                  </tbody></Table> : <Empty title={running ? "This is its first run" : "It has not run yet"} />}
                </Panel>
              </div>
              <div className="grid gap-5 max-2xl:lg:grid-cols-2">
                <Panel title="What it may do"><div className="grid gap-3"><Permissions grants={m.permissions} /><p className="border-t pt-3 text-xs text-ink-3">{LIMITS}</p></div></Panel>
                <Panel title="Version">
                  <Facts items={[["Installed", `${app.version}, ${ago(app.installed_at)}`], ["Publisher", m.publisher], ["Signed by", m.signed_by ? `The key "${m.signed_by}"` : <State key="s" tone="warn">Nobody</State>], ["Kept", app.versions.filter((v) => v !== app.version).join(", ") || "No other version"]]} />
                  {admin && older && <Button size="sm" className="mt-3" busy={back.isPending} disabled={running} onClick={() => back.mutate()}>Go back to {older}</Button>}
                </Panel>
              </div>
            </div>
          </div>
          <Dialog open={removing} onOpenChange={setRemoving} title={`Remove ${m.title || app.name}`} footer={<><Button onClick={() => setRemoving(false)}>Keep it</Button><Button variant="danger" onClick={() => { setRemoving(false); remove.mutate(); }}>Remove</Button></>}>
            <div className="grid gap-3 text-ink-2"><p>Every installed version is deleted. The history of its tasks stays.</p><Checkbox label="Also delete the files it saved" checked={data} onCheckedChange={(v) => setData(v === true)} /></div>
          </Dialog>
        </div>
      );
    }}</Loaded>
  );
}

/** A package that is on this computer but not installed. */
export function Available({ item, onInstalled }: { item: Package; onInstalled: () => void }) {
  const admin = useCan("admin"), { able } = useFitting(item.requires), needs = needsOf(item.requires), names = (sure: string) => able.filter((a) => a.sure === sure).map((a) => a.device.id).join(", ");
  const install = useAction(() => yantra.post("/api/v1/apps/{name}/install", { path: { name: item.name }, body: { version: item.version } }), { stale: ["apps", "registry"], done: `${item.title} is installed`, onDone: onInstalled });
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <header className="border-b bg-surface px-5 py-4"><h2 className="flex items-center gap-2 text-lg">{item.title}<span className="font-mono text-xs font-normal text-ink-3">{item.version}</span></h2><p className="max-w-2xl text-ink-2">{item.description}</p></header>
      <div className="grid items-start gap-5 p-5 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Panel title="Installing it allows it to">
          <div className="grid gap-4"><Permissions grants={item.permissions} /><p className="border-t pt-3 text-ink-2">{LIMITS} Every movement still passes the checks of the runtime.</p>
            <div className="flex items-center gap-3"><Button variant="primary" busy={install.isPending} disabled={!admin} onClick={() => install.mutate()}>Install</Button>{!admin && <span className="text-ink-3">Only administrators can install</span>}</div></div>
        </Panel>
        <Panel title="About"><Facts items={[["Publisher", item.publisher], ["Signed by", item.signed_by === "this computer" ? "This computer, when it is installed" : item.signed_by ? `The key "${item.signed_by}"` : "Nobody"], ["Comes from", item.source === "bundled" ? "This installation of YantraStack" : "The local registry"], ["Needs", needs || "Any machine"], ["Fits", [names("yes"), names("maybe") && `${names("maybe")} (checked when connected)`].filter(Boolean).join(", ") || "None of your machines"]]} /></Panel>
      </div>
    </div>
  );
}
