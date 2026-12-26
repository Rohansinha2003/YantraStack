"use client";

import { History, Pause, Play, X } from "lucide-react";
import { useEffect } from "react";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/input";
import { Empty, Loaded } from "@/components/ui/panel";
import type { Poses } from "@/components/viewport/model";
import { useAction, useDeviceQuery, useTasks, yantra } from "@/lib/api";
import { ago, duration } from "@/lib/format";
import { cn } from "@/lib/utils";
import { title, type Device } from "@/lib/words";
import { useWorkspace, type Recording } from "./store.ts";

/** Movements the simulator recorded. Watching one never moves anything. */
export function Replays({ device }: { device: Device }) {
  const list = useDeviceQuery<Recording[]>(device.id, "recordings", device.link === "online"), tasks = useTasks({ device: device.id, limit: 50 }).data?.items, { replay, set } = useWorkspace();
  const load = useAction((task: string) => yantra.get("/api/v1/devices/{device}/query/{name}", { path: { device: device.id, name: "recording" }, query: { task } as never }) as Promise<Recording>, { onDone: (recording) => set({ replay: { recording, time: 0, playing: true, speed: 1 }, path: null }) });
  if (device.link !== "online") return <Empty title="Not connected" icon={<History />}>Recordings are kept while the machine is connected.</Empty>;
  return (
    <Loaded query={list} what="The recordings" empty={<Empty title="No recordings yet" icon={<History />}>Every movement of a simulated machine is recorded. The last eight are kept.</Empty>}>{(all) => (
      <ul>{[...all].reverse().map((r) => {
        const task = tasks?.find((t) => t.id === r.task), active = replay?.recording.task === r.task;
        return <li key={r.task} className="border-b"><button type="button" aria-pressed={active} onClick={() => load.mutate(r.task)} className={cn("focus-inset flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-hover", active && "bg-accent-wash")}><Play className="size-4 stroke-[1.5] text-ink-3" aria-hidden /><span className="grid flex-1"><span className="font-medium">{task ? title(task.capability) : "Movement"}</span><span className="text-xs text-ink-3">{duration(r.duration_s)}{task ? `, ${ago(task.created_at)}` : ""}</span></span></button></li>;
      })}</ul>
    )}</Loaded>
  );
}

/** Drives the picture from a recording, frame by frame. */
export function useReplay(poses: Poses | null) {
  const replay = useWorkspace((s) => s.replay), steer = useWorkspace((s) => s.steer);
  const { playing, speed, recording } = replay ?? {};
  useEffect(() => {
    if (!poses || !playing || !recording) return;
    let last = performance.now(), frame = requestAnimationFrame(function tick(now) {
      const r = useWorkspace.getState().replay;
      if (!r) return;
      const time = r.time + ((now - last) / 1000) * r.speed;
      last = now;
      if (time >= r.recording.duration_s) return steer({ time: r.recording.duration_s, playing: false });
      steer({ time });
      frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, [poses, playing, speed, recording, steer]);
  useEffect(() => {
    if (!poses || !replay?.recording.poses) return;
    const frames = replay.recording.poses, at = Math.min(frames.length - 1, Math.max(0, Math.round(replay.time * replay.recording.hz)));
    poses.set(replay.recording.bodies, frames[at]!, false);
  }, [replay, poses]);
}

export function ReplayBar() {
  const { replay, steer, set } = useWorkspace();
  if (!replay) return null;
  const { recording: r, time, playing, speed } = replay, ended = time >= r.duration_s;
  return (
    <div className="absolute inset-x-4 bottom-4 mx-auto flex max-w-2xl items-center gap-3 rounded-lg border border-warn bg-surface px-3 py-2 shadow-float">
      <Button size="icon" aria-label={playing ? "Pause" : "Play"} onClick={() => steer(playing ? { playing: false } : { playing: true, ...(ended ? { time: 0 } : {}) })}>{playing ? <Pause /> : <Play />}</Button>
      <div className="grid min-w-0 flex-1 gap-1"><div className="flex justify-between gap-2 text-xs"><span className="font-medium">Recording, not live</span><span className="tabular font-mono text-ink-2">{time.toFixed(1)} / {r.duration_s.toFixed(1)}{"\u202f"}s</span></div>
        <input type="range" aria-label="Position in the recording" min={0} max={r.duration_s} step={1 / r.hz} value={time} onChange={(e) => steer({ time: Number(e.target.value), playing: false })} className="slider w-full" /></div>
      <Segmented label="Playback speed" value={String(speed) as "0.25" | "1" | "2"} onChange={(v) => steer({ speed: Number(v) })} options={[{ value: "0.25", label: "¼×" }, { value: "1", label: "1×" }, { value: "2", label: "2×" }]} />
      <Button size="icon" variant="ghost" aria-label="Back to live" onClick={() => set({ replay: null })}><X /></Button>
    </div>
  );
}
