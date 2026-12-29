"use client";

import { Operate } from "@/components/workspace/operate";
import { Value } from "@/components/workspace/value";
import { Facts, Note, Panel } from "@/components/ui/panel";
import { ago, duration, memory, moment, num } from "@/lib/format";
import { isRobot, plain, type Device } from "@/lib/words";
import { partsOf } from "./tree.tsx";

export interface Descriptor { manufacturer: string; model: string; hardware_revision: string; serial: string; protocol: string; firmware_version: string; calibration: { status: string; revision?: string }; frames: string[]; /** Names of its cameras, for a machine without a 3D scene */ cameras?: string[]; limits: Record<string, unknown>; units: Record<string, string>; simulation?: { level: string; note: string; validated_against_hardware: boolean } }
/** Empty until the machine has been connected once. */
export const describe = (d: Device) => (d.descriptor && "calibration" in d.descriptor ? (d.descriptor as unknown as Descriptor) : null);
const known = (text: string | undefined) => text || <span className="text-ink-3">not reported</span>;

/** What the machine is, what it can do and how it is set up. */
export function Overview({ device: d }: { device: Device }) {
  const x = describe(d), status = (d.status ?? {}) as { uptime_ms?: number; free_memory_bytes?: number | null; reset_reason?: string }, process = d.process as { cpu_seconds: number; memory_bytes: number; pid: number } | null;
  return (
    <div className="grid items-start gap-4 xl:grid-cols-2">
      {d.fault && <Note tone="crit" title={d.fault.message} className="xl:col-span-2">{d.link === "faulted" ? "Check the cable and the power, then connect again." : ""}</Note>}
      {x?.simulation && <Note title={`Simulated: ${x.simulation.level}`} className="xl:col-span-2">{x.simulation.note}{x.simulation.validated_against_hardware ? "" : " It has not been compared with a physical machine."}</Note>}
      <Panel title="Properties">
        {x ? <Facts items={[
          ["Manufacturer", known(x.manufacturer)], ["Model", known(x.model)], ["Hardware revision", known(x.hardware_revision)], ["Serial number", x.serial ? <span className="font-mono text-xs">{x.serial}</span> : known("")], ["Firmware", known(x.firmware_version)], ["Protocol", known(x.protocol)],
          ["Calibration", plain(x.calibration.status) + (x.calibration.revision ? `, revision ${x.calibration.revision}` : "")], ["Parts", partsOf(d).join(", ") || "none declared"], ...(x.frames.length ? [["Frames", x.frames.join(", ")] as [string, string]] : []),
        ]} /> : <p className="text-ink-2">A machine describes itself when it connects.{d.last_seen_at ? ` It was last connected ${ago(d.last_seen_at)}.` : ""}</p>}
      </Panel>
      <div className="grid content-start gap-4">
        <Panel title="Connection">
          <Facts items={[
            ["Driver", `${d.driver} ${d.driver_version}`], ["Last seen", d.last_seen_at ? moment(d.last_seen_at) : "never"], ["At start", d.auto_connect ? "connects by itself" : "waits until somebody connects it"],
            ...(status.uptime_ms !== undefined ? [["Board running for", duration(status.uptime_ms / 1000)] as [string, string]] : []), ...(status.reset_reason ? [["Last restart", plain(status.reset_reason)] as [string, string]] : []), ...(status.free_memory_bytes ? [["Free board memory", `${num(status.free_memory_bytes)} bytes`] as [string, string]] : []),
            ...(process ? [["Driver process", `number ${process.pid}, ${memory(process.memory_bytes)}, ${duration(process.cpu_seconds)} of processor time`] as [string, string]] : []),
          ]} />
        </Panel>
        <Panel title="Configuration">
          {Object.keys(d.config).length ? <Facts items={Object.entries(d.config).map(([k, v]) => [plain(k), <Value key={k} value={v} />])} /> : <p className="text-ink-2">Everything is as the driver sets it.</p>}
          <p className="pt-2 text-xs text-ink-3">To change it, remove the machine and add it again. Its history stays.</p>
        </Panel>
        {x && Object.keys(x.limits).length > 0 && <Panel title="Limits"><Facts items={Object.entries(x.limits).map(([k, v]) => [plain(k), <Value key={k} value={v} />])} /></Panel>}
      </div>
      {!isRobot(d) && d.link === "online" && d.capabilities.length > 0 && <Panel title="Operations" flush className="xl:col-span-2"><div className="border-t"><Operate device={d} suggest={{}} all /></div></Panel>}
    </div>
  );
}
