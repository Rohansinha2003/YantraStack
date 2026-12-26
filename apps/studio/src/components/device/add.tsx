"use client";

import { useEffect, useMemo, useState } from "react";
import { ParamFields } from "@/components/machine/param-fields";
import { Reality } from "@/components/machine/reality";
import { Button } from "@/components/ui/button";
import { Checkbox, Field, Input, Select } from "@/components/ui/input";
import { Dialog } from "@/components/ui/overlay";
import { Loading, Note } from "@/components/ui/panel";
import { useAction, useDevices, useDrivers, yantra, type Driver } from "@/lib/api";
import { encode, fill, type Form } from "@/lib/params";
import { useUi } from "@/lib/store";
import type { Port } from "./tree.tsx";

/** The first free name for a machine of this kind. */
export function freeName(base: string, taken: string[]): string {
  const clean = base.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 56) || "machine";
  for (let n = 1; ; n++) if (!taken.includes(`${clean}-${n}`)) return `${clean}-${n}`;
}

/** Registers a machine. The fields come from the driver, so a new driver needs no change here. */
export function AddMachine({ open, port, onClose, onAdded }: { open: boolean; port: Port | undefined; onClose: () => void; onAdded: (id: string) => void }) {
  const drivers = useDrivers().data, devices = useDevices().data, units = useUi((s) => s.units), usable = useMemo(() => (drivers ?? []).filter((d) => d.compatible), [drivers]);
  const [name, setName] = useState(""), [id, setId] = useState(""), [touched, setTouched] = useState(false), [form, setForm] = useState<Form>({}), [auto, setAuto] = useState(true), [more, setMore] = useState(false), [problems, setProblems] = useState<Record<string, string>>({});
  const driver = usable.find((d) => d.name === name), taken = useMemo(() => (devices ?? []).map((d) => d.id), [devices]);
  const add = useAction((v: { id: string; driver: string; config: Record<string, unknown>; auto_connect: boolean }) => yantra.post("/api/v1/devices", { body: v }), { stale: ["devices", "drivers", "ports"], quiet: true, onDone: (d) => { onAdded(d.id); onClose(); } });

  const choose = (d: Driver | undefined) => {
    const config = port ? { port: port.path } : {};
    setName(d?.name ?? "");
    setForm(d ? fill(d.config, units, config) : {});
    setProblems({});
    setMore(false);
    if (!touched) setId(d ? freeName(d.name, taken) : "");
  };
  useEffect(() => {
    if (!open || !usable.length) return;
    add.reset();
    setTouched(false);
    choose(usable.find((d) => d.name === port?.matches[0]?.driver) ?? usable.find((d) => d.simulated));
  }, [open, port, usable.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const main = driver ? Object.fromEntries(Object.entries(driver.config).filter(([k, p]) => p.required || k === "model" || k === "port")) : {}, rest = driver ? Object.fromEntries(Object.entries(driver.config).filter(([k]) => !(k in main))) : {};
  const wrong = id && !/^[a-z0-9][a-z0-9-]{1,62}$/.test(id) ? "Use 2 to 63 small letters, digits and hyphens" : taken.includes(id) ? "This name is in use" : "";
  const submit = () => {
    if (!driver) return;
    const made = encode(driver.config, form, units);
    setProblems(made.problems);
    if (Object.keys(made.problems).some((k) => k in rest)) setMore(true);
    if (!Object.keys(made.problems).length && !wrong && id) add.mutate({ id, driver: driver.name, config: made.args, auto_connect: auto });
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()} title="Add a machine" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={add.isPending} disabled={!driver || !id || !!wrong} onClick={submit}>Add and connect</Button></>}>
      {!drivers ? <Loading /> : (
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <div className="grid gap-1.5">
            <Field label="Driver">{(ids) => <Select {...ids} value={name} onChange={(v) => choose(usable.find((d) => d.name === v))} options={usable.map((d) => ({ value: d.name, label: d.name, note: d.description }))} />}</Field>
            {driver && <div className="flex items-start gap-2"><Reality simulated={driver.simulated} /><p className="text-ink-2">{driver.description}</p></div>}
          </div>
          <Field label="Name" hint="Programs and commands use this name" error={wrong || undefined}>{(ids) => <Input {...ids} value={id} spellCheck={false} onChange={(e) => { setTouched(true); setId(e.target.value); }} />}</Field>
          {driver && Object.keys(main).length > 0 && <ParamFields params={main} form={form} onChange={setForm} problems={problems} />}
          {driver && Object.keys(rest).length > 0 && (more ? <ParamFields params={rest} form={form} onChange={setForm} problems={problems} /> : <Button variant="ghost" size="sm" className="justify-self-start" onClick={() => setMore(true)}>More settings</Button>)}
          <Checkbox checked={auto} onCheckedChange={(v) => setAuto(v === true)} label="Connect by itself when the runtime starts" />
          {driver && !driver.simulated && <Note title="Connecting moves nothing">Physical motion stays off until this machine has been commissioned and armed.</Note>}
          {add.error && <Note tone="crit" title="It could not be added">{add.error.message}</Note>}
          <button type="submit" hidden />
        </form>
      )}
    </Dialog>
  );
}
