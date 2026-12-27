"use client";

import { useQuery } from "@tanstack/react-query";
import type { Schemas } from "@yantrastack/sdk";
import { queries, refresh, useAction, yantra } from "@/lib/api";
import { plural } from "@/lib/format";
import { toast } from "@/lib/store";
import { LINKS, title, type Tone } from "@/lib/words";

export type Computer = Schemas["NodeSummary"];
export type Detail = Schemas["NodeDetail"];
export type RemoteDevice = Schemas["NodeDevice"];
export type Command = Schemas["FleetCommandOut"];
export type Method = Schemas["FleetCommandIn"]["method"];
export type Allow = Schemas["Permit"]["allow"];

export const useNodes = () => useQuery({ queryKey: ["fleet", "nodes"], queryFn: () => yantra.get("/api/v1/fleet/nodes"), refetchInterval: 3_000 });
export const useMembership = () => useQuery({ queryKey: ["fleet", "this"], queryFn: () => yantra.get("/api/v1/fleet"), refetchInterval: 5_000 });
const ask = (node: string) => yantra.get("/api/v1/fleet/nodes/{node}", { path: { node } });
export const useNode = (node: string) => useQuery({ queryKey: ["fleet", "node", node], queryFn: () => ask(node), refetchInterval: 2_000 });
/** A removed computer leaves the page at once, so that nothing asks for it any more. */
export const forget = (node: string) => queries.setQueryData<Computer[]>(["fleet", "nodes"], (all) => all?.filter((n) => n.id !== node));

export const ALLOWED: Record<Allow, { label: string; about: string }> = {
  watch: { label: "Watch", about: "See machines, tasks and events. Change nothing." },
  stop: { label: "Watch and stop", about: "Also stop tasks and applications, and disarm machines." },
  operate: { label: "Operate", about: "Also run tasks, start applications and connect machines." },
};
/** The name of a computer without the ending that every Mac has. */
export const short = (name: string) => name.replace(/\.local$/, "");
/** Nobody can say more than that a computer has not reported. It may still work. */
export const stateOf = (c: Pick<Computer, "online" | "problem">): { text: string; tone: Tone } => (!c.online ? { text: "No contact", tone: "warn" } : c.problem ? { text: "Attention", tone: "warn" } : { text: "Online", tone: "good" });
export const conditionOf = (d: RemoteDevice): { text: string; tone: Tone } => {
  const link = LINKS[d.link] ?? { text: d.link, tone: "neutral" as Tone };
  return d.link !== "online" || !d.health || d.health === "ok" ? link : d.health === "warning" ? { text: "Attention", tone: "warn" } : { text: "Fault", tone: "crit" };
};

export function describe(c: Pick<Command, "method" | "params">): string {
  const p = c.params as Record<string, unknown>;
  switch (c.method) {
    case "stop_all": return "Stop everything";
    case "tasks.cancel": return "Stop a task";
    case "tasks.run": return `${title(String(p["capability"]))} on ${p["device"]}`;
    case "apps.start": return `Start ${p["app"]}`;
    case "apps.stop": return `Stop ${p["app"]}`;
    case "devices.connect": return `Connect ${p["device"]}`;
    case "devices.disconnect": return `Disconnect ${p["device"]}`;
    case "devices.disarm": return `Disarm ${p["device"]}`;
    default: return c.method;
  }
}
/** What became of a request, in words that promise nothing unknown. */
export function outcome(c: Command): { text: string; tone: Tone; detail: string } {
  const r = (c.result ?? {}) as { message?: string; stopped?: unknown[] };
  switch (c.state) {
    case "waiting": return { text: "Waiting", tone: "accent", detail: "The computer has not collected it yet" };
    case "delivered": return { text: "Sent", tone: "accent", detail: "The computer has it and has not answered yet" };
    case "done": return { text: "Done", tone: "good", detail: r.stopped ? (r.stopped.length ? `Stopped: ${r.stopped.join(", ")}` : "Nothing was running or armed") : "" };
    case "refused": return { text: "Refused", tone: "crit", detail: r.message ?? "" };
    case "expired": return { text: "Not carried out", tone: "crit", detail: "The computer could not be reached in time" };
    default: return { text: "No answer", tone: "crit", detail: "The computer had it, and nobody knows whether it was carried out" };
  }
}

/** Asks a computer to do something, and follows the request until its outcome is known. */
export function useCommand(node: string, name: string) {
  return useAction(async ({ method, params = {} }: { method: Method; params?: Record<string, unknown> }) => {
    const sent = await yantra.post("/api/v1/fleet/nodes/{node}/commands", { path: { node }, body: { method, params, lasts_s: 15 } });
    for (const ends = Date.now() + 25_000; Date.now() < ends; await new Promise((r) => setTimeout(r, 250))) {
      const now = await ask(node), found = now.commands.find((c) => c.id === sent.id);
      queries.setQueryData(["fleet", "node", node], now);
      if (found && found.state !== "waiting" && found.state !== "delivered") return found;
    }
    return { ...sent, state: "unanswered" as const };
  }, {
    onDone: (c) => {
      const o = outcome(c), stopped = ((c.result ?? {}) as { stopped?: unknown[] }).stopped;
      toast(o.tone === "good" ? "good" : "crit", o.tone === "good" ? (stopped ? (stopped.length ? `${name}: ${plural(stopped.length, "thing")} stopped` : `${name}: nothing was running or armed`) : `${name}: ${describe(c)}, done`) : `${name}: ${describe(c)}. ${o.text}`, o.tone === "good" ? undefined : o.detail);
      void refresh("fleet");
    },
  });
}
export type Send = ReturnType<typeof useCommand>;
