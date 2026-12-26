"use client";

import { Plug, Plus, Table2, TrendingUp } from "lucide-react";
import Link from "next/link";
import { useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { SystemMessage } from "@yantrastack/sdk";
import { ChartTable, Legend, LineChart, type Line } from "@/components/charts/line-chart";
import { Glyph } from "@/components/machine/glyph";
import { LiveView } from "@/components/machine/live-view";
import { Reality } from "@/components/machine/reality";
import { Page } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/input";
import { Tooltip } from "@/components/ui/overlay";
import { Empty, Loaded, Meter, Panel, State, toneText } from "@/components/ui/panel";
import { useAction, useApps, useCan, useDevices, useLive, useSystem, useTasks, yantra } from "@/lib/api";
import { ago, bytes, duration, memory, num } from "@/lib/format";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import { condition, isOpenEnded, isRobot, kindOf, modelOf, sentence, STATES, title, toneOf, type Device, type Task } from "@/lib/words";

const RANGES = [{ value: "15", label: "15 min" }, { value: "60", label: "1 h" }, { value: "360", label: "6 h" }, { value: "1440", label: "24 h" }] as const;
type Minutes = (typeof RANGES)[number]["value"];

export function Dashboard() {
  const devices = useDevices(), system = useSystem().data, [minutes, setMinutes] = useState<Minutes>("15");
  const running = useTasks({ active: true, limit: 20 }).data?.items;
  const uptime = system?.runtime?.uptime_s;
  // The machine at work comes first, then any that is connected.
  const shown = useMemo(() => {
    const robots = (devices.data ?? []).filter(isRobot), busy = new Set(running?.map((t) => t.device));
    return robots.find((d) => busy.has(d.id)) ?? robots.find((d) => d.link === "online") ?? robots[0];
  }, [devices.data, running]);
  return (
    <Page title="Dashboard" note={system && <><span className="truncate">{system.platform.name.replace(/\.local$/, "")}</span>{uptime !== undefined && <span className="whitespace-nowrap text-ink-3 max-sm:hidden">running for {duration(uptime)}</span>}</>}
      actions={<Segmented label="Time range of the charts" value={minutes} onChange={setMinutes} options={[...RANGES]} />}>
      <div className="mx-auto grid max-w-[100rem] grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
        {shown ? <LiveView device={shown} className="h-[26rem]" /> : <Panel className="h-[26rem]"><Loaded query={devices} what="The machines">{() => <NoMachines />}</Loaded></Panel>}
        <Machines devices={devices.data} />
        <Computer minutes={Number(minutes)} />
        <div className="grid content-start gap-4"><Health /><Running /></div>
        <Recent />
        <Activity />
      </div>
    </Page>
  );
}

function NoMachines() {
  return <Empty title="No machines yet" icon={<Plug />} action={<Button asChild variant="primary"><Link href="/devices/?add=1"><Plus aria-hidden />Add a machine</Link></Button>}>Connect a board by USB, or add a simulated robot to try everything without hardware.</Empty>;
}

function Machines({ devices }: { devices: Device[] | undefined }) {
  const tasks = useTasks({ active: true, limit: 20 }).data?.items, operator = useCan("operator"), admin = useCan("admin");
  const connect = useAction((id: string) => yantra.post("/api/v1/devices/{device}/connect", { path: { device: id } }), { stale: ["devices"] });
  return (
    <Panel title="Machines" note={devices && `${devices.filter((d) => d.link === "online").length} of ${devices.length} online`} flush className="xl:h-[26rem]" actions={<Button asChild variant="ghost" size="sm"><Link href="/devices/">Manage</Link></Button>}>
      <ul className="h-full overflow-y-auto border-t">
        {devices?.map((d) => {
          const c = condition(d), task = tasks?.find((t) => t.device === d.id);
          return (
            <li key={d.id} className="border-t first:border-t-0">
              <div className="flex items-center gap-3 px-4 py-2.5">
                <Glyph kind={kindOf(d)} className="size-6 shrink-0 text-ink-2" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2"><Link href={`${isRobot(d) ? "/workspace/" : "/devices/"}?device=${encodeURIComponent(d.id)}`} className="truncate font-medium hover:underline">{d.id}</Link><Reality simulated={d.simulated} short /></div>
                  <p className="truncate text-xs text-ink-2">{task ? `${title(task.capability)}` : c.detail || modelOf(d)}</p>
                </div>
                {d.link === "offline" && operator ? <Button size="sm" busy={connect.isPending && connect.variables === d.id} onClick={() => connect.mutate(d.id)}>Connect</Button> : <State tone={c.tone} className="text-xs text-ink-2">{c.text}</State>}
              </div>
            </li>
          );
        })}
        {admin && <li className="border-t first:border-t-0"><Link href="/devices/?add=1" className="focus-inset flex items-center gap-3 px-4 py-3 text-ink-2 hover:bg-hover hover:text-ink"><span className="grid w-6 place-items-center"><Plus className="size-4 stroke-[1.5]" aria-hidden /></span>Add a machine</Link></li>}
      </ul>
    </Panel>
  );
}

/** History from the database, continued by the live values of this second. */
function useComputer(minutes: number) {
  const history = useQuery({ queryKey: ["telemetry", minutes], queryFn: () => yantra.get("/api/v1/system/telemetry", { query: { minutes, points: 240 } }), refetchInterval: 15_000, placeholderData: (old) => old });
  const [latest, setLatest] = useState<SystemMessage | null>(null), recent = useRef<SystemMessage[]>([]);
  useLive({ what: "system" }, (m) => { recent.current = [...recent.current.slice(-59), m]; setLatest(m); });
  const lines = useMemo(() => {
    const total = latest?.memory_total_bytes ?? history.data?.find((s) => s.name === "memory_total_bytes")?.points.at(-1)?.value ?? 1;
    const series = (name: string, live: (m: SystemMessage) => number | undefined, scale = 1) => {
      const old = (history.data?.find((s) => s.name === name)?.points ?? []).map((p) => ({ at: Date.parse(p.at), value: p.value * scale })), last = old.at(-1)?.at ?? 0;
      return [...old, ...recent.current.filter((m) => m.at > last + 1000).flatMap((m) => { const v = live(m); return v === undefined ? [] : [{ at: m.at, value: v }]; })];
    };
    const rate = (points: { at: number; value: number }[]) => points.slice(1).map((p, i) => ({ at: p.at, value: Math.max(0, (p.value - points[i]!.value) / ((p.at - points[i]!.at) / 1000)) }));
    return {
      load: [{ name: "Processor", slot: 1, points: series("cpu_percent", (m) => m.cpu_percent) }, { name: "Memory", slot: 3, points: series("memory_used_bytes", (m) => (m.memory_used_bytes / total) * 100, 100 / total) }] satisfies Line[],
      network: [{ name: "Received", slot: 1, points: rate(series("network_received_bytes", (m) => m.network_received_bytes)) }, { name: "Sent", slot: 2, points: rate(series("network_sent_bytes", (m) => m.network_sent_bytes)) }] satisfies Line[],
    };
  }, [history.data, latest]);
  return { ...lines, latest, stale: history.isPlaceholderData };
}

function Computer({ minutes }: { minutes: number }) {
  const { load, network, latest, stale } = useComputer(minutes), [table, setTable] = useState(false), now = Date.now(), from = now - minutes * 60_000;
  const percent = (v: number) => `${num(v, 0)}\u202f%`, rate = (v: number) => `${bytes(v)}/s`;
  return (
    <Panel title="This computer" actions={<Tooltip text={table ? "Show as charts" : "Show as tables"}><Button variant="ghost" size="icon-sm" aria-label={table ? "Show as charts" : "Show as tables"} onClick={() => setTable(!table)}>{table ? <TrendingUp /> : <Table2 />}</Button></Tooltip>}>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 pb-4 sm:grid-cols-4">
        <Figure name="Processor" value={latest ? percent(latest.cpu_percent) : "–"} />
        <Figure name="Memory" value={latest ? memory(latest.memory_used_bytes) : "–"} note={latest && `of ${memory(latest.memory_total_bytes)}`} />
        <Figure name="Free disk space" value={latest ? bytes(latest.disk_free_bytes) : "–"} note={latest && `of ${bytes(latest.disk_total_bytes)}`} />
        <Figure name="Network" value={latest?.network_received_per_s === undefined ? "–" : rate(latest.network_received_per_s)} note={latest?.network_sent_per_s === undefined ? "" : `in, ${rate(latest.network_sent_per_s)} out`} />
      </dl>
      <div className="grid gap-x-6 gap-y-4 lg:grid-cols-[3fr_2fr]">
        <figure className="min-w-0"><figcaption className="flex items-center justify-between gap-2 pb-2"><span className="font-medium">Load</span><Legend lines={load} /></figcaption>
          {table ? <ChartTable lines={load} unit="%" format={percent} height={200} /> : <LineChart lines={load} unit="%" label="Processor and memory use over time" height={200} domain={[0, 100]} from={from} to={now} format={percent} stale={stale} />}</figure>
        <figure className="min-w-0"><figcaption className="flex items-center justify-between gap-2 pb-2"><span className="font-medium">Network</span><Legend lines={network} /></figcaption>
          {table ? <ChartTable lines={network} unit="" format={rate} height={200} /> : <LineChart lines={network} unit="" label="Network traffic over time" height={200} span={10_000} from={from} to={now} format={rate} stale={stale} />}</figure>
      </div>
    </Panel>
  );
}
function Figure({ name, value, note }: { name: string; value: string; note?: string | null | undefined }) {
  return <div><dt className="text-xs text-ink-3">{name}</dt><dd className="flex items-baseline gap-1.5"><span className="text-xl font-semibold whitespace-nowrap">{value}</span>{note && <span className="truncate text-xs text-ink-3">{note}</span>}</dd></div>;
}

function Health() {
  const checks = useQuery({ queryKey: ["doctor"], queryFn: () => yantra.get("/api/v1/system/doctor"), refetchInterval: 60_000 });
  const open = checks.data?.filter((c) => c.result === "warn" || c.result === "fail") ?? [];
  return (
    <Panel title="Health" actions={<Button asChild variant="ghost" size="sm"><Link href="/settings/?tab=diagnostics">All checks</Link></Button>}>
      <Loaded query={checks} what="The checks">{(all) => open.length === 0
        ? <State tone="good">{num(all.length)} checks passed</State>
        : <ul className="grid gap-2">{open.map((c) => <li key={c.check}><State tone={c.result === "fail" ? "crit" : "warn"} className="font-medium">{c.check}</State><p className="text-ink-2">{c.message}</p></li>)}</ul>}</Loaded>
    </Panel>
  );
}

function Running() {
  const apps = useApps(), active = apps.data?.filter((a) => a.run) ?? [];
  return (
    <Panel title="Applications" note={apps.data && `${active.length} running`} actions={<Button asChild variant="ghost" size="sm"><Link href="/apps/">Manage</Link></Button>}>
      {active.length ? (
        <ul className="grid gap-3">{active.map((a) => (
          <li key={a.name} className="grid gap-1">
            <div className="flex justify-between gap-2"><Link href={`/apps/?app=${a.name}`} className="truncate font-medium hover:underline">{a.manifest.title ?? a.name}</Link><span className="truncate text-ink-2">{a.run!.device}</span></div>
            <Meter value={a.run!.memory_bytes / a.run!.memory_limit_bytes} tone={a.run!.memory_bytes > a.run!.memory_limit_bytes * 0.85 ? "warn" : "accent"} label={`Memory of ${a.name}`} />
            <span className="text-xs text-ink-3">{memory(a.run!.memory_bytes)} of {memory(a.run!.memory_limit_bytes)} memory</span>
          </li>))}</ul>
      ) : <p className="text-ink-2">{apps.data?.length ? "None is running." : "None is installed. Seven come with YantraStack."}</p>}
    </Panel>
  );
}

function Recent() {
  const tasks = useTasks({ limit: 7 });
  return (
    <Panel title="Recent tasks" flush actions={<Button asChild variant="ghost" size="sm"><Link href="/tasks/">All tasks</Link></Button>}>
      <Loaded query={tasks} what="The tasks">{(page) => page.items.length ? <ul className="border-t">{page.items.map((t) => <TaskRow key={t.id} task={t} />)}</ul> : <Empty title="No tasks yet">Open a machine in the workspace and give it something to do.</Empty>}</Loaded>
    </Panel>
  );
}
function TaskRow({ task }: { task: Task }) {
  const live = useUi((s) => s.progress[task.id]), state = STATES[task.state];
  const took = task.started_at && task.finished_at ? duration((task.finished_at - task.started_at) / 1000) : "";
  return (
    <li className="border-t first:border-t-0">
      <Link href={`/tasks/?task=${task.id}`} className="focus-inset grid h-10 grid-cols-[minmax(0,2fr)_minmax(0,1.4fr)_minmax(0,1.2fr)_5rem_6rem] items-center gap-3 px-4 hover:bg-hover">
        <span className="truncate font-medium">{title(task.capability)}</span>
        <span className="flex min-w-0 items-center gap-2 text-ink-2"><span className="truncate">{task.device}</span></span>
        {task.state === "running" && !isOpenEnded(task) ? <span className="flex items-center gap-2"><Meter value={live?.progress ?? task.progress} label="Progress" className="max-w-24" /><span className="tabular text-xs">{num((live?.progress ?? task.progress) * 100, 0)}{"\u202f"}%</span></span> : <State tone={state.tone}>{state.text}</State>}
        <span className="tabular text-right text-ink-2">{took}</span>
        <span className="tabular text-right text-ink-3">{ago(task.created_at)}</span>
      </Link>
    </li>
  );
}

function Activity() {
  const events = useQuery({ queryKey: ["events", "activity"], queryFn: () => yantra.get("/api/v1/events", { query: { limit: 60 } }), refetchInterval: 5_000 });
  // Every task passes through several states. Here only its start and its end count.
  const items = events.data?.items.filter((e) => !(e.topic === "task.state" && ["created", "validating", "queued"].includes(String((e.data as { to?: string }).to)))).slice(0, 9);
  return (
    <Panel title="Activity" flush actions={<Button asChild variant="ghost" size="sm"><Link href="/console/?tab=events">All events</Link></Button>}>
      <Loaded query={events} what="The events">{() => items?.length ? (
        <ul className="border-t py-1.5">{items.map((e) => (
          <li key={e.id} className="grid grid-cols-[0.75rem_1fr_auto] items-baseline gap-2 px-4 py-1"><State tone={toneOf(e.severity)}><span className="sr-only">{e.severity}</span></State><span className="min-w-0 break-words">{sentence(e)}</span><span className={cn("tabular text-xs whitespace-nowrap", toneText("neutral"))}>{ago(e.at)}</span></li>
        ))}</ul>) : <Empty title="Nothing has happened yet" />}</Loaded>
    </Panel>
  );
}
