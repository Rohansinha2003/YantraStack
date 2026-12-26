"use client";

import { create } from "zustand";
import type { Vec3 } from "@/components/viewport/model";

export type Layer = "path" | "names" | "places" | "limits" | "frames" | "scan" | "map";
export interface Recording { task: string; hz: number; frames: number; duration_s: number; bodies: string[]; poses?: number[][][] }

/** What the tabs and the picture of the workspace share. */
interface Workspace {
  layers: Record<Layer, boolean>;
  /** The path of the last plan, in metres. */
  path: number[][] | null;
  chosen: string | null;
  aim: { name: string; title: string; done: (at: Vec3) => void } | null;
  replay: { recording: Recording; time: number; playing: boolean; speed: number } | null;
  toggle: (layer: Layer) => void;
  set: (part: Partial<Pick<Workspace, "path" | "chosen" | "aim" | "replay">>) => void;
  steer: (part: Partial<NonNullable<Workspace["replay"]>>) => void;
  clear: () => void;
}

export const useWorkspace = create<Workspace>((set) => ({
  layers: { path: true, names: true, places: true, limits: false, frames: false, scan: true, map: false },
  path: null, chosen: null, aim: null, replay: null,
  toggle: (layer) => set((s) => ({ layers: { ...s.layers, [layer]: !s.layers[layer] } })),
  set: (part) => set(part),
  steer: (part) => set((s) => (s.replay ? { replay: { ...s.replay, ...part } } : s)),
  clear: () => set({ path: null, chosen: null, aim: null, replay: null }),
}));
