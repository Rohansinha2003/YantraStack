"use client";

import { Table2, TrendingUp } from "lucide-react";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChartTable, LineChart } from "@/components/charts/line-chart";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/input";
import { Empty, Loaded, Panel } from "@/components/ui/panel";
import { useDeviceState, yantra } from "@/lib/api";
import { display, quantity, type Quantity } from "@/lib/format";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import { capital, plain, type Device } from "@/lib/words";

const RANGES = [{ value: "15", label: "15 min" }, { value: "60", label: "1 h" }, { value: "1440", label: "24 h" }, { value: "10080", label: "7 days" }] as const;
const CHANNEL = ["sensors"];
type Reading = Quantity & { quality?: string; uncertainty?: number };

/** Every sensor with its value now and what was stored in the database. */
export function Readings({ device }: { device: Device }) {
  const [minutes, setMinutes] = useState<(typeof RANGES)[number]["value"]>("60"), [table, setTable] = useState(false), units = useUi((s) => s.units);
  const live = useDeviceState(device.link === "online" ? device.id : null, CHANNEL, 2)?.channels["sensors"] as Record<string, Reading> | undefined;
  const stored = useQuery({ queryKey: ["readings", device.id, minutes], queryFn: () => yantra.get("/api/v1/devices/{device}/readings", { path: { device: device.id }, query: { minutes: Number(minutes), points: 240 } }), refetchInterval: 10_000, placeholderData: (old) => old });
  const now = Date.now(), from = now - Number(minutes) * 60_000;
  return (
    <div className="grid grid-cols-1 gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmented label="Time range" value={minutes} onChange={setMinutes} options={[...RANGES]} />
        <Button onClick={() => setTable(!table)}>{table ? <TrendingUp aria-hidden /> : <Table2 aria-hidden />}{table ? "Show charts" : "Show tables"}</Button>
      </div>
      <Loaded query={stored} what="The readings">{(series) => {
        const names = [...new Set([...Object.keys(live ?? {}), ...series.map((s) => s.name)])];
        if (!names.length) return <Panel><Empty title="No sensor values">{device.link === "online" ? "This machine reports no sensors." : "Connect the machine to record its sensors."}</Empty></Panel>;
        return (
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            {names.map((name) => {
              const s = series.find((x) => x.name === name), l = live?.[name], d = display(l?.unit ?? s?.unit ?? "1", units), points = (s?.points ?? []).map((p) => ({ at: Date.parse(p.at), value: p.value * d.factor })), line = [{ name: plain(name), slot: 1 as const, points }];
              return (
                <Panel key={name} title={capital(plain(name))} note={l?.quality ?? s?.quality} actions={<span className={cn("tabular text-lg font-semibold", !l && "text-ink-3")}>{l ? quantity(l, units) : "not connected"}{l?.uncertainty ? <span className="text-xs font-normal text-ink-3">{` ±\u202f${quantity({ value: l.uncertainty, unit: l.unit }, units)}`}</span> : null}</span>}>
                  {table ? <ChartTable lines={line} unit={d.unit} height={132} /> : <LineChart lines={line} unit={d.unit} label={`${plain(name)} over time`} height={132} from={from} to={now} stale={stored.isPlaceholderData} compact />}
                </Panel>
              );
            })}
          </div>
        );
      }}</Loaded>
      <p className="text-xs text-ink-3">Values are stored every five seconds while the service runs. {device.simulated ? "They come from a simulation." : "Quality says how far a value can be trusted: an uncalibrated sensor shows changes better than absolute values."}</p>
    </div>
  );
}
