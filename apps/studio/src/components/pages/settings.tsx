"use client";

import { Activity, Archive, Brain, HardDrive, KeyRound, Network as NetworkIcon, RefreshCw, ShieldAlert, SlidersHorizontal, Usb, UserRound } from "lucide-react";
import { useEffect, useRef } from "react";
import { General, Machines, Network, Storage } from "@/components/settings/general";
import { Models, Privacy } from "@/components/settings/privacy";
import { SafetySettings } from "@/components/settings/safety";
import { Security } from "@/components/settings/security";
import { Backups, Diagnostics, Updates } from "@/components/settings/upkeep";
import { useAddress } from "@/components/shell/hooks";
import { Page } from "@/components/shell/shell";
import { cn } from "@/lib/utils";

const PAGES = [
  { id: "general", name: "General", icon: UserRound, page: General }, { id: "machines", name: "Machines", icon: Usb, page: Machines }, { id: "safety", name: "Safety", icon: ShieldAlert, page: SafetySettings }, { id: "network", name: "Network", icon: NetworkIcon, page: Network },
  { id: "storage", name: "Storage", icon: HardDrive, page: Storage }, { id: "privacy", name: "Privacy", icon: SlidersHorizontal, page: Privacy }, { id: "models", name: "Vision models", icon: Brain, page: Models }, { id: "security", name: "Security", icon: KeyRound, page: Security },
  { id: "updates", name: "Updates", icon: RefreshCw, page: Updates }, { id: "backup", name: "Backup", icon: Archive, page: Backups }, { id: "diagnostics", name: "Diagnostics", icon: Activity, page: Diagnostics },
];

export function Settings() {
  const [tab, setTab] = useAddress("tab", "general"), { page: Content, name } = PAGES.find((p) => p.id === tab) ?? PAGES[0]!, chosen = useRef<HTMLButtonElement>(null);
  useEffect(() => { chosen.current?.scrollIntoView({ block: "nearest", inline: "center" }); }, [tab]);
  return (
    <Page flush title="Settings">
      <div className="flex min-h-0 flex-1 max-lg:flex-col">
        <nav aria-label="Settings" className="shrink-0 border-line bg-surface p-2 max-lg:border-b lg:w-52 lg:border-r">
          <ul role="list" className="flex gap-0.5 max-lg:overflow-x-auto lg:flex-col">{PAGES.map(({ id, name, icon: Icon }) => (
            <li key={id}><button type="button" ref={id === tab ? chosen : undefined} onClick={() => setTab(id)} aria-current={id === tab ? "true" : undefined} className={cn("focus-inset flex h-8 w-full items-center gap-2.5 rounded-md px-2.5 whitespace-nowrap text-ink-2 transition-colors hover:bg-hover hover:text-ink", id === tab && "bg-accent-wash font-medium text-ink hover:bg-accent-wash")}><Icon className="size-4 shrink-0 stroke-[1.5]" aria-hidden />{name}</button></li>
          ))}</ul>
        </nav>
        <div key={tab} role="region" aria-label={name} className="min-h-0 min-w-0 flex-1 overflow-y-auto p-5"><div className="mx-auto grid max-w-3xl gap-5"><Content /></div></div>
      </div>
    </Page>
  );
}
