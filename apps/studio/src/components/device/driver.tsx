"use client";

import { ListChecks, RefreshCw } from "lucide-react";
import { Checks, summary } from "@/components/machine/checks";
import { Reality } from "@/components/machine/reality";
import { Button } from "@/components/ui/button";
import { Badge, Empty, Facts, Loaded, Note, Panel } from "@/components/ui/panel";
import { useAction, useCan, useDrivers, yantra } from "@/lib/api";

/** The driver behind a machine, and proof that it keeps to the rules every driver has to follow. */
export function DriverPanel({ name }: { name: string }) {
  const drivers = useDrivers(), admin = useCan("admin"), check = useAction(() => yantra.post("/api/v1/drivers/{name}/check", { path: { name } }), { quiet: true });
  const rescan = useAction(() => yantra.post("/api/v1/drivers/rescan"), { stale: ["drivers"], done: (d) => `${(d as unknown[]).length} drivers found` });
  return (
    <Loaded query={drivers} what="The drivers">{(all) => {
      const d = all.find((x) => x.name === name);
      if (!d) return <Panel><Empty title={`The driver ${name} is missing`} action={admin && <Button busy={rescan.isPending} onClick={() => rescan.mutate()}>Look again</Button>}>Its folder was moved or removed.</Empty></Panel>;
      return (
        <div className="grid items-start gap-4 xl:grid-cols-2">
          <Panel title={d.name} note={d.version} actions={<Reality simulated={d.simulated} />}>
            <p className="pb-3 text-ink-2">{d.description}</p>
            {d.problems.length > 0 && <Note tone="crit" title="It does not fit this computer" className="mb-3">{d.problems.join(" ")}</Note>}
            <Facts items={[
              ["Publisher", d.publisher], ["Runs as", `a separate ${d.runtime} process`], ["Driver protocol", `version ${d.protocol}`], ["Platforms", d.platforms.join(", ") === "any" ? "every platform" : d.platforms.join(", ")],
              ["Interfaces", <span key="i" className="flex flex-wrap gap-1">{d.interfaces.map((i) => <Badge key={i}>{i}</Badge>)}</span>], ["Operations", <span key="c" className="flex flex-wrap gap-1">{d.capabilities.map((c) => <Badge key={c} className="font-mono">{c}</Badge>)}</span>],
              ["Used by", d.devices.join(", ") || "no machine"], ["Folder", <span key="p" className="font-mono text-xs break-all">{d.path}</span>],
            ]} />
            {admin && <Button size="sm" className="mt-3" busy={rescan.isPending} onClick={() => rescan.mutate()}><RefreshCw aria-hidden />Look for new drivers</Button>}
          </Panel>
          <Panel title="Driver check" note={check.data && summary(check.data)} actions={admin && <Button size="sm" busy={check.isPending} onClick={() => check.mutate()}><ListChecks aria-hidden />{check.data ? "Check again" : "Check"}</Button>}>
            {check.error ? <Note tone="crit" title="The check could not run">{check.error.message}</Note> : check.data ? <Checks items={check.data} />
              : <p className="text-ink-2">Starts a second copy of the driver, apart from this machine, and tests it against the rules that every driver has to keep. {d.simulated ? "Its operations are run in the simulation." : "Its operations are not run, so nothing moves."}{!admin && " An administrator can start it."}</p>}
          </Panel>
        </div>
      );
    }}</Loaded>
  );
}
