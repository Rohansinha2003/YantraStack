"use client";

import { create } from "zustand";
import type { StreamStatus } from "@yantrastack/sdk";
import type { Units } from "./format.ts";

export type Theme = "system" | "light" | "dark";
export interface Toast { id: number; tone: "neutral" | "good" | "warn" | "crit"; text: string; detail?: string | undefined }

interface Ui {
  link: StreamStatus;
  /** Progress of running tasks, straight from the event stream. */
  progress: Record<string, { progress: number; stage: string }>;
  toasts: Toast[];
  theme: Theme;
  units: Units;
  railOpen: boolean;
  set: (part: Partial<Pick<Ui, "link" | "theme" | "units" | "railOpen">>) => void;
  toast: (toast: Omit<Toast, "id">) => void;
  dismiss: (id: number) => void;
  advance: (task: string, progress: number, stage: string) => void;
  settle: (task: string) => void;
}

let next = 0;
export const useUi = create<Ui>((set) => ({
  link: "idle", progress: {}, toasts: [], theme: "system", units: { angle: "deg", length: "mm" }, railOpen: true,
  set: (part) => set(part),
  toast: (toast) => {
    const id = ++next;
    set((s) => ({ toasts: [...s.toasts.filter((t) => t.text !== toast.text).slice(-3), { ...toast, id }] }));
    setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), toast.tone === "crit" ? 12_000 : 5_000);
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  advance: (task, progress, stage) => set((s) => ({ progress: { ...s.progress, [task]: { progress, stage } } })),
  settle: (task) => set((s) => {
    if (!(task in s.progress)) return s;
    const { [task]: _, ...rest } = s.progress;
    return { progress: rest };
  }),
}));

export const toast = (tone: Toast["tone"], text: string, detail?: string) => useUi.getState().toast({ tone, text, detail });
