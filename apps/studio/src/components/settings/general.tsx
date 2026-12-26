"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { chooseTheme, chooseUnits } from "@/components/shell/theme";
import { Button } from "@/components/ui/button";
import { Field, Input, Segmented } from "@/components/ui/input";
import { Facts, Loaded, Meter, Note, State } from "@/components/ui/panel";
import { useAction, useCan, useMe, useSystem, yantra } from "@/lib/api";
import { bytes, memory } from "@/lib/format";
import { useUi } from "@/lib/store";
import { Restart, Row, RuntimeSettings, Section } from "./parts.tsx";

const ROLES = { admin: "Administrator. Can do everything", operator: "Operator. Can connect machines, run tasks and start applications", viewer: "Viewer. Can look, but not change or move anything" };

export function General() {
  const me = useMe().data, theme = useUi((s) => s.theme), units = useUi((s) => s.units);
  return (
    <>
      <Section title="For you" note="Kept with your account, on every browser.">
        <Row label="Appearance"><Segmented label="Appearance" value={theme} onChange={chooseTheme} options={[{ value: "system", label: "Like this computer" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" }]} /></Row>
        <Row label="Lengths" help="How Studio shows and reads them. The runtime always works in metres."><Segmented label="Lengths" value={units.length} onChange={(length) => chooseUnits({ ...units, length })} options={[{ value: "mm", label: "Millimetres" }, { value: "m", label: "Metres" }]} /></Row>
        <Row label="Angles" help="The runtime always works in radians."><Segmented label="Angles" value={units.angle} onChange={(angle) => chooseUnits({ ...units, angle })} options={[{ value: "deg", label: "Degrees" }, { value: "rad", label: "Radians" }]} /></Row>
      </Section>
      {me && <Section title="Your account"><Facts items={[["Name", me.name], ["Role", ROLES[me.role]]]} />{me.kind === "session" && <div className="border-t pt-4"><Password /></div>}</Section>}
    </>
  );
}

function Password() {
  const [current, setCurrent] = useState(""), [fresh, setFresh] = useState(""), [again, setAgain] = useState("");
  const change = useAction(() => yantra.post("/api/v1/auth/password", { body: { current, new: fresh } }), { stale: ["tokens"], quiet: true, done: "Your password was changed", onDone: () => { setCurrent(""); setFresh(""); setAgain(""); } });
  const different = again !== "" && again !== fresh, short = fresh !== "" && fresh.length < 10;
  return (
    <form className="grid max-w-md gap-3" onSubmit={(e) => { e.preventDefault(); if (fresh && !short && again === fresh) change.mutate(); }}>
      <h3 className="font-medium">Change your password</h3>
      <Field label="Current password" hint="Leave it empty if you have never set one">{(ids) => <Input {...ids} type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />}</Field>
      <Field label="New password" error={short ? "At least 10 characters" : undefined}>{(ids) => <Input {...ids} type="password" autoComplete="new-password" value={fresh} onChange={(e) => setFresh(e.target.value)} />}</Field>
      <Field label="New password again" error={different ? "The two are not the same" : undefined}>{(ids) => <Input {...ids} type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} />}</Field>
      {change.error && <Note tone="crit" title="It was not changed">{change.error.message}</Note>}
      <div className="flex items-center gap-3"><Button type="submit" busy={change.isPending} disabled={!fresh || short || again !== fresh}>Change</Button><span className="text-xs text-ink-3">Ends your other sessions and API tokens</span></div>
    </form>
  );
}

export function Machines() {
  return (
    <>
      <Section title="Connections" note="How the runtime looks after the drivers of all machines."><RuntimeSettings keys={["runtime.discovery", "runtime.heartbeat_ms", "runtime.heartbeat_timeout_ms", "runtime.cancel_grace_ms"]} /></Section>
      <Section title="Drivers and applications"><RuntimeSettings keys={["runtime.python", "runtime.driver_paths", "apps.allow_unsandboxed"]} /></Section>
      <Section title="Runtime"><Restart /></Section>
    </>
  );
}

export function Network() {
  const network = useQuery({ queryKey: ["network"], queryFn: () => yantra.get("/api/v1/system/network"), refetchInterval: 10_000 }), host = useSystem().data?.host;
  return (
    <Loaded query={network} what="The network">{(n) => (
      <>
        <Section title="Studio and the API">
          <Facts items={[["Address", <span key="a" className="font-mono text-xs">{n.address}</span>], ["Who can reach it", n.only_this_computer ? <State key="s" tone="good">Only this computer</State> : <State key="s" tone="warn">Other computers in the network</State>], ["Name", n.name]]} />
          <p className="border-t pt-3 text-ink-2">{n.only_this_computer ? "Everything works without a network. To reach Studio from another computer, start the service with a certificate, or behind a proxy that adds encryption. It refuses to listen without it." : "Everybody who can reach this address sees the sign-in page. The connection is encrypted by the certificate or the proxy that this service was started with."}</p>
        </Section>
        <Section title="Connections of this computer" note={host && `${bytes(host.network_received_bytes)} received and ${bytes(host.network_sent_bytes)} sent since it started.`}>
          {n.interfaces.length ? n.interfaces.map((i) => (
            <div key={i.name} className="grid grid-cols-[6rem_minmax(0,1fr)_auto] items-baseline gap-3 border-t py-2 first:border-t-0"><span className="font-mono text-xs">{i.name}</span><span className="font-mono text-xs break-all text-ink-2">{i.addresses.join(", ")}</span><span className="flex items-center gap-3">{i.speed_mbps && <span className="text-ink-3">{i.speed_mbps} Mbit/s</span>}<State tone={i.up ? "good" : "neutral"}>{i.up ? "Connected" : "Off"}</State></span></div>
          )) : <p className="text-ink-2">This computer is not connected to a network. That does not affect the machines.</p>}
        </Section>
      </>
    )}</Loaded>
  );
}

const PARTS = { history: "History of tasks, readings and events", logs: "Logs", applications: "Applications and their files", models: "Models, firmware and drivers", backups: "Backups", other: "Everything else" };
const KEPT = [["readings", "Sensor readings"], ["telemetry", "Load of this computer"], ["events", "Events"], ["tasks", "Finished tasks"], ["audit", "Audit log"]] as const;

export function Storage() {
  const admin = useCan("admin"), storage = useQuery({ queryKey: ["storage"], queryFn: () => yantra.get("/api/v1/system/storage"), staleTime: 5_000 }), [days, setDays] = useState<Record<string, string>>({});
  const save = useAction((body: { readings: number; telemetry: number; events: number; tasks: number; audit: number }) => yantra.put("/api/v1/system/storage/retention", { body }), { stale: ["storage"], done: "Saved. Older records are deleted within an hour", onDone: () => setDays({}) });
  return (
    <Loaded query={storage} what="The storage">{(s) => {
      const used = s.parts.reduce((n, p) => n + p.bytes, 0), most = Math.max(...s.parts.map((p) => p.bytes), 1), chosen = Object.fromEntries(KEPT.map(([k]) => [k, Number(days[k] ?? s.retention_days[k])])) as { readings: number; telemetry: number; events: number; tasks: number; audit: number };
      const wrong = (k: string) => !Number.isInteger(chosen[k as "audit"]) || chosen[k as "audit"] < (k === "audit" ? 30 : 1) || chosen[k as "audit"] > 3650, changed = KEPT.some(([k]) => chosen[k] !== s.retention_days[k]);
      return (
        <>
          <Section title="Space" note={<>YantraStack uses {bytes(used)} in <span className="font-mono text-xs break-all">{s.folder}</span>. The disk has {memory(s.disk_free_bytes)} free of {memory(s.disk_total_bytes)}.</>}>
            <ul>{[...s.parts].sort((a, b) => b.bytes - a.bytes).map((p) => <li key={p.name} className="grid grid-cols-[minmax(0,1fr)_minmax(4rem,14rem)_5rem] items-center gap-4 border-t py-2 first:border-t-0"><span>{PARTS[p.name]}</span><Meter value={p.bytes / most} label={PARTS[p.name]} /><span className="tabular text-right text-ink-2">{bytes(p.bytes)}</span></li>)}</ul>
          </Section>
          <Section title="How long records are kept" note="Older records are deleted. Tasks that have not finished are always kept.">
            <form onSubmit={(e) => { e.preventDefault(); if (!KEPT.some(([k]) => wrong(k))) save.mutate(chosen); }}>
              {KEPT.map(([k, label]) => <Row key={k} id={`keep-${k}`} label={label} help={k === "audit" ? "At least 30 days, so that nobody can hide what they did." : undefined}><div className="relative w-32"><Input id={`keep-${k}`} inputMode="numeric" disabled={!admin} aria-invalid={wrong(k) || undefined} className="tabular pr-12 text-right" value={days[k] ?? String(s.retention_days[k])} onChange={(e) => setDays({ ...days, [k]: e.target.value })} /><span className="pointer-events-none absolute inset-y-0 right-2.5 grid place-items-center text-xs text-ink-3" aria-hidden>days</span></div></Row>)}
              {admin && changed && <div className="flex justify-end border-t pt-3"><Button type="submit" variant="primary" busy={save.isPending} disabled={KEPT.some(([k]) => wrong(k))}>Save</Button></div>}
            </form>
          </Section>
          <Section title="Journal of the runtime" note="The runtime keeps its own short history, so that it never depends on the database."><RuntimeSettings keys={["runtime.event_retention", "runtime.task_retention_days"]} /></Section>
        </>
      );
    }}</Loaded>
  );
}
