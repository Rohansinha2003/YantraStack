"use client";

import { Bell, Square } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Popover, Tooltip } from "@/components/ui/overlay";
import { Meter, State, toneText } from "@/components/ui/panel";
import { prefer, useAction, useCan, useDevices, useNotices, usePreferences, useSystem, useTasks, yantra } from "@/lib/api";
import { ago, plural } from "@/lib/format";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import { isOpenEnded, sentence, title, toneOf, type Task, type Tone } from "@/lib/words";

const cell = "flex h-full items-center gap-1.5 border-r border-line px-3 max-sm:px-2.5";
/** The same words, shorter on a narrow screen. */
const Words = ({ long, short }: { long: string; short: string }) => <><span className="max-sm:hidden">{long}</span><span className="sm:hidden">{short}</span></>;

/** Always visible: is everything connected, what moves, and may physical machines move? */
export function StatusBar() {
  const link = useUi((s) => s.link), system = useSystem().data, tasks = useTasks({ active: true, limit: 20 }).data?.items ?? [];
  const safety = system?.runtime?.safety;
  const [tone, long, short]: [Tone, string, string] = link === "online" ? ["good", "Runtime connected", "Connected"] : link === "no-runtime" ? ["warn", "Runtime stopped", "Stopped"] : link === "offline" ? ["crit", "No connection", "No connection"] : ["neutral", "Connecting", "Connecting"];
  const motion = safety?.physical_motion_allowed ? "allowed" : "off";
  return (
    <footer className="col-span-2 flex h-8 items-stretch justify-between border-t bg-surface text-xs text-ink-2">
      <div className="flex min-w-0 items-center">
        <div className={cn(cell, "shrink-0")} role="status"><State tone={tone}><Words long={long} short={short} /></State></div>
        {safety && (
          <Tooltip text={safety.physical_motion_allowed ? "Commissioned machines can be armed. Studio cannot replace a hardware emergency stop." : "Physical machines cannot move. An administrator can change this in Settings, Safety."}>
            <Link href="/settings/?tab=safety" className={cn(cell, "focus-inset shrink-0 hover:bg-hover")}>
              {safety.armed.length ? <State tone="hot"><strong className="font-semibold text-hot-ink">Armed: {safety.armed.join(", ")}</strong></State> : <State tone={safety.physical_motion_allowed ? "hot" : "neutral"}><Words long={`Physical motion ${motion}`} short={`Motion ${motion}`} /></State>}
            </Link>
          </Tooltip>
        )}
        {tasks.map((t) => <Running key={t.id} task={t} />).slice(0, 3)}
        {tasks.length > 3 && <Link href="/tasks/" className={cell}>{tasks.length - 3} more</Link>}
      </div>
      <div className="flex shrink-0 items-center">
        <Notices />
        {system && <div className={cn(cell, "border-r-0 border-l font-mono text-ink-3 max-sm:hidden")}>{system.version}</div>}
      </div>
    </footer>
  );
}

function Running({ task }: { task: Task }) {
  const live = useUi((s) => s.progress[task.id]), devices = useDevices().data, can = useCan("operator");
  const stop = useAction(() => yantra.post("/api/v1/tasks/{task}/{action}", { path: { task: task.id, action: "cancel" } }), { stale: ["tasks"] });
  const hardware = devices?.find((d) => d.id === task.device)?.simulated === false;
  return (
    <div className={cn(cell, "min-w-0 gap-2")}>
      <Link href={`/tasks/?task=${task.id}`} className="truncate hover:text-ink">{title(task.capability)}, {task.device}</Link>
      {!isOpenEnded(task) && <Meter value={live?.progress ?? task.progress} tone={hardware ? "hot" : "accent"} label={`Progress of ${title(task.capability)}`} className="w-20 shrink-0 max-sm:hidden" />}
      {can && <Tooltip text="Stop this task. This is not an emergency stop."><button type="button" aria-label={`Stop ${title(task.capability)}`} disabled={stop.isPending} onClick={() => stop.mutate()} className="grid size-5 shrink-0 place-items-center rounded-sm hover:bg-crit-wash hover:text-crit-ink"><Square className="size-3 fill-current" aria-hidden /></button></Tooltip>}
    </div>
  );
}

function Notices() {
  const items = useNotices().data?.items, saved = usePreferences().data;
  const [seen, setSeen] = useState<number | null>(null);
  const last = seen ?? Number(saved?.["notices.seen"] ?? 0);
  const fresh = useMemo(() => (items ?? []).filter((e) => e.id > last).length, [items, last]);
  const read = (open: boolean) => {
    const newest = items?.[0]?.id;
    if (open || !newest || newest <= last) return;
    setSeen(newest);
    void prefer("notices.seen", newest).catch(() => {});
  };
  return (
    <Popover onOpenChange={read} className="grid w-96 grid-rows-[auto_minmax(0,1fr)]" trigger={<button type="button" className={cn(cell, "focus-inset border-r-0 border-l hover:bg-hover", fresh > 0 && "text-ink")} aria-label={fresh ? `${plural(fresh, "new notice")}` : "Notices"}><Bell className="size-3.5 stroke-[1.5]" aria-hidden /><span className="max-sm:hidden">{fresh > 0 ? plural(fresh, "new notice") : "Notices"}</span>{fresh > 0 && <span className="tabular sm:hidden">{fresh}</span>}</button>}>
      <header className="flex items-center justify-between px-4 py-2.5"><h2 className="text-base">Notices</h2><Link href="/console/?tab=events" className="text-xs text-accent-ink hover:underline">All events</Link></header>
      <ul className="max-h-96 overflow-y-auto border-t">
        {items?.length ? items.map((e) => (
          <li key={e.id} className={cn("grid grid-cols-[auto_1fr] gap-x-2 border-t px-4 py-2 first:border-t-0", e.id > last && "bg-inset")}>
            <State tone={toneOf(e.severity)} className="mt-0.5"><span className="sr-only">{e.severity}</span></State>
            <div className="min-w-0"><p className="break-words">{sentence(e)}</p><p className={cn("text-xs", toneText("neutral"))}>{ago(e.at)}</p></div>
          </li>
        )) : <li className="px-4 py-8 text-center text-ink-3">Warnings and errors appear here</li>}
      </ul>
    </Popover>
  );
}
