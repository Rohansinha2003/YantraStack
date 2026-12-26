"use client";

import { Upload } from "lucide-react";
import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { Schemas } from "@yantrastack/sdk";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/input";
import { Dialog } from "@/components/ui/overlay";
import { Empty, Facts, Loaded, Note, Panel, Table } from "@/components/ui/panel";
import { useAction, useCan, yantra } from "@/lib/api";
import type { Device } from "@/lib/words";
import { describe } from "./overview.tsx";

type Package = Schemas["FirmwareOut"];

/** The program on a board. Only signed packages can be written, and a person confirms every write. */
export function Firmware({ device }: { device: Device }) {
  const list = useQuery({ queryKey: ["firmware"], queryFn: () => yantra.get("/api/v1/firmware") }), admin = useCan("admin"), file = useRef<HTMLInputElement>(null), [asking, setAsking] = useState<Package | null>(null), [sure, setSure] = useState(false), x = describe(device);
  const upload = useAction((f: File) => yantra.upload("/api/v1/firmware/packages", f), { stale: ["firmware"], done: (p) => `Firmware ${(p as Package).version} for ${(p as Package).board} was added` });
  const write = useAction((p: Package) => yantra.post("/api/v1/devices/{device}/firmware", { path: { device: device.id }, body: { board: p.board, version: p.version, confirm: true } }), { stale: ["devices", "device-history"], done: (d) => `${(d as Device).id} runs new firmware` });
  const boards = device.driver === "yantra-micro" || device.driver === "virtual-uno";
  if (!boards) return <Panel><Empty title="This machine brings its own firmware">{x?.firmware_version ? `It reports version ${x.firmware_version}.` : ""} YantraStack only updates boards that run Yantra Micro.</Empty></Panel>;
  return (
    <div className="grid gap-4 xl:grid-cols-[1fr_2fr]">
      <Panel title="On the board"><Facts items={[["Version", x?.firmware_version || "known when connected"], ["Board", x?.hardware_revision || "known when connected"], ["Protocol", x?.protocol ?? "Yantra Micro"]]} />
        {device.simulated && <p className="pt-3 text-ink-2">A virtual board runs the same firmware core, compiled for this computer. It changes together with YantraStack.</p>}</Panel>
      <Panel title="Available packages" flush actions={admin && <><input ref={file} type="file" accept=".yfw" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} /><Button size="sm" busy={upload.isPending} onClick={() => file.current?.click()}><Upload aria-hidden />Add a package</Button></>}>
        <Loaded query={list} what="The packages" empty={<Empty title="No firmware package on this computer">Build one with <code className="font-mono">yantra firmware build uno</code>, or add a file ending in .yfw.</Empty>}>{(all) => (
          <Table><thead><tr><th>Board</th><th>Version</th><th>Processor</th><th>Signed by</th><th /></tr></thead><tbody>
            {all.map((p) => {
              const fits = !device.simulated && x?.hardware_revision === p.processor;
              return <tr key={`${p.board}${p.version}${p.source}`}><td className="font-medium">{p.board}</td><td className="tabular">{p.version}</td><td className="font-mono text-xs">{p.processor}</td><td>{p.signed_by}<span className="text-ink-3">, {p.source}</span></td>
                <td className="text-right">{device.simulated ? <span className="text-ink-3">for physical boards</span> : fits ? admin && <Button size="sm" variant="hot" busy={write.isPending && write.variables === p} onClick={() => { setSure(false); setAsking(p); }}>Write to the board</Button> : <span className="text-ink-3">another processor</span>}</td></tr>;
            })}</tbody></Table>
        )}</Loaded>
        {write.isPending && <div className="p-4"><Note tone="warn" title="Writing. Do not unplug the board">The old program is saved first, then the new one is written and compared.</Note></div>}
      </Panel>
      <Dialog open={asking !== null} onOpenChange={(o) => !o && setAsking(null)} title={`Write firmware ${asking?.version ?? ""} to ${device.id}`} footer={<><Button onClick={() => setAsking(null)}>Keep the old program</Button><Button variant="hot" disabled={!sure} onClick={() => { if (asking) write.mutate(asking); setAsking(null); }}>Write it</Button></>}>
        <div className="grid gap-3"><p className="text-ink-2">This replaces the program on the board. The old one is read and saved first, and the new one is compared after writing.</p><Checkbox checked={sure} onCheckedChange={(v) => setSure(v === true)} label="The board is not controlling anything right now" /></div>
      </Dialog>
    </div>
  );
}
