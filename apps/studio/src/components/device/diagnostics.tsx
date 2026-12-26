"use client";

import { Activity } from "lucide-react";
import { Checks, summary } from "@/components/machine/checks";
import { Button } from "@/components/ui/button";
import { Note, Panel } from "@/components/ui/panel";
import { useAction, yantra } from "@/lib/api";
import { save } from "@/lib/utils";
import type { Device } from "@/lib/words";

/** Read-only checks of one machine. */
export function Diagnostics({ device }: { device: Device }) {
  const run = useAction(() => yantra.post("/api/v1/devices/{device}/diagnose", { path: { device: device.id } }), { quiet: true });
  return (
    <Panel title="Diagnostics" note={run.data && summary(run.data)} actions={<>
      {run.data && <Button size="sm" onClick={() => save(`${device.id}-diagnostics.json`, JSON.stringify({ device, checks: run.data, at: new Date().toISOString() }, null, 2), "application/json")}>Save the report</Button>}
      <Button size="sm" variant={run.data ? "secondary" : "primary"} busy={run.isPending} onClick={() => run.mutate()}><Activity aria-hidden />{run.data ? "Run again" : "Run the checks"}</Button>
    </>}>
      {run.error ? <Note tone="crit" title="The checks could not run">{run.error.message}</Note> : run.data ? <Checks items={run.data} />
        : <p className="text-ink-2">Reads the state of the machine several times and checks its connection, its answers, its sensors and its driver. Nothing moves.</p>}
    </Panel>
  );
}
