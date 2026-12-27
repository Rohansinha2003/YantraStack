"use client";

import { Ellipsis, OctagonPause, Play, Trash2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Reality } from "@/components/machine/reality";
import { useNow } from "@/components/shell/hooks";
import { Button } from "@/components/ui/button";
import { Confirm, Dialog, Menu } from "@/components/ui/overlay";
import { Badge, Empty, Facts, Loaded, Meter, Note, Panel, State, Table } from "@/components/ui/panel";
import { useAction, useCan, yantra } from "@/lib/api";
import { ago, bytes, clock, memory, moment, num } from "@/lib/format";
import { FINISHED, owner, sentence, STATES, title, toneOf, type Task } from "@/lib/words";
import { ALLOWED, conditionOf, describe, forget, outcome, stateOf, useCommand, useNode, type Computer, type Detail, type Send } from "./data.ts";
import { RunTask } from "./run.tsx";

export function ComputerDetails({ computer: c, onRemoved }: { computer: Computer; onRemoved: () => void }) {
  const node = useNode(c.id), now = useNow(1000), operator = useCan("operator"), admin = useCan("admin"), send = useCommand(c.id, c.name), [running, setRunning] = useState(false), [removing, setRemoving] = useState(false);
  const remove = useAction(() => yantra.delete("/api/v1/fleet/nodes/{node}", { path: { node: c.id } }), { done: `${c.name} was removed`, onDone: () => { forget(c.id); onRemoved(); } });
  const state = stateOf(c), stops = operator && c.allow !== "watch", operates = operator && c.allow === "operate";
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b bg-surface px-5 py-4">
        <div className="min-w-0"><div className="flex items-center gap-2"><h2 className="truncate text-lg">{c.name}</h2><State tone={state.tone} className="text-ink-2">{state.text}</State></div>
          <p className="truncate text-ink-2">{c.platform}, YantraStack {c.version}, reported <span className="tabular">{c.last_seen_at ? ago(c.last_seen_at, now) : "never"}</span></p></div>
        <div className="flex items-center gap-2">
          {operates && <Button disabled={!c.online} onClick={() => setRunning(true)}><Play aria-hidden />Run a task</Button>}
          {stops && <Confirm title={`Stop everything on ${c.name}`} action="Stop everything" onConfirm={() => send.mutate({ method: "stop_all" })} trigger={<Button variant="danger" busy={send.isPending && send.variables?.method === "stop_all"}><OctagonPause aria-hidden />Stop everything</Button>}>
            <p>Every task is cancelled, every application is stopped, and every machine is disarmed. The machines come to rest in a controlled way.</p>
            <p>This goes over the network and through software. It is not an emergency stop and does not replace one.</p>
          </Confirm>}
          {admin && <Menu trigger={<Button size="icon" variant="ghost" aria-label="More actions"><Ellipsis /></Button>} items={[{ label: "Remove from the fleet", icon: <Trash2 />, danger: true, onSelect: () => setRemoving(true) }]} />}
        </div>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <Loaded query={node} what="This computer">{(d) => (
          <div className="grid gap-5">
            {!c.online && <Note tone="warn" title="No contact with this computer">Everything below is from {c.last_seen_at ? moment(c.last_seen_at) : "an earlier time"}. Its machines may still be working, because a fleet member does not need this connection.</Note>}
            {c.online && c.problem && <Note tone="warn" title="Its report is not complete">{c.problem}</Note>}
            <div className="grid gap-5 xl:grid-cols-[3fr_2fr]">
              <Machines detail={d} send={send} stops={stops} operates={operates} online={c.online} />
              <About computer={c} detail={d} />
            </div>
            <Tasks detail={d} send={send} stops={stops && c.online} />
            <div className="grid gap-5 xl:grid-cols-2">
              <Requests detail={d} />
              <Apps detail={d} send={send} stops={stops && c.online} operates={operates && c.online} />
            </div>
            <Events detail={d} />
            <RunTask computer={c.name} devices={d.devices} open={running} onClose={() => setRunning(false)} send={send} />
          </div>
        )}</Loaded>
      </div>
      <Dialog open={removing} onOpenChange={setRemoving} title={`Remove ${c.name}`} footer={<><Button onClick={() => setRemoving(false)}>Keep it</Button><Button variant="danger" onClick={() => { setRemoving(false); remove.mutate(); }}>Remove</Button></>}>
        <p className="text-ink-2">Its reports are no longer accepted, and it learns that the next time it reports. What it reported so far stays in the database. The computer itself goes on working.</p>
      </Dialog>
    </div>
  );
}

function Machines({ detail, send, stops, operates, online }: { detail: Detail; send: Send; stops: boolean; operates: boolean; online: boolean }) {
  const now = useNow(1000);
  return (
    <Panel flush title="Machines" note={detail.devices.length ? `${detail.devices.filter((d) => d.link === "online").length} of ${detail.devices.length} online` : undefined}>
      {!detail.devices.length ? <Empty title="No machine is registered there" /> : (
        <Table>
          <thead><tr><th>Machine</th><th>Kind</th><th>State</th><th><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{detail.devices.map((d) => {
            const c = conditionOf(d), armed = d.armed_until && new Date(d.armed_until).getTime() > now;
            return (
              <tr key={d.id}>
                <td><span className="block font-medium">{d.id}</span><span className="block text-xs text-ink-3">{d.model || d.driver}</span></td>
                <td><Reality simulated={d.simulated} /></td>
                <td><span className="flex flex-wrap items-center gap-x-3"><State tone={online ? c.tone : "neutral"} className="text-ink-2">{c.text}</State>{armed && <State tone="hot">Armed until {clock(d.armed_until!)}</State>}</span></td>
                <td className="text-right whitespace-nowrap">
                  {armed && stops && <Button size="sm" variant="danger" onClick={() => send.mutate({ method: "devices.disarm", params: { device: d.id } })}>Disarm</Button>}
                  {operates && online && !armed && (d.link === "offline" || d.link === "faulted" ? <Button size="sm" onClick={() => send.mutate({ method: "devices.connect", params: { device: d.id } })}>Connect</Button> : <Button size="sm" variant="ghost" onClick={() => send.mutate({ method: "devices.disconnect", params: { device: d.id } })}>Disconnect</Button>)}
                </td>
              </tr>
            );
          })}</tbody>
        </Table>
      )}
    </Panel>
  );
}

function About({ computer: c, detail }: { computer: Computer; detail: Detail }) {
  const m = detail.measurements, used = m["memory_used_bytes"], total = m["memory_total_bytes"], free = m["disk_free_bytes"], disk = m["disk_total_bytes"], cpu = m["cpu_percent"];
  const share = (label: string, value: number, text: ReactNode) => <span className="grid gap-1.5"><span className="tabular">{text}</span><Meter label={label} value={value} tone={value > 0.9 ? "crit" : value > 0.8 ? "warn" : "accent"} /></span>;
  return (
    <Panel title="Computer">
      <Facts items={[
        ["From here you may", <span key="a">{ALLOWED[c.allow].label}<span className="block text-xs text-ink-3">{ALLOWED[c.allow].about} Its owner decides this there.</span></span>],
        ["Processor", cpu === undefined ? "Not reported lately" : share("Processor", cpu / 100, `${num(cpu, 0)} %`)],
        ["Memory", used === undefined || !total ? "Not reported lately" : share("Memory", used / total, `${memory(used)} of ${memory(total)}`)],
        ["Disk", free === undefined || !disk ? "Not reported lately" : share("Disk", 1 - free / disk, `${bytes(free)} free of ${bytes(disk)}`)],
        ["Member since", moment(c.enrolled_at)],
      ]} />
    </Panel>
  );
}

function Tasks({ detail, send, stops }: { detail: Detail; send: Send; stops: boolean }) {
  return (
    <Panel flush title="Tasks" note={detail.tasks.length ? "the newest 20" : undefined}>
      {!detail.tasks.length ? <Empty title="No task has run there since it joined" /> : (
        <Table>
          <thead><tr><th>Task</th><th>Machine</th><th>For</th><th>Started</th><th>State</th><th><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{detail.tasks.map((t) => {
            const s = STATES[t.state as Task["state"]] ?? { text: t.state, tone: "neutral" as const };
            return (
              <tr key={t.id}>
                <td className="font-medium">{title(t.capability)}</td>
                <td><span className="flex items-center gap-2">{t.device}<Reality simulated={t.simulated} short /></span></td>
                <td className="max-w-48 truncate text-ink-2" title={owner(t.owner)}>{owner(t.owner)}</td>
                <td className="tabular whitespace-nowrap text-ink-2">{moment(t.created_at)}</td>
                <td><State tone={s.tone}>{s.text}</State>{t.error && <span className="block max-w-96 text-xs text-ink-2">{t.error}</span>}</td>
                <td className="text-right">{stops && !FINISHED.has(t.state) && <Button size="sm" variant="danger" onClick={() => send.mutate({ method: "tasks.cancel", params: { task: t.id } })}>Stop</Button>}</td>
              </tr>
            );
          })}</tbody>
        </Table>
      )}
    </Panel>
  );
}

function Requests({ detail }: { detail: Detail }) {
  return (
    <Panel flush title="Sent from here">
      {!detail.commands.length ? <Empty title="Nothing was asked of this computer yet" /> : (
        <Table>
          <thead><tr><th>Request</th><th>By</th><th>At</th><th>Outcome</th></tr></thead>
          <tbody>{detail.commands.slice(0, 8).map((c) => {
            const o = outcome(c);
            return <tr key={c.id}><td className="font-medium">{describe(c)}</td><td className="text-ink-2">{c.requested_by}</td><td className="tabular whitespace-nowrap text-ink-2">{moment(c.created_at)}</td><td><State tone={o.tone}>{o.text}</State>{o.detail && <span className="block text-xs break-words text-ink-2">{o.detail}</span>}</td></tr>;
          })}</tbody>
        </Table>
      )}
    </Panel>
  );
}

function Apps({ detail, send, stops, operates }: { detail: Detail; send: Send; stops: boolean; operates: boolean }) {
  return (
    <Panel flush title="Applications">
      {!detail.apps.length ? <Empty title="No application is installed there" /> : (
        <Table>
          <thead><tr><th>Application</th><th>Version</th><th>State</th><th><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{detail.apps.map((a) => {
            const running = a.state === "running";
            return (
              <tr key={a.name}><td className="font-medium">{a.title}</td><td><Badge>{a.version}</Badge></td><td><State tone={running ? "accent" : "neutral"}>{running ? "Running" : "Stopped"}</State></td>
                <td className="text-right">{running ? stops && <Button size="sm" variant="danger" onClick={() => send.mutate({ method: "apps.stop", params: { app: a.name } })}>Stop</Button> : operates && <Button size="sm" onClick={() => send.mutate({ method: "apps.start", params: { app: a.name } })}>Start</Button>}</td></tr>
            );
          })}</tbody>
        </Table>
      )}
    </Panel>
  );
}

function Events({ detail }: { detail: Detail }) {
  return (
    <Panel title="Events" note={detail.events.length ? "the newest 20" : undefined}>
      {!detail.events.length ? <p className="text-ink-2">Nothing has happened there since it joined.</p> : (
        <ul className="grid">{detail.events.map((e) => <li key={e.id} className="flex items-baseline gap-3 border-t py-1.5 first:border-t-0"><span className="tabular w-32 shrink-0 text-xs text-ink-3">{moment(e.at)}</span><State tone={toneOf(e.severity)} className="min-w-0 whitespace-normal">{sentence(e)}</State></li>)}</ul>
      )}
    </Panel>
  );
}
