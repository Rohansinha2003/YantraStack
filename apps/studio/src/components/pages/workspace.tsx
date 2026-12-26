"use client";

import { Box, Layers, Plus } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useAddress } from "@/components/shell/hooks";
import { Page } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Checkbox, Segmented, Select } from "@/components/ui/input";
import { Popover } from "@/components/ui/overlay";
import { Empty, Loaded, TabPanel, Tabs } from "@/components/ui/panel";
import type { Scene, View } from "@/components/viewport/model";
import { Ask } from "@/components/workspace/ask";
import { Cameras } from "@/components/workspace/cameras";
import { Environment } from "@/components/workspace/environment";
import { Operate } from "@/components/workspace/operate";
import type { Suggestions } from "@/components/workspace/operation";
import { Replays } from "@/components/workspace/replay";
import { Stage, useObjects } from "@/components/workspace/stage";
import { MachineState } from "@/components/workspace/state";
import { useWorkspace, type Layer } from "@/components/workspace/store";
import { useDeviceQuery, useDevices } from "@/lib/api";
import { isRobot, modelOf, plain, type Device } from "@/lib/words";

const VIEWS: { value: View; label: string }[] = [{ value: "home", label: "Overview" }, { value: "top", label: "Top" }, { value: "front", label: "Front" }, { value: "side", label: "Side" }];

export function Workspace() {
  const devices = useDevices(), [id, choose] = useAddress("device"), [other, setOther] = useAddress("with"), [view, setView] = useState({ name: "home" as View, turn: 0 }), clear = useWorkspace((s) => s.clear);
  const robots = useMemo(() => (devices.data ?? []).filter(isRobot), [devices.data]);
  const device = id ? devices.data?.find((d) => d.id === id) : (robots.find((d) => d.link === "online") ?? robots[0]), second = robots.find((d) => d.id === other && d.id !== device?.id);
  useEffect(() => { clear(); return clear; }, [device?.id, clear]);
  const travels = device?.interfaces.includes("MobileBase") ?? false;
  const names = robots.map((d) => ({ value: d.id, label: d.id, note: modelOf(d) }));
  return (
    <Page flush title="Workspace" note={robots.length > 0 && <Select aria-label="Machine" className="w-48" value={device?.id ?? ""} onChange={(v) => { choose(v); if (v === other) setOther(null); }} options={names} placeholder="Choose a machine" />}
      actions={device && isRobot(device) && <>
        {robots.length > 1 && <Select aria-label="Second machine beside it" className="w-52" value={second?.id ?? ""} onChange={(v) => setOther(v || null)} options={[{ value: "", label: "One machine" }, ...names.filter((n) => n.value !== device.id).map((n) => ({ ...n, label: `Beside ${n.label}` }))]} />}
        <Segmented label="Point of view" value={travels || view.name !== "follow" ? view.name : "home"} onChange={(name) => setView((v) => ({ name, turn: v.turn + 1 }))} options={travels ? [...VIEWS, { value: "follow", label: "Follow" }] : VIEWS} />
        <LayerMenu device={device} />
      </>}>
      {!device ? <div className="grid flex-1 place-items-center"><Loaded query={devices} what="The machines">{() => id
        ? <Empty title={`There is no machine called ${id}`} icon={<Box />} action={<Button onClick={() => choose(null)}>Show another</Button>} />
        : <Empty title="No robot yet" icon={<Box />} action={<Button asChild variant="primary"><Link href="/devices/?add=1"><Plus aria-hidden />Add a machine</Link></Button>}>Simulated robots work without any hardware.</Empty>}</Loaded></div>
        : !isRobot(device) ? <div className="grid flex-1 place-items-center"><Empty title={`${device.id} does not move`} icon={<Box />} action={<Button asChild variant="primary"><Link href={`/devices/?device=${encodeURIComponent(device.id)}`}>Show its sensors</Link></Button>}>The workspace is for robots. This is a {modelOf(device)}, which measures and identifies itself.</Empty></div>
        : <Bench key={device.id} device={device} second={second} view={view} />}
    </Page>
  );
}

function Bench({ device, second, view }: { device: Device; second: Device | undefined; view: { name: View; turn: number } }) {
  const [wanted, setTab] = useAddress("tab", "operate"), objects = useObjects(device), scene = useDeviceQuery<Scene>(device.id, "scene", device.link === "online").data;
  const suggest = useMemo<Suggestions>(() => ({
    object_id: objects.map((o) => ({ value: o, label: plain(o) })),
    destination: Object.entries(scene?.locations ?? {}).map(([value, p]) => ({ value, label: p.label, ...(p.free === undefined ? {} : { note: p.free ? `${p.free} free` : "Full" }) })),
  }), [objects, scene]);
  const tab = wanted === "environment" && !device.simulated ? "operate" : wanted;
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col lg:flex-row">
      <div className={second ? "grid min-h-0 min-w-0 flex-1 gap-3 p-3 max-xl:grid-rows-2 xl:grid-cols-2" : "grid min-h-0 min-w-0 flex-1 p-3"}>
        <Stage device={device} main view={view} />
        {second && <Stage key={second.id} device={second} main={false} view={view} />}
      </div>
      <Tabs value={tab} onChange={setTab} className="h-[46%] shrink-0 border-t bg-surface lg:h-auto lg:w-[24.5rem] lg:border-t-0 lg:border-l" tabs={[
        { value: "operate", label: "Operate" }, { value: "ask", label: "Ask" }, { value: "state", label: "State" }, { value: "cameras", label: "Cameras" }, { value: "environment", label: "Environment", hidden: !device.simulated }, { value: "replay", label: "Replay", hidden: !device.simulated },
      ]}>
        <TabPanel value="operate"><Operate key={device.link} device={device} suggest={suggest} /></TabPanel>
        <TabPanel value="ask"><Ask device={device} /></TabPanel>
        <TabPanel value="state"><MachineState device={device} /></TabPanel>
        <TabPanel value="cameras"><Cameras key={device.link} device={device} cameras={scene?.cameras ?? []} /></TabPanel>
        <TabPanel value="environment"><Environment device={device} suggest={suggest} /></TabPanel>
        <TabPanel value="replay"><Replays device={device} /></TabPanel>
      </Tabs>
    </div>
  );
}

function LayerMenu({ device }: { device: Device }) {
  const { layers, toggle } = useWorkspace(), has = (i: string) => device.interfaces.includes(i);
  const all: [Layer, string, boolean][] = [["path", "Planned and travelled path", true], ["names", "Names of objects", true], ["places", "Places", true], ["limits", "Limits of the workspace", true], ["frames", "Coordinate frames", true], ["scan", "Laser scan", has("LiDAR")], ["map", "Floor map", has("MobileBase")]];
  return (
    <Popover className="grid w-64 gap-3 p-4" trigger={<Button><Layers aria-hidden />Layers</Button>}>
      {all.filter(([, , shown]) => shown).map(([name, label]) => <Checkbox key={name} label={label} checked={layers[name]} onCheckedChange={() => toggle(name)} />)}
      <p className="border-t pt-3 text-xs text-ink-3">Dashed lines are planned or simulated. Solid lines are done.</p>
    </Popover>
  );
}
