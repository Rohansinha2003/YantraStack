"use client";

import { useState } from "react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/input";
import { Dialog } from "@/components/ui/overlay";
import { Loaded, Note, State } from "@/components/ui/panel";
import { useAction, useCan, useDevices, yantra } from "@/lib/api";
import { RuntimeSettings, Section, useSettings } from "./parts.tsx";

const KEY = "safety.allow_physical_motion";

/** The first of several decisions that physical motion needs. The others belong to each machine. */
export function SafetySettings() {
  const admin = useCan("admin"), settings = useSettings(), hardware = useDevices().data?.filter((d) => !d.simulated) ?? [], [asking, setAsking] = useState(false), [understood, setUnderstood] = useState(false);
  const set = useAction((value: boolean) => yantra.put("/api/v1/settings/{key}", { path: { key: KEY }, body: { value } }), { stale: ["settings", "system", "devices"], done: (_, on) => (on ? "Commissioned machines can be armed now" : "Physical motion is off, and every machine is disarmed") });
  const close = () => { setAsking(false); setUnderstood(false); };
  return (
    <>
      <Note tone="hot" title="Studio is not a safety system">Stopping and disarming here are software functions. They can fail, and they never replace a hardware emergency stop, guarding or a safety assessment by a qualified person.</Note>
      <Loaded query={settings} what="The settings">{(all) => {
        const on = all.find((s) => s.key === KEY)?.value === true;
        return (
          <Section title="Physical motion" note="Off, no physical machine can be armed, whatever anybody or any program asks for. Simulated machines are not affected." actions={admin && (on ? <Button variant="danger" busy={set.isPending} onClick={() => set.mutate(false)}>Turn off</Button> : <Button variant="hot" busy={set.isPending} onClick={() => setAsking(true)}>Turn on</Button>)}>
            <div className="border-t pt-3"><State tone={on ? "hot" : "neutral"} className="font-medium">{on ? "Allowed for commissioned and armed machines" : "Off"}</State>
              {hardware.length > 0 && <p className="mt-2 text-ink-2">Physical machines: {hardware.map((d, i) => <span key={d.id}>{i > 0 && ", "}<Link href={`/devices/?device=${encodeURIComponent(d.id)}&tab=safety`} className="text-accent-ink hover:underline">{d.id}</Link></span>)}</p>}</div>
          </Section>
        );
      }}</Loaded>
      <Section title="Limits"><RuntimeSettings keys={["safety.arm_ttl_s", "safety.max_command_age_ms"]} /></Section>
      <Dialog open={asking} onOpenChange={(v) => { if (!v) close(); }} title="Allow physical motion on this computer" footer={<><Button onClick={close}>Keep it off</Button><Button variant="hot" disabled={!understood} onClick={() => { close(); set.mutate(true); }}>Allow physical motion</Button></>}>
        <div className="grid gap-3 text-ink-2"><p>Nothing moves yet. Each machine must also be calibrated and commissioned by a person on site, and armed for a short time before a task can move it.</p><Checkbox label="Every machine here has its own hardware emergency stop, and people know where it is" checked={understood} onCheckedChange={(v) => setUnderstood(v === true)} /></div>
      </Dialog>
    </>
  );
}
