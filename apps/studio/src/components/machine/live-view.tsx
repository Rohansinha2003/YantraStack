"use client";

import { ArrowUpRight, Box } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useMemo } from "react";
import { Button } from "@/components/ui/button";
import { Empty, Loading, Meter } from "@/components/ui/panel";
import type { Label } from "@/components/viewport/model";
import { useTasks } from "@/lib/api";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import { isOpenEnded, modelOf, title, type Device } from "@/lib/words";
import { edge, Reality } from "./reality.tsx";
import { useMachine } from "./use-machine.ts";

export const Viewport = dynamic(() => import("@/components/viewport/viewport"), { ssr: false, loading: () => <Loading>Preparing the view</Loading> });
const Planned = dynamic(() => import("@/components/viewport/parts").then((m) => m.Path), { ssr: false });
const NONE: Label[] = [];

/** One machine, live, with what it is doing. */
export function LiveView({ device, className }: { device: Device; className?: string }) {
  const { scene, poses, live, error } = useMachine(device), tasks = useTasks({ device: device.id, active: true, limit: 1 }).data?.items, task = tasks?.[0];
  const progress = useUi((s) => (task ? s.progress[task.id] : undefined));
  const path = useMemo(() => (task?.plan as { tool_path?: { value: number[][] } } | null | undefined)?.tool_path?.value, [task?.plan]);
  return (
    <div className={cn("relative grid overflow-hidden rounded-lg border", edge(device.simulated), className)}>
      {scene ? <Viewport scene={scene} poses={poses} simulated={device.simulated} labels={NONE} className="min-h-0">{path && <Planned points={path} color="--accent-line" dashed />}</Viewport>
        : <div className="grid place-items-center bg-surface">{error ? <Empty title="This machine has no picture" icon={<Box />}>{error.message}</Empty> : device.link === "online" ? <Loading>Loading the machine</Loading> : <Empty title={`${device.id} is not connected`} icon={<Box />}>Connect it to see it here.</Empty>}</div>}
      <div className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between gap-3 p-4">
        <div className="grid gap-1.5"><div className="flex flex-wrap items-center gap-x-2 gap-y-1"><h2 className="text-lg whitespace-nowrap">{device.id}</h2><Reality simulated={device.simulated} /></div><p className="text-ink-2">{modelOf(device)}</p></div>
        <Button asChild size="sm" className="pointer-events-auto"><Link href={`/workspace/?device=${encodeURIComponent(device.id)}`}>Open workspace<ArrowUpRight aria-hidden /></Link></Button>
      </div>
      <div className="absolute right-4 bottom-4 left-20 flex items-end justify-end">
        {task ? (
          <div className="grid w-72 max-w-full gap-1.5 rounded-md border bg-surface px-3 py-2 shadow-panel">
            <div className="flex justify-between gap-3"><span className="truncate font-medium">{title(task.capability)}</span><span className="truncate text-ink-2">{progress?.stage || task.stage}</span></div>
            {!isOpenEnded(task) && <Meter value={progress?.progress ?? task.progress} tone={device.simulated ? "accent" : "hot"} label="Progress" />}
          </div>
        ) : live && <span className="rounded-md border bg-surface px-2.5 py-1 text-ink-2">Waiting for a task</span>}
      </div>
    </div>
  );
}
