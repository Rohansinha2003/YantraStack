"use client";

import { useThree } from "@react-three/fiber";
import { useEffect, useRef, useState } from "react";
import { Dots, Path, Triad } from "@/components/viewport/parts";
import { scanPoints, type Lidar, type Vec3 } from "@/components/viewport/model";
import { useLive } from "@/lib/api";

/** Parts of the picture that follow live values on their own, so that the rest of the page need not draw again. */

interface Moving { tool?: { position: { value: number[] }; orientation: { value: number[] } }; base?: { position: { value: number[] }; heading: { value: number } }; lidar?: Lidar }
const spot = (c: Moving): Vec3 | undefined => { const p = c.tool?.position.value ?? c.base?.position.value; return p && [p[0]!, p[1]!, p[2] ?? 0.03]; };

/** Where the tool or the robot really went during a task. It stays until the next task starts. */
export function Trail({ device, task, color }: { device: string; task: string | null; color: string }) {
  const [points, setPoints] = useState<Vec3[]>([]), of = useRef<string | null>(null);
  useEffect(() => { if (task && of.current !== task) { of.current = task; setPoints([]); } }, [task]);
  useLive(task ? { what: "device", device, hz: 15, channels: ["tool", "base"] } : null, (m) => {
    const p = spot(m.channels as Moving);
    if (!p) return;
    setPoints((old) => { const last = old.at(-1); return last && Math.hypot(p[0] - last[0], p[1] - last[1], p[2] - last[2]) < 0.003 ? old : [...old.slice(-1499), p]; });
  });
  return points.length > 1 ? <Path points={points} color={color} width={3} /> : null;
}

/** The coordinate frame that moves with the machine: its tool or its base. */
export function MovingFrame({ device, size }: { device: string; size: number }) {
  const [at, setAt] = useState<{ p: Vec3; q: number[] } | null>(null), invalidate = useThree((s) => s.invalidate);
  useLive({ what: "device", device, hz: 20, channels: ["tool", "base"] }, (m) => {
    const c = m.channels as Moving, p = spot(c), h = (c.base?.heading.value ?? 0) / 2;
    if (p) { setAt({ p, q: c.tool?.orientation.value ?? [Math.cos(h), 0, 0, Math.sin(h)] }); invalidate(); }
  });
  return at && <Triad size={size} position={at.p} quaternion={at.q} />;
}

/** What the laser scanner sees at this moment, on the floor plan. */
export function Scan({ device, mount }: { device: string; mount: readonly number[] | undefined }) {
  const [points, setPoints] = useState<[number, number][]>([]);
  useLive({ what: "device", device, hz: 8, channels: ["lidar", "base"] }, (m) => {
    const c = m.channels as Moving;
    if (c.lidar && c.base) setPoints(scanPoints(c.lidar, c.base.position.value as [number, number], c.base.heading.value, mount));
  });
  return <Dots points={points} z={0.27} size={4} />;
}
