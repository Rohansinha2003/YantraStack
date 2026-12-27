"use client";

import { Play } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ParamFields } from "@/components/machine/param-fields";
import { Button } from "@/components/ui/button";
import { Field, Select } from "@/components/ui/input";
import { Dialog } from "@/components/ui/overlay";
import { Empty, Note } from "@/components/ui/panel";
import { encode, fill } from "@/lib/params";
import { useUi } from "@/lib/store";
import { title } from "@/lib/words";
import { type RemoteDevice, type Send } from "./data.ts";

/** Operations that run by themselves. The others need somebody who steers, and that needs a direct connection. */
const operations = (d: RemoteDevice | undefined) => d?.capabilities.filter((c) => !c.steering && !c.name.startsWith("sim.")) ?? [];

/** One operation on a machine of another computer. That computer checks it like any other request. */
export function RunTask({ computer, devices, open, onClose, send }: { computer: string; devices: RemoteDevice[]; open: boolean; onClose: () => void; send: Send }) {
  const units = useUi((s) => s.units), able = useMemo(() => devices.filter((d) => d.link === "online" && operations(d).length), [devices]);
  const [chosen, setChosen] = useState(""), device = able.find((d) => d.id === chosen) ?? able[0], [wanted, setWanted] = useState(""), capability = operations(device).find((c) => c.name === wanted) ?? operations(device)[0];
  const groups = capability?.one_of ?? [], [choice, setChoice] = useState<string[]>([]), [form, setForm] = useState(() => fill({}, units)), [problems, setProblems] = useState<Record<string, string>>({});
  useEffect(() => { setForm(fill(capability?.params ?? {}, units)); setChoice((capability?.one_of ?? []).map((g) => g[0]!)); setProblems({}); }, [device?.id, capability?.name, units]); // eslint-disable-line react-hooks/exhaustive-deps
  const submit = () => {
    if (!device || !capability) return;
    const skip = new Set(groups.flat().filter((name) => !choice.includes(name))), { args, problems: found } = encode(capability.params, form, units, skip, new Set(choice));
    setProblems(found);
    if (Object.keys(found).length) return;
    send.mutate({ method: "tasks.run", params: { device: device.id, capability: capability.name, args, simulation: device.simulated } });
    onClose();
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()} title={`Run a task on ${computer}`} description="It is checked there before anything moves, against limits, workspace and permissions."
      footer={<><Button onClick={onClose}>Cancel</Button>{device && <Button variant={device.simulated ? "primary" : "hot"} disabled={!capability} onClick={submit}><Play aria-hidden />{device.simulated ? "Run" : "Run on hardware"}</Button>}</>}>
      {!device || !capability ? <Empty title="No machine is online there">Connect one first.</Empty> : (
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Machine">{(ids) => <Select {...ids} value={device.id} onChange={setChosen} options={able.map((d) => ({ value: d.id, label: d.id, note: d.simulated ? "Simulated" : "Hardware" }))} />}</Field>
            <Field label="Operation" hint={capability.description}>{(ids) => <Select {...ids} value={capability.name} onChange={setWanted} options={operations(device).map((c) => ({ value: c.name, label: title(c.name) }))} />}</Field>
          </div>
          <ParamFields params={capability.params} form={form} onChange={setForm} problems={problems} groups={groups} chosen={choice} onChoose={setChoice} />
          {!device.simulated && <Note tone="hot" title="This is a physical machine">It only moves if somebody there has armed it. You cannot see from here who stands next to it.</Note>}
        </form>
      )}
    </Dialog>
  );
}
