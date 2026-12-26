"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useDeviceQuery, useLive } from "@/lib/api";
import type { Device } from "@/lib/words";
import { Poses, type Scene } from "@/components/viewport/model";

/** The shapes of a machine and where they are right now. `replay` stops the live poses while a recording is shown. */
export function useMachine(device: Device | undefined, { hz = 30, replay = false }: { hz?: number; replay?: boolean } = {}) {
  const online = device?.link === "online", id = device?.id ?? "";
  const query = useDeviceQuery<Scene>(id, "scene", online), scene = query.data;
  const poses = useMemo(() => new Poses(), [id]); // eslint-disable-line react-hooks/exhaustive-deps
  const names = useRef<string[]>([]), [live, setLive] = useState(false);
  names.current = scene?.moving ?? [];
  useEffect(() => { if (!online) setLive(false); }, [online]);
  useLive(online && scene && !replay ? { what: "device", device: id, hz, channels: ["poses"] } : null, (m) => {
    const rows = m.channels["poses"]?.bodies as number[][] | undefined;
    if (!rows) return;
    poses.set(names.current, rows);
    if (!live) setLive(true);
  });
  return { scene, poses, live, error: query.error };
}
