"use client";

import { ShieldAlert, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useNow } from "@/components/shell/hooks";
import { isArmed } from "@/components/workspace/operation";
import { Button } from "@/components/ui/button";
import { Checkbox, Field, Input, Segmented, Textarea } from "@/components/ui/input";
import { Empty, Facts, Note, Panel, State } from "@/components/ui/panel";
import { useAction, useCan, useSystem, yantra } from "@/lib/api";
import { duration, moment } from "@/lib/format";
import { owner, type Device, type Tone } from "@/lib/words";
import { describe } from "./overview.tsx";

interface Record { approved_by: string; notes: string; recorded_by: string; at: number; calibration_revision: string }
const STATEMENTS = [
  ["emergency_stop_tested", "The hardware emergency stop works and has been tested today"],
  ["limits_reviewed", "The limits of the joints, the speed and the workspace have been reviewed"],
  ["risk_assessment_done", "A risk assessment for this machine and this place has been done"],
] as const;

/** Physical motion is off until several people-made decisions allow it. This page shows which are missing. */
export function Safety({ device }: { device: Device }) {
  const allowed = useSystem().data?.runtime?.safety.physical_motion_allowed === true, admin = useCan("admin"), operator = useCan("operator");
  const record = device.commissioning as unknown as Record | null, calibration = describe(device)?.calibration, armed = isArmed(device), now = useNow(armed ? 500 : null), [ttl, setTtl] = useState<"30" | "60" | "300">("60");
  const arm = useAction(() => yantra.post("/api/v1/devices/{device}/arm", { path: { device: device.id }, body: { ttl_s: Number(ttl) } }), { stale: ["devices", "system"] });
  const disarm = useAction(() => yantra.post("/api/v1/devices/{device}/disarm", { path: { device: device.id } }), { stale: ["devices", "system"] });
  if (device.simulated) return <Panel><Empty title="Nothing physical can move here" icon={<ShieldCheck />}>This machine is simulated, so it needs no commissioning and no arming. Commands are still checked against its limits.</Empty></Panel>;

  const moves = device.capabilities.some((c) => c.physical_motion), current = record && record.calibration_revision === (calibration?.revision ?? "");
  const gates: [string, boolean, React.ReactNode][] = [
    ["Physical motion is allowed on this computer", allowed, <Link key="s" href="/settings/?tab=safety" className="text-accent-ink hover:underline">Settings, Safety</Link>],
    ["The machine is connected", device.link === "online", device.link !== "online" && "Connect it first"],
    ["The machine is calibrated", calibration?.status === "calibrated", calibration ? `It reports: ${calibration.status}` : "Known when connected"],
    ["A person has commissioned it", !!record, record ? `${record.approved_by}, ${moment(record.at)}` : "Fill in the form below"],
    ["The calibration is the same as then", !!current, record && !current ? "It was calibrated again. Commission it once more" : ""],
  ];
  const ready = gates.every(([, ok]) => ok), left = armed ? Math.max(0, (device.armed_until! - now) / 1000) : 0;
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Note tone="hot" title="Studio is not a safety system" className="xl:col-span-2">Stopping and disarming here are software functions. They can fail, and they never replace a hardware emergency stop, guarding or a safety assessment by a qualified person.</Note>
      {!moves && device.link === "online" && <Note className="xl:col-span-2" title="This machine has no moving operations">Its driver declares nothing that moves, so there is nothing to arm.</Note>}
      <Panel title="Before it may move">
        <ul>{gates.map(([text, ok, more]) => <li key={text} className="grid grid-cols-[5.5rem_1fr] gap-3 border-t py-2 first:border-t-0"><State tone={(ok ? "good" : "neutral") as Tone} className="self-start text-ink-2">{ok ? "Done" : "Missing"}</State><div><p>{text}</p>{more && <p className="text-xs text-ink-3">{more}</p>}</div></li>)}</ul>
      </Panel>
      <Panel title="Arming">
        {armed ? (
          <div className="grid justify-items-start gap-3"><State tone="hot" className="text-base font-semibold text-hot-ink">Armed for {duration(left)} more</State><p className="text-ink-2">{owner(device.armed_by ?? "")} armed it. Tasks may now move the physical machine.</p><Button variant="danger" busy={disarm.isPending} disabled={!operator} onClick={() => disarm.mutate()}>Disarm now</Button></div>
        ) : (
          <div className="grid justify-items-start gap-3">
            <p className="text-ink-2">Arming allows motion for a short time. It ends by itself, when the machine disconnects and when the runtime restarts.</p>
            <Segmented label="How long" value={ttl} onChange={setTtl} options={[{ value: "30", label: "30 s" }, { value: "60", label: "1 min" }, { value: "300", label: "5 min" }]} />
            <Button variant="hot" busy={arm.isPending} disabled={!ready || !operator} onClick={() => arm.mutate()}><ShieldAlert aria-hidden />Arm {device.id}</Button>
            {!ready && <p className="text-xs text-ink-3">Not possible until everything on the list is done.</p>}
          </div>
        )}
      </Panel>
      {record && <Panel title="Commissioning record"><Facts items={[["Approved by", record.approved_by], ["Recorded by", owner(record.recorded_by)], ["At", moment(record.at)], ["Calibration", record.calibration_revision || "no revision"], ["Notes", record.notes || "none"]]} /></Panel>}
      {admin && <Commission device={device} again={!!record} />}
    </div>
  );
}

function Commission({ device, again }: { device: Device; again: boolean }) {
  const [name, setName] = useState(""), [notes, setNotes] = useState(""), [ticked, setTicked] = useState<string[]>([]), complete = ticked.length === STATEMENTS.length && name.trim().length >= 2;
  const run = useAction(() => yantra.post("/api/v1/devices/{device}/commission", { path: { device: device.id }, body: { approved_by: name.trim(), notes: notes.trim(), emergency_stop_tested: true, limits_reviewed: true, risk_assessment_done: true } }), { stale: ["devices", "device-history"], done: `${device.id} is commissioned`, onDone: () => { setTicked([]); setNotes(""); } });
  return (
    <Panel title={again ? "Commission again" : "Commission this machine"}>
      <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); if (complete) run.mutate(); }}>
        <p className="text-ink-2">A qualified person confirms each point on site. The names and the time are kept in the audit log.</p>
        {STATEMENTS.map(([key, text]) => <Checkbox key={key} label={text} checked={ticked.includes(key)} onCheckedChange={(v) => setTicked((t) => (v ? [...t, key] : t.filter((k) => k !== key)))} />)}
        <Field label="Approved by">{(ids) => <Input {...ids} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Notes">{(ids) => <Textarea {...ids} rows={2} value={notes} maxLength={2000} onChange={(e) => setNotes(e.target.value)} />}</Field>
        <Button type="submit" variant="primary" className="justify-self-start" busy={run.isPending} disabled={!complete || device.link !== "online"}>Record the commissioning</Button>
        {device.link !== "online" && <p className="text-xs text-ink-3">Connect the machine first, so that its calibration can be recorded.</p>}
      </form>
    </Panel>
  );
}
