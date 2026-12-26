"use client";

import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { Empty } from "@/components/ui/panel";
import type { Capability } from "@/lib/api";
import { cn } from "@/lib/utils";
import { title, type Device } from "@/lib/words";
import { Drive, isDrivable } from "./drive.tsx";
import { Operation, type Suggestions } from "./operation.tsx";

/** Operations that take the most work off a person come first. */
const rank = (c: Capability) => (c.one_of?.length ? 0 : c.physical_motion ? 1 : 2);

/** `all` also shows what changes the simulated world, for devices without a workspace. */
export function Operate({ device, suggest, all = false }: { device: Device; suggest: Suggestions; all?: boolean }) {
  const list = device.capabilities.filter((c) => all || !c.name.startsWith("sim.")).sort((a, b) => rank(a) - rank(b)), [open, setOpen] = useState<string | null>(list[0]?.name ?? null);
  if (!list.length) return <Empty title={device.link === "online" ? "This device has no operations" : "Not connected"}>{device.link === "online" ? "It only reports its state." : "What a device can do is known once it is connected."}</Empty>;
  return (
    <ul>
      {list.map((c) => {
        const active = open === c.name;
        return (
          <li key={c.name} className="border-b">
            <button type="button" aria-expanded={active} onClick={() => setOpen(active ? null : c.name)} className="focus-inset flex w-full items-start gap-2 px-4 py-2.5 text-left hover:bg-hover">
              <ChevronRight className={cn("mt-0.5 size-4 shrink-0 stroke-[1.5] text-ink-3 transition-transform", active && "rotate-90")} aria-hidden />
              <span className="grid min-w-0"><span className="font-medium">{isDrivable(c) ? "Drive by hand" : title(c.name)}</span><span className="text-ink-2">{c.description}</span></span>
            </button>
            {active && <div className="px-4 pt-1 pb-4 pl-10">
              {isDrivable(c) ? <Drive key={device.id} device={device} capability={c} />
                : c.steering ? <p className="text-ink-2">This is for programs, which send a new target many times a second. The ROS 2 controllers and <code className="font-mono text-xs">steer</code> in the SDKs use it.</p>
                : <Operation key={`${device.id}${c.name}`} device={device} capability={c} suggest={suggest} />}
            </div>}
          </li>
        );
      })}
    </ul>
  );
}
