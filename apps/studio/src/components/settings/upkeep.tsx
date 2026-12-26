"use client";

import { Download, RotateCcw, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { Schemas } from "@yantrastack/sdk";
import { send } from "@/components/apps/list";
import { Checks, summary, type CheckResult } from "@/components/machine/checks";
import { Button } from "@/components/ui/button";
import { Code } from "@/components/ui/code";
import { Dialog } from "@/components/ui/overlay";
import { Empty, Facts, Loaded, Note, Table } from "@/components/ui/panel";
import { queries, useAction, useCan, useSystem, yantra } from "@/lib/api";
import { bytes, duration, moment } from "@/lib/format";
import { capital, plain } from "@/lib/words";
import { AdminsOnly, Restart, Row, RuntimeSettings, Section } from "./parts.tsx";

export function Updates() {
  const admin = useCan("admin"), state = useQuery({ queryKey: ["updates"], queryFn: () => yantra.get("/api/v1/system/updates") }), file = useRef<HTMLInputElement>(null);
  const install = useAction((f: File) => send<{ version: string }>("/api/v1/system/updates", f), { stale: ["updates"], done: (d) => `Version ${d.version} is ready. It is used after a restart of this service` });
  const back = useAction(() => yantra.post("/api/v1/system/updates/rollback"), { stale: ["updates"], done: "The version before is used after a restart of this service" });
  return (
    <Loaded query={state} what="The version">{(s) => (
      <>
        <Section title="Version"><Facts items={[["Running", <span key="v" className="font-mono text-xs">{s.version}</span>], ["Installed as", s.source_checkout ? "Source code in a folder" : "Signed release"], ...(s.source_checkout ? [] : [["Version before", s.previous ?? "None is kept"] as [string, string]])]} /></Section>
        {s.source_checkout ? <Section title="Update" note="This installation runs from its source code. Update it in a terminal."><Code>{"git pull\nmake build\nyantra stop && yantra studio"}</Code></Section> : admin && (
          <Section title="Update" note="Nothing is downloaded by itself. A release is a file that ends in .yup, signed by its publisher. A file with a wrong signature is refused.">
            <Row label="Install a release" help="The version before is kept, so that you can go back."><input ref={file} type="file" accept=".yup" hidden aria-label="Release file" onChange={(e) => { const f = e.target.files?.[0]; if (f) install.mutate(f); e.target.value = ""; }} /><Button busy={install.isPending} onClick={() => file.current?.click()}><Upload aria-hidden />Choose a file</Button></Row>
            {s.previous && <Row label={`Go back to ${s.previous}`} help="If the new version causes trouble."><Button busy={back.isPending} onClick={() => back.mutate()}><RotateCcw aria-hidden />Go back</Button></Row>}
          </Section>
        )}
      </>
    )}</Loaded>
  );
}

type Backup = Schemas["BackupOut"];
const WHY: Record<string, string> = { manual: "By hand", unreadable: "Damaged" };
export function Backups() {
  const admin = useCan("admin"), list = useQuery({ queryKey: ["backups"], queryFn: () => yantra.get("/api/v1/system/backups"), enabled: admin }), [asking, setAsking] = useState<{ what: "restore" | "delete"; item: Backup } | null>(null);
  const create = useAction(() => yantra.post("/api/v1/system/backups"), { stale: ["backups", "storage"], done: "The backup is ready" });
  const restore = useAction((name: string) => yantra.post("/api/v1/system/backups/{name}/restore", { path: { name } }), { onDone: () => void queries.invalidateQueries(), done: "The backup was restored" });
  const remove = useAction((name: string) => yantra.delete("/api/v1/system/backups/{name}", { path: { name } }), { stale: ["backups", "storage"], done: "The backup was deleted" });
  if (!admin) return <AdminsOnly />;
  return (
    <Section title="Backups" note="Settings, registered machines, applications with their files, and the whole history. Signing keys are left out, passwords are in it only as hashes, and secrets only encrypted. Keep downloaded copies in a safe place all the same." actions={<Button variant="primary" busy={create.isPending} onClick={() => create.mutate()}>Back up now</Button>}>
      {restore.isPending && <Note className="mb-3" title="Restoring">The runtime stops, the files are put back, and it starts again.</Note>}
      <Loaded query={list} what="The backups" empty={<Empty title="No backup yet" />}>{(all) => (
        <Table className="[&_td:first-child]:pl-0 [&_td:last-child]:pr-0 [&_th:first-child]:pl-0"><thead><tr><th>Made</th><th>Why</th><th>Version</th><th className="text-right">Size</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody>{all.map((b) => (
          <tr key={b.name}><td className="tabular whitespace-nowrap" title={b.name}>{moment(b.created_at)}</td><td>{WHY[b.reason] ?? capital(plain(b.reason))}</td><td className="font-mono text-xs">{b.version}</td><td className="tabular text-right">{bytes(b.size_bytes)}</td>
            <td><div className="flex justify-end gap-1"><Button asChild size="icon-sm" variant="ghost"><a href={`/api/v1/system/backups/${encodeURIComponent(b.name)}`} download aria-label="Download" title="Download"><Download /></a></Button><Button size="icon-sm" variant="ghost" aria-label="Delete" title="Delete" onClick={() => setAsking({ what: "delete", item: b })}><Trash2 /></Button><Button size="sm" disabled={restore.isPending} onClick={() => setAsking({ what: "restore", item: b })}>Restore</Button></div></td></tr>
        ))}</tbody></Table>
      )}</Loaded>
      <Dialog open={!!asking} onOpenChange={() => setAsking(null)} title={asking?.what === "restore" ? `Go back to ${moment(asking.item.created_at)}` : "Delete this backup"} footer={<><Button onClick={() => setAsking(null)}>Keep as it is</Button><Button variant="danger" onClick={() => { (asking!.what === "restore" ? restore : remove).mutate(asking!.item.name); setAsking(null); }}>{asking?.what === "restore" ? "Restore" : "Delete"}</Button></>}>
        <p className="text-ink-2">{asking?.what === "restore" ? "Everything that changed since then is replaced: settings, machines, applications and history. The current state is saved as a backup first. Machines are disconnected, and nothing is run again." : "It cannot be recovered, unless you have downloaded a copy."}</p>
      </Dialog>
    </Section>
  );
}

export function Diagnostics() {
  const admin = useCan("admin"), runtime = useSystem().data?.runtime, doctor = useQuery({ queryKey: ["doctor"], queryFn: () => yantra.get("/api/v1/system/doctor") as Promise<CheckResult[]>, staleTime: 5_000 });
  return (
    <>
      <Section title="Checks" note={doctor.data && summary(doctor.data)} actions={<Button size="sm" busy={doctor.isFetching} onClick={() => void doctor.refetch()}>Check again</Button>}><Loaded query={doctor} what="The checks">{(items) => <Checks items={items} />}</Loaded></Section>
      <Section title="Report" note="A ZIP file with logs, settings and the state of the machines, for asking somebody for help. Keys, tokens and passwords are left out.">{admin ? <Button asChild><a href="/api/v1/system/report" download><Download aria-hidden />Download the report</a></Button> : <p className="text-ink-3">Only administrators can download it.</p>}</Section>
      <Section title="Runtime">{runtime && <Facts items={[["Running for", duration(runtime.uptime_s)], ["Memory", bytes(runtime.memory_bytes)], ["Process", String(runtime.pid)]]} />}<RuntimeSettings keys={["runtime.log_level"]} /><Restart /></Section>
    </>
  );
}
