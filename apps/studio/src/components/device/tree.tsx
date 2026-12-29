"use client";

import { Camera, Plus, Usb } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import type { Schemas } from "@yantrastack/sdk";
import { Glyph } from "@/components/machine/glyph";
import { Reality } from "@/components/machine/reality";
import { Button } from "@/components/ui/button";
import { Loading, State } from "@/components/ui/panel";
import { useCan, useSystem, yantra } from "@/lib/api";
import { cn } from "@/lib/utils";
import { condition, kindOf, modelOf, type Device } from "@/lib/words";

export type Port = Schemas["PortOut"];
export const usePorts = () => useQuery({ queryKey: ["ports"], queryFn: () => yantra.get("/api/v1/devices/discover"), refetchInterval: 5_000 });

const PARTS: Record<string, string> = { RoboticArm: "Arm", Gripper: "Gripper", Camera: "Cameras", Sensor: "Sensors", MobileBase: "Mobile base", LiDAR: "Laser scanner", IMU: "Inertial unit", Encoder: "Encoders", Battery: "Battery", Motor: "Motors", GPS: "GPS", HumanoidRobot: "Humanoid" };
/** The parts of a machine, as its driver declares them. */
export const partsOf = (d: Device) => d.interfaces.flatMap((i) => PARTS[i] ?? []);

/** This computer, everything registered on it, and what is plugged in but not in use. */
export function HardwareTree({ devices, chosen, onChoose, onAdd }: { devices: Device[] | undefined; chosen: string | null; onChoose: (id: string) => void; onAdd: (port?: Port) => void }) {
  const system = useSystem().data?.platform, ports = usePorts(), admin = useCan("admin"), free = ports.data?.filter((p) => !p.device) ?? [];
  return (
    <nav aria-label="Hardware" className="flex min-h-0 flex-col">
      <div className="border-b px-4 py-3"><p className="truncate font-medium">{system?.name?.replace(/\.local$/, "") ?? "This computer"}</p><p className="text-xs text-ink-3">{{ Darwin: "macOS", Linux: "Linux" }[system?.system ?? ""] ?? system?.system}, {system?.machine}</p></div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {!devices ? <Loading /> : (
          <ul className="py-2" role="list">
            {devices.map((d) => {
              const c = condition(d), active = d.id === chosen;
              return (
                <li key={d.id} className="relative pl-6 before:absolute before:top-0 before:left-[1.4rem] before:h-full before:border-l before:border-line-strong last:before:h-6">
                  <span className="absolute top-6 left-[1.4rem] w-3 border-t border-line-strong" aria-hidden />
                  <button type="button" onClick={() => onChoose(d.id)} aria-current={active ? "true" : undefined} className={cn("focus-inset mr-2 ml-3 grid w-[calc(100%-1.25rem)] grid-cols-[1.5rem_1fr_auto] items-center gap-x-2.5 rounded-md px-2 py-1.5 text-left hover:bg-hover", active && "bg-accent-wash hover:bg-accent-wash")}>
                    <Glyph kind={kindOf(d)} className="size-6 text-ink-2" />
                    <span className="min-w-0"><span className="flex items-center gap-2"><span className="truncate font-medium">{d.id}</span><Reality simulated={d.simulated} short /></span><span className="block truncate text-xs text-ink-3">{partsOf(d).join(", ") || modelOf(d)}</span></span>
                    <State tone={c.tone} className="text-xs text-ink-2">{c.text}</State>
                  </button>
                </li>
              );
            })}
            {!devices.length && <li className="px-4 py-3 text-ink-2">No machine is registered yet.</li>}
          </ul>
        )}
        <section className="border-t px-4 py-3">
          <h2 className="pb-2 text-xs font-medium text-ink-2">Found on this computer</h2>
          {free.length ? <ul className="grid gap-2">{free.map((p) => { const Icon = p.kind === "camera" ? Camera : Usb; return (
            <li key={p.path} className="flex items-center gap-2.5"><Icon className="size-4 shrink-0 stroke-[1.5] text-ink-3" aria-hidden />
              <span className="min-w-0 flex-1">{p.kind === "camera" ? <span className="block truncate">{p.product ?? p.path}</span> : <span className="block truncate font-mono text-xs">{p.path}</span>}<span className="block truncate text-xs text-ink-3">{p.matches[0] ? `Fits ${p.matches[0].driver}` : "No driver fits"}</span></span>
              {admin && p.matches[0] && <Button size="sm" onClick={() => onAdd(p)}>Add</Button>}</li>
          ); })}</ul> : <p className="text-ink-3">{ports.data?.length ? "Everything that was found is in use." : "Nothing is plugged in. Boards and cameras appear here by themselves."}</p>}
        </section>
      </div>
      {admin && <div className="border-t p-3"><Button className="w-full" onClick={() => onAdd()}><Plus aria-hidden />Add a machine</Button></div>}
    </nav>
  );
}
