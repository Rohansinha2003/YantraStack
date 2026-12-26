"use client";

import { useEffect, useRef, useState } from "react";
import { QueryClient, useMutation, useQuery, type UseQueryResult } from "@tanstack/react-query";
import { Yantra, YantraError, type EventMessage, type MessageOf, type Request, type Schemas, type StateMessage } from "@yantrastack/sdk";
import { toast, useUi } from "./store.ts";
import { sentence } from "./words.ts";

/** The connection to the service that delivered this page. */
export const yantra = new Yantra();
export type Me = Schemas["Me"];
type Role = Me["role"];

export const queries = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 2_000, refetchOnWindowFocus: true,
      retry: (count, error) => error instanceof YantraError && error.status === 0 && count < 2, // only when nobody answered
    },
  },
});
queries.getQueryCache().subscribe((e) => {
  const error = e.query.state.error;
  if (e.type === "updated" && error instanceof YantraError && error.status === 401 && e.query.queryKey[0] !== "me") void queries.invalidateQueries({ queryKey: ["me"] });
});

export const say = (error: unknown): string => (error instanceof Error ? error.message : String(error));
export const refresh = (...keys: string[]) => Promise.all(keys.map((key) => queries.invalidateQueries({ queryKey: [key] })));

/** An action with its own error message, and the data it makes outdated. */
export function useAction<Input = void, Output = unknown>(run: (input: Input) => Promise<Output>, options: { stale?: string[]; done?: string | ((output: Output, input: Input) => string); quiet?: boolean; onDone?: (output: Output, input: Input) => void } = {}) {
  return useMutation<Output, Error, Input>({
    mutationFn: run,
    onSuccess: async (output, input) => {
      if (options.done) toast("good", typeof options.done === "string" ? options.done : options.done(output, input));
      options.onDone?.(output, input);
      await refresh(...(options.stale ?? []), "audit"); // whatever somebody does is in the audit log
    },
    onError: (error) => { if (!options.quiet) toast("crit", say(error)); },
  });
}

// --- Data that several pages use ---

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: () => yantra.get("/api/v1/auth/me"), staleTime: 60_000, retry: (n, e) => !(e instanceof YantraError && e.status) && n < 1 });
const RANK: Record<Role, number> = { viewer: 0, operator: 1, admin: 2 };
/** Whether the person signed in may do what this role may do. */
export const useCan = (role: Role) => { const me = useMe().data; return me ? RANK[me.role] >= RANK[role] : false; };

export const useDevices = () => useQuery({ queryKey: ["devices"], queryFn: () => yantra.get("/api/v1/devices"), refetchInterval: 10_000 });
export const useDevice = (id: string | null) => { const all = useDevices(); return { ...all, device: all.data?.find((d) => d.id === id) }; };
export const useSystem = () => useQuery({ queryKey: ["system"], queryFn: () => yantra.get("/api/v1/system"), refetchInterval: 10_000 });
export const useDrivers = () => useQuery({ queryKey: ["drivers"], queryFn: () => yantra.get("/api/v1/drivers"), staleTime: 30_000 });
export const useTasks = (query: { device?: string; state?: string; active?: boolean; limit?: number } = {}, enabled = true) =>
  useQuery({ queryKey: ["tasks", query], queryFn: () => yantra.get("/api/v1/tasks", { query }), refetchInterval: 5_000, enabled });
export const useApps = () => useQuery({ queryKey: ["apps"], queryFn: () => yantra.get("/api/v1/apps"), refetchInterval: 5_000 });
export const useNotices = () => useQuery({ queryKey: ["events", "notices"], queryFn: () => yantra.get("/api/v1/events", { query: { severity: "warning,error,critical", limit: 30 } }), staleTime: 10_000 });
export const usePreferences = () => useQuery({ queryKey: ["preferences"], queryFn: () => yantra.get("/api/v1/preferences"), staleTime: 60_000 });
export async function prefer(key: string, value: unknown) {
  queries.setQueryData(["preferences"], (old: Record<string, unknown> | undefined) => ({ ...old, [key]: value }));
  await yantra.put("/api/v1/preferences/{key}", { path: { key }, body: { value } });
}
/** A question answered by the device's driver, such as "scene" or "frames". */
export const useDeviceQuery = <T,>(device: string, name: string, enabled = true, params: Record<string, string | number> = {}): UseQueryResult<T> =>
  useQuery({ queryKey: ["query", device, name, params], queryFn: () => yantra.get("/api/v1/devices/{device}/query/{name}", { path: { device, name }, query: params as never }) as Promise<T>, enabled, staleTime: 60_000 });

export type Param = Schemas["Param"];
export type Params = Record<string, Param>;
export type Capability = Schemas["Capability"];
export type Driver = Schemas["DriverOut"];
export type App = Schemas["AppOut"];
export interface Place { label: string; position: { value: number[] }; size?: { value: number[] }; heading?: { value: number }; free?: number }

// --- Live data ---

/** Follow live data without re-rendering. The listener may change between renders. */
export function useLive<R extends Request>(request: R | null, listener: (data: MessageOf<R>) => void, onError?: (error: YantraError) => void): void {
  const last = useRef({ listener, onError });
  useEffect(() => { last.current = { listener, onError }; });
  const key = request && JSON.stringify(request);
  useEffect(() => {
    if (!key) return;
    return yantra.stream.subscribe(JSON.parse(key) as R, (d) => last.current.listener(d), (e) => last.current.onError?.(e));
  }, [key]);
}

/** The newest state of a device, a few times a second. Null until the first message and while it is away. */
export function useDeviceState(device: string | null, channels: string[], hz = 5): StateMessage | null {
  const [state, setState] = useState<{ of: string; message: StateMessage } | null>(null);
  const key = `${device}:${channels.join(",")}`;
  useLive(device ? { what: "device", device, hz, channels } : null, (message) => setState({ of: key, message }));
  return state?.of === key ? state.message : null;
}

const DEVICE_TOPICS = /^(device\.(state|removed|armed|disarmed)|task\.recovered)$/;
/** Keeps everything on screen current: each event refreshes the data it is about. Used once, by the shell. */
export function useEvents(): void {
  const set = useUi((s) => s.set);
  useEffect(() => yantra.stream.onStatus((link) => {
    const before = useUi.getState().link;
    set({ link });
    if (link === "online" && before !== "online" && before !== "idle" && before !== "connecting") void queries.invalidateQueries();
    if (link === "no-runtime") void refresh("system", "devices");
    if (link === "signed-out") void refresh("me");
  }), [set]);
  useLive({ what: "events" }, (e: EventMessage) => {
    const { advance, settle } = useUi.getState(), task = String(e.data["task"] ?? "");
    if (e.topic === "task.progress") return advance(task, Number(e.data["progress"] ?? 0), String(e.data["stage"] ?? ""));
    if (e.topic === "task.state") {
      if (["completed", "failed", "cancelled", "faulted"].includes(String(e.data["to"]))) settle(task);
      void refresh("tasks", "task", "resources");
    }
    if (DEVICE_TOPICS.test(e.topic)) void refresh("devices", "query", "device-history");
    if (e.topic.startsWith("app.")) void refresh("apps", "registry");
    if (e.topic === "config.changed") void refresh("settings");
    if (e.topic === "discovery.changed") void refresh("ports");
    if (e.severity !== "info" && e.severity !== "debug") {
      toast(e.severity === "warning" ? "warn" : "crit", sentence(e));
      setTimeout(() => void refresh("events"), 600); // the database follows a moment later
    }
  });
}
