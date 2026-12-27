"use client";

import { Blocks, Box, ChevronsLeft, ChevronsRight, Gauge, ListChecks, LogOut, Monitor, Moon, Network, Settings, Sun, Terminal, Usb } from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { Glyph, Mark } from "@/components/machine/glyph";
import { Menu, Tooltip } from "@/components/ui/overlay";
import { useAction, useDevices, useMe, yantra } from "@/lib/api";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import { condition, isRobot, kindOf, type Tone } from "@/lib/words";
import { chooseTheme } from "./theme.tsx";

export const PAGES = [
  { href: "/", name: "Dashboard", icon: Gauge }, { href: "/devices/", name: "Devices", icon: Usb }, { href: "/workspace/", name: "Workspace", icon: Box }, { href: "/tasks/", name: "Tasks", icon: ListChecks },
  { href: "/console/", name: "Console", icon: Terminal }, { href: "/apps/", name: "Applications", icon: Blocks }, { href: "/fleet/", name: "Fleet", icon: Network }, { href: "/settings/", name: "Settings", icon: Settings },
];
const DOT: Record<Tone, string> = { neutral: "border-[1.5px] border-rail-ink-2/60", accent: "bg-[#5b7dff]", good: "bg-good", warn: "bg-warn", crit: "bg-crit", hot: "bg-hot" };
const row = "focus-inset flex h-8 items-center gap-2.5 rounded-md px-2 text-rail-ink-2 transition-colors hover:bg-rail-active hover:text-rail-ink aria-[current]:bg-rail-active aria-[current]:text-rail-ink [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:stroke-[1.5]";

export function Sidebar() {
  const open = useUi((s) => s.railOpen), set = useUi((s) => s.set), path = usePathname();
  useEffect(() => {
    const saved = localStorage.getItem("yantra.rail"), narrow = matchMedia("(max-width: 1100px)");
    const fit = () => set({ railOpen: !narrow.matches && saved !== "closed" });
    fit();
    narrow.addEventListener("change", fit);
    return () => narrow.removeEventListener("change", fit);
  }, [set]);
  const toggle = () => { localStorage.setItem("yantra.rail", open ? "closed" : "open"); set({ railOpen: !open }); };
  return (
    <nav aria-label="Main" className={cn("flex min-h-0 flex-col border-r border-rail-line bg-rail text-rail-ink", open ? "w-56" : "w-14")}>
      <div className="flex h-14 shrink-0 items-center justify-between px-4">
        <Link href="/" className="flex items-center gap-2.5" aria-label="Yantra Studio, dashboard"><Mark className="size-6 shrink-0" />{open && <span className="text-base font-semibold whitespace-nowrap">Yantra Studio</span>}</Link>
      </div>
      <ul className="grid shrink-0 gap-0.5 px-2">
        {PAGES.map(({ href, name, icon: Icon }) => {
          const link = <Link href={href} aria-current={(href === "/" ? path === "/" : path.startsWith(href)) ? "page" : undefined} aria-label={name} className={row}><Icon aria-hidden />{open && name}</Link>;
          return <li key={href}>{open ? link : <Tooltip text={name} side="right">{link}</Tooltip>}</li>;
        })}
      </ul>
      <Suspense><Machines open={open} /></Suspense>
      <div className="mt-auto grid shrink-0 gap-0.5 border-t border-rail-line p-2">
        <button type="button" onClick={toggle} className={row} aria-label={open ? "Collapse the navigation" : "Expand the navigation"}>{open ? <ChevronsLeft aria-hidden /> : <ChevronsRight aria-hidden />}{open && "Collapse"}</button>
        <Person open={open} />
      </div>
    </nav>
  );
}

function Machines({ open }: { open: boolean }) {
  const devices = useDevices().data ?? [], chosen = useSearchParams().get("device");
  if (!devices.length) return null;
  return (
    <div className="mt-6 min-h-0 overflow-y-auto px-2 pb-2">
      {open && <h2 className="px-2 pb-2 text-xs font-medium text-rail-ink-2">Machines</h2>}
      <ul className="grid gap-0.5">
        {devices.map((d) => {
          const c = condition(d);
          const link = (
            <Link href={isRobot(d) ? `/workspace/?device=${encodeURIComponent(d.id)}` : `/devices/?device=${encodeURIComponent(d.id)}`} aria-current={chosen === d.id ? "true" : undefined} aria-label={`${d.id}, ${c.text}`} className={cn(row, "relative")}>
              <Glyph kind={kindOf(d)} />
              {open && <span className="min-w-0 flex-1 truncate">{d.id}</span>}
              <span title={c.text} className={cn("size-2 shrink-0 rounded-full", DOT[c.tone], !open && "absolute top-1.5 right-1.5")} aria-hidden />
            </Link>
          );
          return <li key={d.id}>{open ? link : <Tooltip text={`${d.id}: ${c.text}`} side="right">{link}</Tooltip>}</li>;
        })}
      </ul>
    </div>
  );
}

function Person({ open }: { open: boolean }) {
  const me = useMe().data, theme = useUi((s) => s.theme);
  const leave = useAction(() => yantra.post("/api/v1/auth/logout"), { onDone: () => { yantra.close(); location.assign("/"); } });
  if (!me) return null;
  return (
    <Menu align="start" header={<><p className="font-medium">{me.name}</p><p className="text-xs text-ink-3">{{ admin: "Administrator", operator: "Operator", viewer: "Viewer" }[me.role]}</p></>}
      trigger={<button type="button" className={row} aria-label={open ? undefined : `Account: ${me.name}`}><span className="grid size-5 shrink-0 place-items-center rounded-full bg-rail-active text-[11px] font-semibold text-rail-ink uppercase" aria-hidden>{me.name.slice(0, 1)}</span>{open && <span className="truncate"><span className="sr-only">Account: </span>{me.name}</span>}</button>}
      items={[
        { label: "Light", icon: <Sun />, onSelect: () => chooseTheme("light"), disabled: theme === "light" }, { label: "Dark", icon: <Moon />, onSelect: () => chooseTheme("dark"), disabled: theme === "dark" }, { label: "Like this computer", icon: <Monitor />, onSelect: () => chooseTheme("system"), disabled: theme === "system" },
        "line", { label: "Sign out", icon: <LogOut />, onSelect: () => leave.mutate() },
      ]} />
  );
}
