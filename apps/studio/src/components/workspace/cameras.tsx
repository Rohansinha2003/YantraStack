"use client";

import { Camera, Download } from "lucide-react";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Field, Select, Switch } from "@/components/ui/input";
import { Empty, Loading, Note } from "@/components/ui/panel";
import { yantra } from "@/lib/api";
import { num, quantity } from "@/lib/format";
import { useUi } from "@/lib/store";
import { save } from "@/lib/utils";
import { plain, type Device } from "@/lib/words";

/** Pictures from the machine's cameras, with what the vision module finds and measures in them. */
export function Cameras({ device, cameras }: { device: Device; cameras: string[] }) {
  // The names arrive after the first drawing when the page is opened by its address.
  const [picked, setCamera] = useState(""), camera = cameras.includes(picked) ? picked : cameras.includes("top") ? "top" : (cameras[0] ?? ""), [live, setLive] = useState(true), [boxes, setBoxes] = useState(true), [second, setSecond] = useState(false), units = useUi((s) => s.units);
  const seen = useQuery({
    queryKey: ["see", device.id, camera, second], queryFn: ({ signal }) => yantra.get("/api/v1/ai/see", { query: { device: device.id, camera, ...(second ? { model: "shapes" } : {}) }, signal }),
    enabled: device.link === "online" && !!camera, refetchInterval: live ? 350 : false, refetchOnWindowFocus: false, retry: false, placeholderData: (old) => old, gcTime: 5_000,
  });
  if (device.link !== "online") return <Empty title="Not connected" icon={<Camera />}>Connect it to see its pictures.</Empty>;
  if (!cameras.length) return <Empty title="No camera" icon={<Camera />}>This machine has no camera.</Empty>;
  const s = seen.data, flat = s?.depth === false; // an ordinary camera: nothing in its picture can be located
  return (
    <div className="grid gap-3 p-4">
      <div className="flex items-end gap-3">
        <Field label="Camera" className="flex-1">{(ids) => <Select {...ids} value={camera} onChange={setCamera} options={cameras.map((c) => ({ value: c, label: plain(c) }))} />}</Field>
        <Button size="icon" aria-label="Save the picture" disabled={!s} onClick={() => s && save(`${device.id}-${camera}.jpg`, Uint8Array.from(atob(s.image), (c) => c.charCodeAt(0)), "image/jpeg")}><Download /></Button>
      </div>
      <div className="relative overflow-hidden rounded-md border bg-navy" style={{ aspectRatio: s ? `${s.width} / ${s.height}` : "4 / 3" }}>
        {s ? <img src={`data:image/jpeg;base64,${s.image}`} alt={`Picture from the camera ${plain(camera)}: ${s.objects.map((o) => o.label).join(", ") || "no known object"}`} className="block size-full" /> : <div className="text-white [&>div]:text-inherit"><Loading>Waiting for a picture</Loading></div>}
        {s && boxes && (
          <svg viewBox={`0 0 ${s.width} ${s.height}`} className="absolute inset-0 size-full" aria-hidden>
            {s.objects.map((o, i) => { const [x, y, w, h] = o.box as [number, number, number, number]; return <g key={i}><rect x={x - 2} y={y - 2} width={w + 4} height={h + 4} fill="none" stroke="#fff" strokeWidth={3.5} rx={3} /><rect x={x - 2} y={y - 2} width={w + 4} height={h + 4} fill="none" stroke="#244fff" strokeWidth={2} rx={3} /><g transform={`translate(${x - 3} ${y - 8})`}><rect x={0} y={-16} width={o.label.length * 7.6 + 10} height={20} rx={3} fill="#244fff" /><text x={5} y={-2} fill="#fff" fontSize={13} fontFamily="var(--font-sans)">{o.label}</text></g></g>; })}
          </svg>
        )}
      </div>
      {seen.error && <Note tone="crit">{seen.error.message}</Note>}
      <div className="grid gap-2">
        {([["Live", live, setLive], ...(flat ? [] : [["Mark what is found", boxes, setBoxes], ["Second opinion from the shape network", second, setSecond]] as const)] as const).map(([name, on, set]) => <label key={name} className="flex items-center justify-between gap-3">{name}<Switch checked={on} onCheckedChange={set} /></label>)}
      </div>
      {flat && <p className="text-ink-2">This camera measures no distance, so nothing can be located in its pictures.{live ? " It stays on while this page is open and live." : ""}</p>}
      {s && !flat && (s.objects.length ? (
        <table className="w-full text-left text-xs [&_td]:border-t [&_td]:py-1.5 [&_th]:pb-1 [&_th]:font-medium [&_th]:text-ink-3">
          <thead><tr><th>Object</th><th className="text-right">Position</th></tr></thead>
          <tbody>{s.objects.map((o, i) => <tr key={i}><td>{o.label}{o.model_says && <span className="block text-ink-3">network: {o.model_says}, {num((o.model_score ?? 0) * 100, 0)}{"\u202f"}%</span>}</td><td className="tabular text-right align-top font-mono">{quantity(o.position, units, units.length === "mm" ? 0 : 3)}</td></tr>)}</tbody>
        </table>
      ) : <p className="text-ink-2">No coloured object is visible.</p>)}
      {s && !flat && <p className="text-xs text-ink-3">{s.simulated ? "The picture is drawn by the simulator. " : ""}Found in {num(s.detect_ms, 0)}{"\u202f"}ms{s.classify_ms ? `, network ${num(s.classify_ms, 1)}\u202fms` : ""}.</p>}
    </div>
  );
}
