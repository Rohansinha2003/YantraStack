"use client";

import { ArrowUpRight, Ellipsis, Trash2, Usb } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { AddMachine } from "@/components/device/add";
import { Diagnostics } from "@/components/device/diagnostics";
import { DriverPanel } from "@/components/device/driver";
import { Firmware } from "@/components/device/firmware";
import { DeviceHistory } from "@/components/device/history";
import { describe, Overview } from "@/components/device/overview";
import { Readings } from "@/components/device/readings";
import { Safety } from "@/components/device/safety";
import { HardwareTree, type Port } from "@/components/device/tree";
import { Glyph } from "@/components/machine/glyph";
import { Reality } from "@/components/machine/reality";
import { useAddress } from "@/components/shell/hooks";
import { Page } from "@/components/shell/shell";
import { Button } from "@/components/ui/button";
import { Dialog, Menu } from "@/components/ui/overlay";
import { Empty, Loaded, State, TabPanel, Tabs } from "@/components/ui/panel";
import { Cameras } from "@/components/workspace/cameras";
import { useAction, useCan, useDevices, yantra } from "@/lib/api";
import { condition, isRobot, kindOf, modelOf, type Device } from "@/lib/words";

const connect = (id: string) => yantra.post("/api/v1/devices/{device}/connect", { path: { device: id } });

export function Devices() {
  const devices = useDevices(), [id, choose] = useAddress("device"), [adding, setAdding] = useAddress("add"), [port, setPort] = useState<Port | undefined>(), device = id ? devices.data?.find((d) => d.id === id) : devices.data?.[0];
  const link = useAction(connect, { stale: ["devices"], done: (d) => `${d.id} is online` });
  return (
    <Page flush title="Devices" note={devices.data && <span>{devices.data.filter((d) => d.link === "online").length} of {devices.data.length} online</span>}>
      <div className="flex min-h-0 flex-1 max-lg:flex-col">
        <div className="flex min-h-0 shrink-0 flex-col border-line bg-surface max-lg:max-h-72 max-lg:border-b lg:w-80 lg:border-r [&>nav]:flex-1">
          <HardwareTree devices={devices.data} chosen={device?.id ?? null} onChoose={choose} onAdd={(p) => { setPort(p); setAdding("1"); }} />
        </div>
        {device ? <Details key={device.id} device={device} onRemoved={() => choose(null)} /> : (
          <div className="grid flex-1 place-items-center"><Loaded query={devices} what="The devices">{() => <Empty title={id ? `There is no machine called ${id}` : "No machine yet"} icon={<Usb />}>Connect a board or a camera by USB, or add a simulated robot to try everything without hardware.</Empty>}</Loaded></div>
        )}
      </div>
      <AddMachine open={adding !== null} port={port} onClose={() => { setAdding(null); setPort(undefined); }} onAdded={(added) => { choose(added); link.mutate(added); }} />
    </Page>
  );
}

function Details({ device: d, onRemoved }: { device: Device; onRemoved: () => void }) {
  const [tab, setTab] = useAddress("tab", "overview"), operator = useCan("operator"), admin = useCan("admin"), c = condition(d), [removing, setRemoving] = useState(false);
  const link = useAction((on: boolean) => (on ? connect(d.id) : yantra.post("/api/v1/devices/{device}/disconnect", { path: { device: d.id } })), { stale: ["devices"] });
  const remove = useAction(() => yantra.delete("/api/v1/devices/{device}", { path: { device: d.id } }), { stale: ["devices", "drivers", "ports"], done: `${d.id} was removed`, onDone: onRemoved });
  const off = d.link === "offline" || d.link === "faulted";
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <header className="flex flex-wrap items-center justify-between gap-3 bg-surface px-5 pt-4 pb-2">
        <div className="flex min-w-0 items-center gap-3"><Glyph kind={kindOf(d)} className="size-9 shrink-0 text-ink-2" />
          <div className="min-w-0"><div className="flex items-center gap-2"><h2 className="truncate text-lg">{d.id}</h2><Reality simulated={d.simulated} /><State tone={c.tone} className="text-ink-2">{c.text}</State></div><p className="truncate text-ink-2">{c.detail || modelOf(d)}</p></div></div>
        <div className="flex items-center gap-2">
          {operator && <Button variant={off ? "primary" : "secondary"} busy={link.isPending || d.link === "starting"} onClick={() => link.mutate(off)}>{off ? "Connect" : d.link === "starting" ? "Connecting" : "Disconnect"}</Button>}
          {isRobot(d) && <Button asChild><Link href={`/workspace/?device=${encodeURIComponent(d.id)}`}>Open workspace<ArrowUpRight aria-hidden /></Link></Button>}
          {admin && <Menu trigger={<Button size="icon" variant="ghost" aria-label="More actions"><Ellipsis /></Button>} items={[{ label: "Remove", icon: <Trash2 />, danger: true, onSelect: () => setRemoving(true) }]} />}
        </div>
      </header>
      <Tabs value={tab} onChange={setTab} className="flex-1" bar="bg-surface px-5" tabs={[
        { value: "overview", label: "Overview" }, { value: "sensors", label: "Sensors", hidden: !d.interfaces.includes("Sensor") }, { value: "camera", label: "Camera", hidden: isRobot(d) || !d.interfaces.includes("Camera") }, { value: "driver", label: "Driver" }, { value: "firmware", label: "Firmware" }, { value: "history", label: "History" }, { value: "diagnostics", label: "Diagnostics" }, { value: "safety", label: "Safety" },
      ]}>
        <TabPanel value="overview" className="p-5"><Overview device={d} /></TabPanel>
        <TabPanel value="sensors" className="p-5"><Readings device={d} /></TabPanel>
        <TabPanel value="camera" className="max-w-3xl p-1"><Cameras key={d.link} device={d} cameras={describe(d)?.cameras ?? []} /></TabPanel>
        <TabPanel value="driver" className="p-5"><DriverPanel name={d.driver} /></TabPanel>
        <TabPanel value="firmware" className="p-5"><Firmware device={d} /></TabPanel>
        <TabPanel value="history" className="p-5"><DeviceHistory id={d.id} /></TabPanel>
        <TabPanel value="diagnostics" className="p-5"><Diagnostics device={d} /></TabPanel>
        <TabPanel value="safety" className="p-5"><Safety device={d} /></TabPanel>
      </Tabs>
      <Dialog open={removing} onOpenChange={setRemoving} title={`Remove ${d.id}`} footer={<><Button onClick={() => setRemoving(false)}>Keep it</Button><Button variant="danger" onClick={() => { setRemoving(false); remove.mutate(); }}>Remove</Button></>}>
        <p className="text-ink-2">It is disconnected, and its registration and configuration are deleted. Tasks, readings and events stay in the history.</p>
      </Dialog>
    </div>
  );
}
