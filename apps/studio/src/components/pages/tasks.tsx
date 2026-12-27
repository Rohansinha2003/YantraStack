"use client";

import { ArrowUpRight, Download, ListChecks, Pause, Play, Square, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Reality } from "@/components/machine/reality";
import { useAddress, useNow } from "@/components/shell/hooks";
import { Page } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Segmented, Select } from "@/components/ui/input";
import { Tooltip } from "@/components/ui/overlay";
import { Empty, Loaded, Meter, Note, State, Table } from "@/components/ui/panel";
import { OperationActions, useOperation } from "@/components/workspace/operation";
import { Values } from "@/components/workspace/value";
import { useAction, useCan, useDevices, useMe, yantra } from "@/lib/api";
import { ago, clock, duration, moment, num } from "@/lib/format";
import { useUi } from "@/lib/store";
import { cn, save } from "@/lib/utils";
import { ACTIVE, FINISHED, isOpenEnded, isRobot, owner, STATES, title, type Device, type Task } from "@/lib/words";

const FILTERS = [{ value: "", label: "All" }, { value: "active", label: "Active" }, { value: "completed", label: "Completed" }, { value: "failed", label: "Failed" }, { value: "cancelled", label: "Cancelled" }, { value: "faulted", label: "Faults" }] as const;
type Filter = (typeof FILTERS)[number]["value"];
const took = (t: Task, now: number) => (t.started_at ? ((t.finished_at ?? now) - t.started_at) / 1000 : null);

export function Tasks() {
  const [device, setDevice] = useAddress("device", ""), [filter, setFilter] = useAddress("state", ""), [chosen, choose] = useAddress("task"), devices = useDevices().data;
  const pages = useInfiniteQuery({
    queryKey: ["tasks", "list", device, filter], initialPageParam: "", refetchInterval: 5_000,
    queryFn: ({ pageParam }) => yantra.get("/api/v1/tasks", { query: { limit: 60, device, before: pageParam, ...(filter === "active" ? { active: true } : { state: filter }) } }),
    getNextPageParam: (last) => last.next ?? undefined,
  });
  const items = useMemo(() => pages.data?.pages.flatMap((p) => p.items), [pages.data]), running = items?.some((t) => t.state === "running" || t.state === "paused") ?? false, now = useNow(running ? 500 : 5_000);
  return (
    <Page flush title="Tasks" actions={<>
      <Select aria-label="Machine" className="w-44" value={device} onChange={setDevice} options={[{ value: "", label: "All machines" }, ...(devices ?? []).map((d) => ({ value: d.id, label: d.id }))]} />
      <Segmented label="State" value={filter as Filter} onChange={setFilter} options={[...FILTERS]} />
    </>}>
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <InUse onOpen={choose} />
        <div className="min-h-0 flex-1 overflow-y-auto bg-surface">
          <Loaded query={{ data: items, error: pages.error, refetch: pages.refetch }} what="The tasks" empty={<Empty title={filter || device ? "No task matches" : "No tasks yet"} icon={<ListChecks />} {...(filter || device ? {} : { action: <Button asChild variant="primary"><Link href="/workspace/">Open the workspace</Link></Button> })}>{filter || device ? "Choose another state or machine." : "Give a machine something to do. Everything it did is listed here."}</Empty>}>{(all) => (
            <Table aria-label="Tasks" className="[&_thead]:sticky [&_thead]:top-0 [&_thead]:z-10 [&_thead]:bg-surface">
              <thead><tr><th>Operation</th><th>Machine</th><th>State</th><th className="max-xl:hidden">Started by</th><th className="text-right">Took</th><th className="text-right">When</th></tr></thead>
              <tbody>{all.map((t) => <Row key={t.id} task={t} now={now} active={t.id === chosen} onOpen={() => choose(t.id === chosen ? null : t.id)} />)}</tbody>
            </Table>
          )}</Loaded>
          {pages.hasNextPage && <div className="border-t p-3 text-center"><Button size="sm" busy={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>Show older</Button></div>}
        </div>
      </div>
      {chosen && <Details key={chosen} id={chosen} devices={devices} onClose={() => choose(null)} />}
    </Page>
  );
}

function Row({ task: t, now, active, onOpen }: { task: Task; now: number; active: boolean; onOpen: () => void }) {
  const live = useUi((s) => s.progress[t.id]), state = STATES[t.state], seconds = took(t, now), part = live?.progress ?? t.progress;
  return (
    <tr onClick={onOpen} className={cn("cursor-pointer hover:bg-hover", active && "bg-accent-wash hover:bg-accent-wash")}>
      <td><button type="button" className="focus-inset text-left font-medium" aria-expanded={active}>{title(t.capability)}</button></td>
      <td><span className="flex items-center gap-2">{t.device}<Reality simulated={t.simulated} short /></span></td>
      <td className="min-w-40">{t.state === "running" ? <span className="flex items-center gap-2">{isOpenEnded(t) ? <State tone={state.tone}>{state.text}</State> : <><Meter value={part} label="Progress" tone={t.simulated ? "accent" : "hot"} className="w-20" /><span className="tabular text-xs">{num(part * 100, 0)}{"\u202f"}%</span></>}<span className="truncate text-xs text-ink-3">{live?.stage || t.stage}</span></span> : <State tone={state.tone}>{state.text}</State>}{t.error && <span className="block max-w-md truncate text-xs text-ink-3" title={t.error.message}>{t.error.message}</span>}</td>
      <td className="max-xl:hidden text-ink-2">{owner(t.owner)}</td>
      <td className="tabular text-right">{seconds === null ? <span className="text-ink-3">not started</span> : duration(seconds)}</td>
      <td className="tabular text-right whitespace-nowrap text-ink-3" title={moment(t.created_at)}>{ago(t.created_at, now)}</td>
    </tr>
  );
}

interface Holding { resource: string; holder: string; kind: string; expires_at?: number }
/** Which machines are taken now, and by whom. Only one task can move a machine at a time. */
function InUse({ onOpen }: { onOpen: (task: string) => void }) {
  const list = useQuery({ queryKey: ["resources"], queryFn: () => yantra.get("/api/v1/resources") as Promise<Holding[]>, refetchInterval: 5_000 }), me = useMe().data, now = useNow(list.data?.some((r) => r.expires_at) ? 1000 : null);
  const release = useAction((resource: string) => yantra.delete("/api/v1/devices/{device}/lease", { path: { device: resource.split("/")[0]! } }), { stale: ["resources"] });
  if (!list.data?.length) return null;
  return (
    <section aria-label="Machines in use" className="flex shrink-0 flex-wrap gap-2 border-b bg-inset px-4 py-2.5">
      <h2 className="self-center text-xs font-medium text-ink-2">In use</h2>
      {list.data.map((r) => {
        const [machine, part] = r.resource.split("/"), what = `${machine}, ${part}`;
        return <div key={r.resource} className="flex h-7 items-center gap-2 rounded-md border bg-surface px-2.5 text-xs"><span className="font-medium">{what}</span>
          {r.kind === "lease" ? <span className="text-ink-2">reserved by {owner(r.holder)}{r.expires_at ? ` for ${duration(Math.max(0, (r.expires_at - now) / 1000))}` : ""}</span> : <button type="button" className="text-accent-ink hover:underline" onClick={() => onOpen(r.holder)}>Show the task</button>}
          {r.kind === "lease" && me && r.holder === `user:${me.name}` && <button type="button" className="text-accent-ink hover:underline" onClick={() => release.mutate(r.resource)}>Release</button>}</div>;
      })}
    </section>
  );
}

function Details({ id, devices, onClose }: { id: string; devices: Device[] | undefined; onClose: () => void }) {
  const query = useQuery({ queryKey: ["task", id], queryFn: () => yantra.get("/api/v1/tasks/{task}", { path: { task: id } }) }), t = query.data;
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && !document.querySelector("[role=dialog]")) onClose(); };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <aside aria-label="Task" className="flex min-h-0 w-[27rem] shrink-0 flex-col border-l bg-surface max-lg:absolute max-lg:inset-y-0 max-lg:right-0 max-lg:z-20 max-lg:w-full max-lg:max-w-[27rem] max-lg:shadow-float">
      <Loaded query={query} what="The task">{() => t && <Content task={t} device={devices?.find((d) => d.id === t.device)} onClose={onClose} />}</Loaded>
    </aside>
  );
}

const Block = ({ title: heading, children }: { title: string; children: React.ReactNode }) => <section className="grid gap-2 border-t px-4 py-3"><h3 className="text-xs font-medium text-ink-2">{heading}</h3>{children}</section>;

function Content({ task: t, device, onClose }: { task: Task; device: Device | undefined; onClose: () => void }) {
  const live = useUi((s) => s.progress[t.id]), can = useCan("operator"), active = ACTIVE.has(t.state), now = useNow(active ? 500 : null), state = STATES[t.state], capability = device?.capabilities.find((c) => c.name === t.capability), op = useOperation(device, capability);
  const act = useAction((action: "cancel" | "pause" | "resume") => yantra.post("/api/v1/tasks/{task}/{action}", { path: { task: t.id, action } }), { stale: ["tasks", "task"] });
  const seconds = took(t, now), plan = t.plan as { duration_s?: number; stages?: string[]; issues?: { message: string }[] } | null, details = t.error?.details as Record<string, unknown> | undefined, result = t.result && typeof t.result === "object" ? (t.result as Record<string, unknown>) : null;
  return (
    <>
      <header className="flex items-start justify-between gap-3 px-4 pt-3 pb-3">
        <div className="grid min-w-0 gap-1"><h2 className="truncate text-lg">{title(t.capability)}</h2><div className="flex flex-wrap items-center gap-2 text-ink-2"><State tone={state.tone}>{state.text}</State><Link href={`/devices/?device=${encodeURIComponent(t.device)}`} className="hover:underline">{t.device}</Link><Reality simulated={t.simulated} /></div></div>
        <div className="flex gap-1"><Tooltip text="Save as JSON"><Button size="icon-sm" variant="ghost" aria-label="Save as JSON" onClick={() => save(`${t.id}.json`, JSON.stringify(t, null, 2), "application/json")}><Download /></Button></Tooltip><Button size="icon-sm" variant="ghost" aria-label="Close the details" onClick={onClose}><X /></Button></div>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {active && (
          <div className="grid gap-3 border-t px-4 py-3">
            <div className="grid gap-1.5"><div className="flex justify-between gap-3"><span>{t.state === "queued" ? "Waiting for the machine" : live?.stage || t.stage || "Starting"}</span><span className="tabular text-ink-2">{seconds === null ? "" : duration(seconds)}</span></div>{!isOpenEnded(t) && <Meter value={live?.progress ?? t.progress} tone={t.simulated ? "accent" : "hot"} label="Progress" />}</div>
            {can && <div className="flex gap-2">{capability?.pausable && t.state !== "queued" && <Button disabled={act.isPending} onClick={() => act.mutate(t.state === "paused" ? "resume" : "pause")}>{t.state === "paused" ? <><Play aria-hidden />Continue</> : <><Pause aria-hidden />Pause</>}</Button>}<Button variant="danger" disabled={act.isPending} onClick={() => act.mutate("cancel")}><Square className="fill-current" aria-hidden />Stop</Button></div>}
          </div>
        )}
        {t.error && <div className="px-4 pb-3"><Note tone={t.state === "cancelled" ? "neutral" : "crit"} title={t.error.message}><span className="font-mono text-xs">{t.error.code}</span>{details && Object.keys(details).length > 0 && <div className="mt-1"><Values of={details} /></div>}</Note></div>}
        {Object.keys(t.args).length > 0 && <Block title="Arguments"><Values of={t.args} /></Block>}
        {result && Object.keys(result).length > 0 && <Block title="Result"><Values of={result} /></Block>}
        <Block title="Time">
          <dl className="grid grid-cols-3 gap-3">
            {([["Took", seconds === null ? "–" : duration(seconds)], ["Planned", plan?.duration_s ? duration(plan.duration_s) : "–"], ["Limit", duration(t.timeout_ms / 1000)]] as const).map(([name, value]) => <div key={name}><dt className="text-xs text-ink-3">{name}</dt><dd className="tabular text-base font-medium">{value}</dd></div>)}
          </dl>
        </Block>
        {t.transitions && <Block title="Course"><ol className="grid">{t.transitions.map((x, i) => (
          <li key={x.seq} className="relative grid grid-cols-[1rem_1fr_auto] gap-x-2 pb-3 last:pb-0">
            {i < t.transitions!.length - 1 && <span className="absolute top-3 bottom-0 left-[0.4rem] border-l border-line-strong" aria-hidden />}
            <span className="mt-1.5 ml-0.5 size-2.5 rounded-full border-2 border-surface bg-ink-3 ring-1 ring-line-strong" aria-hidden />
            <span><span className="font-medium">{STATES[x.to_state as Task["state"]]?.text ?? x.to_state}</span>{x.reason && x.reason !== x.to_state && <span className="block text-xs text-ink-3">{x.reason}</span>}</span>
            <span className="tabular text-right text-xs text-ink-3"><span className="block">{clock(x.at)}</span>{i > 0 && <span className="block">+{duration((x.at - t.transitions![i - 1]!.at) / 1000)}</span>}</span>
          </li>
        ))}</ol></Block>}
        {plan?.stages && plan.stages.length > 0 && <Block title="Planned steps"><p className="text-ink-2">{plan.stages.join(", ")}</p></Block>}
        <Block title="Record"><dl className="grid grid-cols-[5.5rem_1fr] gap-x-3 gap-y-1"><dt className="text-ink-3">Started by</dt><dd>{owner(t.owner)}</dd><dt className="text-ink-3">Created</dt><dd>{moment(t.created_at)}</dd><dt className="text-ink-3">Number</dt><dd className="font-mono text-xs break-all">{t.id}</dd></dl></Block>
        {FINISHED.has(t.state) && <Block title="Do it again">
          {device && capability ? <><p className="text-ink-2">Starts a new task with the same arguments. It is planned and checked again.</p><OperationActions device={device} capability={capability} op={op} args={() => t.args} label={t.simulated ? "Run again" : "Run again on hardware"} />{isRobot(device) && <Link href={`/workspace/?device=${encodeURIComponent(device.id)}`} className="inline-flex items-center gap-1 text-accent-ink hover:underline">Watch it in the workspace<ArrowUpRight className="size-3.5" aria-hidden /></Link>}</>
            : <p className="text-ink-2">{device ? "The machine has to be connected, and it has to know this operation." : "This machine is no longer registered."}</p>}
        </Block>}
      </div>
    </>
  );
}
