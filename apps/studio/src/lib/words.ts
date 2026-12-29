import type { Schemas } from "@yantrastack/sdk";
import { num } from "./format.ts";

export type Device = Schemas["DeviceOut"];
export type Task = Schemas["TaskOut"];
export type Tone = "neutral" | "accent" | "good" | "warn" | "crit" | "hot";

/** "arm.pick_and_place" is "Pick and place" to a person. */
export function title(capability: string): string {
  const words = capability.slice(capability.indexOf(".") + 1).replaceAll("_", " ").replaceAll(".", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
export const plain = (name: string) => name.replaceAll("_", " ");
export const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export type Kind = "arm" | "scara" | "gantry" | "rover" | "humanoid" | "quadruped" | "board" | "computer" | "camera" | "device";
export function kindOf(d: Pick<Device, "interfaces" | "config" | "driver" | "capabilities">): Kind {
  const has = (name: string) => d.interfaces.includes(name), model = String((d.config as Record<string, unknown>)["model"] ?? "");
  if (has("HumanoidRobot")) return "humanoid";
  if (model === "quadruped" || (has("MobileBase") && d.capabilities.some((c) => c.name === "body.stand"))) return "quadruped"; // it can stand, so it has legs
  if (has("MobileBase")) return "rover";
  if (has("RoboticArm")) return model === "scara" || model === "gantry" ? model : "arm";
  if (/(^|-)(pi|computer)$/.test(d.driver)) return "computer";
  if (has("Sensor") && !has("Camera")) return "board";
  return has("Camera") ? "camera" : "device";
}
/** Work that goes on for as long as somebody steers it. There is no share of it that could be done. */
export const isOpenEnded = (t: Pick<Task, "capability">) => /\.follow_/.test(t.capability);
/** Machines that move and can be shown in the workspace. */
export const isRobot = (d: Pick<Device, "interfaces">) => d.interfaces.some((i) => i === "RoboticArm" || i === "MobileBase" || i === "HumanoidRobot");
/** What the device says it is. Before it was ever connected, only its driver and configuration are known. */
export function modelOf(d: Device): string {
  const model = (d.descriptor as Record<string, unknown> | null)?.["model"], chosen = (d.config as Record<string, unknown>)["model"];
  return model ? String(model) : `Driver ${d.driver}${chosen ? `, ${String(chosen)}` : ""}`;
}

export const LINKS: Record<string, { text: string; tone: Tone }> = {
  offline: { text: "Offline", tone: "neutral" }, starting: { text: "Connecting", tone: "accent" }, online: { text: "Online", tone: "good" },
  faulted: { text: "Fault", tone: "crit" }, reconnecting: { text: "Reconnecting", tone: "warn" },
};
/** The one thing worth knowing about a device right now. */
export function condition(d: Device): { text: string; tone: Tone; detail: string } {
  const link = LINKS[d.link] ?? { text: d.link, tone: "neutral" as Tone };
  if (d.link !== "online") return { ...link, detail: d.fault?.message ?? "" };
  const s = (d.status ?? {}) as { health?: string; message?: string; connection?: string };
  if (s.connection && s.connection !== "ok") return { text: "No contact", tone: "crit", detail: s.message ?? "" };
  if (s.health === "warning") return { text: "Attention", tone: "warn", detail: s.message ?? "" };
  if (s.health && s.health !== "ok") return { text: "Fault", tone: "crit", detail: s.message ?? "" };
  return { ...link, detail: "" };
}

export const STATES: Record<Task["state"], { text: string; tone: Tone }> = {
  created: { text: "Created", tone: "neutral" }, validating: { text: "Checking", tone: "accent" }, queued: { text: "Waiting", tone: "accent" }, running: { text: "Running", tone: "accent" },
  paused: { text: "Paused", tone: "warn" }, completed: { text: "Completed", tone: "good" }, failed: { text: "Failed", tone: "crit" }, cancelled: { text: "Cancelled", tone: "neutral" }, faulted: { text: "Fault", tone: "crit" },
};
export const ACTIVE: ReadonlySet<string> = new Set(["validating", "queued", "running", "paused"]);
export const FINISHED: ReadonlySet<string> = new Set(["completed", "failed", "cancelled", "faulted"]);

/** Programs from the console run as applications named after the person. */
const consoleOf = (app: string) => (app.startsWith("console-") ? app.slice("console-".length) : null);
export const program = (app: string) => (consoleOf(app) ? `The console program of ${consoleOf(app)}` : app);
/** "user:admin" and "app:pick-and-place" as a person would say it. */
export function owner(actor: string): string {
  const [kind, name] = [actor.slice(0, actor.indexOf(":")), actor.slice(actor.indexOf(":") + 1)];
  if (kind === "app") return consoleOf(name) ? program(name) : `App ${name}`;
  return kind === "user" || kind === "" ? name || actor : actor;
}

const PERMISSIONS: [RegExp, (target: string) => string][] = [
  [/^devices\.read(?::(.+))?$/, (t) => (t ? `Read ${t}` : "Read devices, sensors and cameras")],
  [/^tasks\.read(?::(.+))?$/, () => "See tasks and their results"],
  [/^tasks\.run:(.+)$/, (t) => `Run "${title(t)}" (${t})`],
  [/^tasks\.run$/, () => "Run any task"],
  [/^tasks\.cancel(?::(.+))?$/, () => "Stop its own tasks"],
  [/^resources\.lease(?::(.+))?$/, () => "Reserve a machine while it works"],
];
export function permission(grant: string): string {
  for (const [pattern, say] of PERMISSIONS) {
    const m = pattern.exec(grant);
    if (m) return say(m[1] ?? "");
  }
  return grant;
}

export interface EventLike { topic: string; severity: string; source: string; data: Record<string, unknown> }
/** What happened, in a sentence. */
export function sentence(e: EventLike): string {
  const d = e.data as Record<string, any>;
  const fault = d["fault"] as { message?: string } | null | undefined, error = d["error"] as { message?: string } | null | undefined;
  switch (e.topic) {
    case "device.state":
      if (d["link"] === "online") return `${d["device"]} is online`;
      if (d["link"] === "offline") return `${d["device"]} was disconnected`;
      if (d["link"] === "faulted") return `${d["device"]} has a fault${fault?.message ? `: ${fault.message}` : ""}`;
      return `${d["device"]} is ${d["link"] === "starting" ? "connecting" : d["link"]}`;
    case "device.removed": return `${d["device"]} was removed`;
    case "device.armed": return `${owner(String(d["by"]))} armed ${d["device"]} for physical motion`;
    case "device.disarmed": return `${d["device"]} was disarmed${d["reason"] ? `: ${d["reason"]}` : ""}`;
    case "device.event": return `${d["device"]}: ${plain(String(d["name"]))}${d["data"]?.message ?? d["data"]?.reason ? `. ${d["data"].message ?? d["data"].reason}` : ""}`;
    case "task.state": {
      const what = `${title(String(d["capability"] ?? "task"))} on ${d["device"]}`;
      if (d["to"] === "running") return d["from"] === "paused" ? `${what} continues` : `${what} started`;
      if (error?.message) return `${what} ${d["to"] === "faulted" ? "lost control" : d["to"] === "cancelled" ? "was cancelled" : "failed"}: ${error.message}`;
      return `${what} ${{ created: "was created", validating: "is being checked", queued: "is waiting", completed: "completed", cancelled: "was cancelled", paused: "is paused", failed: "failed", faulted: "lost control" }[String(d["to"])] ?? `is ${d["to"]}`}`;
    }
    case "task.cancelling": return "A task is being stopped";
    case "task.recovered": return `After a restart, a task on ${e.source} was closed as ${d["to"]}. It was not repeated`;
    case "app.state": return `${program(String(d["app"]))} ${{ running: `started${d["device"] ? ` on ${d["device"]}` : ""}`, completed: "finished", stopped: "was stopped", failed: "ended with an error", crashed: "crashed", memory_limit: "was stopped because it used too much memory", time_limit: "was stopped because it used too much processor time" }[String(d["state"])] ?? `ended: ${plain(String(d["state"]))}`}`;
    case "app.installed": return consoleOf(String(d["app"])) ? `${program(String(d["app"]))} was prepared` : `${d["app"]} ${d["version"]} was installed`;
    case "app.removed": return `${program(String(d["app"]))} was removed`;
    case "config.changed": return `The setting ${d["key"]} was changed`;
    case "discovery.changed": { const n = (d["ports"] as unknown[] | undefined)?.length ?? 0; return n ? `Boards and cameras changed: ${num(n)} found` : "No board and no camera is connected"; }
    case "system.started": return `The runtime started (${d["version"]})`;
    case "system.stopping": return "The runtime is stopping";
    default: return `${e.topic} from ${e.source}`;
  }
}
export const toneOf = (severity: string): Tone => (severity === "error" || severity === "critical" ? "crit" : severity === "warning" ? "warn" : "neutral");
