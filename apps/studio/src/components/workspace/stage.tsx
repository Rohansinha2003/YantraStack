"use client";

import { Box, Crosshair, Pause, Play, Square } from "lucide-react";
import dynamic from "next/dynamic";
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { Viewport } from "@/components/machine/live-view";
import { edge, Reality } from "@/components/machine/reality";
import { useMachine } from "@/components/machine/use-machine";
import { Button } from "@/components/ui/button";
import { Empty, Loading, Meter, State } from "@/components/ui/panel";
import type { Label, Poses, Scene, Vec3, View } from "@/components/viewport/model";
import { useAction, useCan, useDeviceQuery, useTasks, yantra } from "@/lib/api";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import { condition, isOpenEnded, plain, title, type Device, type Task } from "@/lib/words";
import { ReplayBar, useReplay } from "./replay.tsx";
import { useWorkspace } from "./store.ts";

const parts = () => import("@/components/viewport/parts"), layer = () => import("./layers.tsx");
const Path = dynamic(() => parts().then((m) => m.Path), { ssr: false }), Bounds = dynamic(() => parts().then((m) => m.Bounds), { ssr: false }), PlaceMark = dynamic(() => parts().then((m) => m.PlaceMark), { ssr: false });
const Triad = dynamic(() => parts().then((m) => m.Triad), { ssr: false }), FloorMap = dynamic(() => parts().then((m) => m.FloorMap), { ssr: false });
const Trail = dynamic(() => layer().then((m) => m.Trail), { ssr: false }), MovingFrame = dynamic(() => layer().then((m) => m.MovingFrame), { ssr: false }), Scan = dynamic(() => layer().then((m) => m.Scan), { ssr: false });

/** `moves`: with the machine. `body`: with this body of the picture. */
type Frames = Record<string, { position: { value: number[] }; orientation: { value: number[] }; moves?: boolean; body?: string }>;
type FloorPlan = React.ComponentProps<typeof FloorMap>["map"];

/** Names of the things a machine can be asked to handle. */
export function useObjects(device: Device | undefined): string[] {
  const id = device?.id ?? "", state = useQuery({ queryKey: ["query", id, "state", "objects"], queryFn: () => yantra.get("/api/v1/devices/{device}/state", { path: { device: id }, query: { channels: "objects" } }), enabled: device?.link === "online", staleTime: 10_000 });
  const found = (state.data as { objects?: Record<string, unknown> } | undefined)?.objects;
  return useMemo(() => Object.keys(found ?? {}).sort(), [found]);
}

/** How high above its centre the name of a body floats. */
const topOf = (scene: Scene, name: string) => Math.max(0, ...(scene.bodies.find((b) => b.name === name)?.geoms ?? []).map((g) => g.position[2] + (g.type === "sphere" ? g.size[0] : g.type === "cylinder" || g.type === "capsule" ? g.size[1] : g.size[2])));

/** The picture of one machine with everything that explains what it does. `main` is the machine that the panel beside it controls. */
export function Stage({ device, main, view, className }: { device: Device; main: boolean; view: { name: View; turn: number }; className?: string }) {
  const { layers, path, chosen, aim, replay, set } = useWorkspace(), watching = main && replay !== null;
  const { scene, poses, live, error } = useMachine(device, { replay: watching }), objects = useObjects(device), online = device.link === "online";
  useReplay(main ? poses : null);
  const task = useTasks({ device: device.id, active: true, limit: 1 }).data?.items[0], moving = task && device.capabilities.find((c) => c.name === task.capability)?.physical_motion ? task : undefined;
  const planned = (task?.plan as { tool_path?: { value: number[][] } } | null | undefined)?.tool_path?.value ?? (main ? path : null);
  const lidar = device.interfaces.includes("LiDAR"), frames = useDeviceQuery<Frames>(device.id, "frames", online && (layers.frames || (layers.scan && lidar))).data, floor = useDeviceQuery<FloorPlan>(device.id, "map", online && layers.map && device.interfaces.includes("MobileBase")).data;
  const size = scene ? Math.max(...scene.bounds.max.map((v, i) => v - scene.bounds.min[i]!)) : 1, c = condition(device);
  const labels = useMemo(() => (scene ? labelsOf(scene, poses, layers.names ? objects : [], layers.places, chosen, layers.frames ? frames : undefined) : []), [scene, poses, objects, layers.names, layers.places, layers.frames, chosen, frames]);

  return (
    <div className={cn("relative grid min-h-0 min-w-0 overflow-hidden rounded-lg border", watching ? "border-warn" : edge(device.simulated), className)}>
      {scene ? (
        <Viewport scene={scene} poses={poses} simulated={device.simulated} view={view} labels={labels} chosen={main ? chosen : null} frames={layers.frames && frames ? { bodies: Object.values(frames).flatMap((f) => f.body ?? []), size: size * 0.05 } : undefined} aiming={main && aim !== null} className="min-h-0"
          onChoose={(name, at) => { if (!main) return; if (aim) { if (Number.isFinite(at[0])) aim.done(at); } else set({ chosen: name && objects.includes(name) ? name : null }); }}>
          {layers.path && planned && <Path points={planned} color="--accent-line" dashed />}
          {layers.path && !watching && <Trail device={device.id} task={moving?.id ?? null} color={device.simulated ? "--accent" : "--hot"} />}
          {layers.places && Object.entries(scene.locations).map(([name, p]) => <PlaceMark key={name} position={p.position.value as Vec3} size={p.size?.value} heading={p.heading?.value} />)}
          {layers.limits && <Bounds bounds={scene.bounds} />}
          {layers.frames && frames && Object.entries(frames).filter(([, f]) => !f.moves).map(([name, f]) => <Triad key={name} size={size * 0.12} position={f.position.value as Vec3} quaternion={f.orientation.value} />)}
          {layers.frames && online && !watching && <MovingFrame device={device.id} size={size * 0.1} />}
          {layers.scan && online && !watching && lidar && <Scan device={device.id} mount={frames?.["lidar"]?.position.value} />}
          {layers.map && floor && <FloorMap map={floor} />}
        </Viewport>
      ) : (
        <div className="grid place-items-center bg-surface">
          {error ? <Empty title="This machine has no picture" icon={<Box />}>{error.message}</Empty> : online ? <Loading>Loading the machine</Loading>
            : device.link === "starting" ? <Loading>Connecting</Loading> : <Empty title={`${device.id} is not connected`} icon={<Box />} action={<Connect device={device} />}>{c.detail || "Connect it to see and operate it."}</Empty>}
        </div>
      )}
      <div className="pointer-events-none absolute top-3 left-3 grid max-w-[min(26rem,calc(100%-1.5rem))] gap-1 rounded-md border bg-surface px-2.5 py-1.5">
        <div className="flex items-center gap-2"><span className="font-medium">{device.id}</span><Reality simulated={device.simulated} /><State tone={c.tone} className="text-ink-2">{c.text}</State></div>
        {online && c.detail && <p className="text-ink-2" role="status">{c.detail}</p>}
      </div>
      {main && aim && <div className="absolute inset-x-0 bottom-4 flex justify-center"><div className="flex items-center gap-3 rounded-lg border border-accent-line bg-surface px-3 py-2 shadow-float" role="status"><Crosshair className="size-4 stroke-[1.5] text-accent-ink" aria-hidden />Click where the {aim.title.toLowerCase()} should be<Button size="sm" onClick={() => set({ aim: null })}>Cancel</Button></div></div>}
      {!(main && aim) && (watching ? <ReplayBar /> : task ? <TaskBar key={task.id} task={task} device={device} /> : live && c.tone === "good" && <span className="pointer-events-none absolute right-3 bottom-3 rounded-md border bg-surface px-2.5 py-1 text-ink-2">Waiting for a task</span>)}
    </div>
  );
}

function labelsOf(scene: Scene, poses: Poses, objects: string[], places: boolean, chosen: string | null, frames: Frames | undefined): Label[] {
  return [
    ...objects.map((name): Label => { const lift = topOf(scene, name), off = (by: number) => (): Vec3 | undefined => { const p = poses.of(name); return p && [p[0]!, p[1]!, p[2]! + by]; }; return { id: name, text: plain(name), strong: name === chosen, at: off(lift), below: off(-lift) }; }),
    ...(places ? Object.entries(scene.locations).map(([name, p]): Label => { const [x, y, z] = p.position.value as Vec3; return { id: `place:${name}`, text: p.label, at: p.size ? [x + p.size.value[0]! / 2, y, z] : p.heading ? [x, y - 0.75, z] : [x, y, z + 0.05] }; }) : []), // beside a shelf, in front of a station, above a point
    ...(frames ? Object.entries(frames).filter(([, f]) => !f.moves || f.body).map(([name, f]): Label => ({ id: `frame:${name}`, text: `${plain(name)} frame`, at: f.body ? () => poses.of(f.body!)?.slice(0, 3) as Vec3 | undefined : f.position.value as Vec3 })) : []),
  ];
}

export function Connect({ device, size }: { device: Device; size?: "sm" | "md" }) {
  const can = useCan("operator"), run = useAction(() => yantra.post("/api/v1/devices/{device}/connect", { path: { device: device.id } }), { stale: ["devices"] });
  return can ? <Button variant="primary" {...(size ? { size } : {})} busy={run.isPending} onClick={() => run.mutate()}>Connect</Button> : null;
}

/** What the machine is doing now, with a software stop. */
function TaskBar({ task, device }: { task: Task; device: Device }) {
  const live = useUi((s) => s.progress[task.id]), can = useCan("operator"), paused = task.state === "paused", pausable = device.capabilities.find((c) => c.name === task.capability)?.pausable === true;
  const act = useAction((action: "cancel" | "pause" | "resume") => yantra.post("/api/v1/tasks/{task}/{action}", { path: { task: task.id, action } }), { stale: ["tasks"] });
  const part = live?.progress ?? task.progress, stage = task.state === "queued" ? "Waiting for the machine" : paused ? "Paused" : live?.stage || task.stage;
  return (
    <div className="absolute inset-x-4 bottom-4 mx-auto flex max-w-xl items-center gap-4 rounded-lg border bg-surface px-3 py-2 shadow-float">
      <div className="grid min-w-0 flex-1 gap-1.5"><div className="flex justify-between gap-3"><span className="truncate font-medium">{title(task.capability)}</span><span className="truncate text-ink-2">{stage}</span></div>{!isOpenEnded(task) && <Meter value={part} tone={device.simulated ? "accent" : "hot"} label="Progress" />}</div>
      {can && <div className="flex gap-1.5">
        {pausable && <Button disabled={act.isPending || task.state === "queued"} onClick={() => act.mutate(paused ? "resume" : "pause")}>{paused ? <><Play aria-hidden />Continue</> : <><Pause aria-hidden />Pause</>}</Button>}
        <Button variant="danger" disabled={act.isPending} onClick={() => act.mutate("cancel")} title="Stops this task. This is not an emergency stop."><Square className="fill-current" aria-hidden />Stop</Button>
      </div>}
    </div>
  );
}
