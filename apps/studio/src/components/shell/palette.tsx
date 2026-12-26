"use client";

import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { Dialog as DialogPrimitive } from "radix-ui";
import { useEffect, useMemo, useState } from "react";
import { create } from "zustand";
import { Glyph } from "@/components/machine/glyph";
import { Keycap } from "@/components/ui/panel";
import { refresh, say, useApps, useCan, useDevices, yantra } from "@/lib/api";
import { toast } from "@/lib/store";
import { cn } from "@/lib/utils";
import { isRobot, kindOf } from "@/lib/words";
import { PAGES } from "./sidebar.tsx";
import { chooseTheme } from "./theme.tsx";

export const usePalette = create<{ open: boolean; show: (open: boolean) => void }>((set) => ({ open: false, show: (open) => set({ open }) }));
interface Command { text: string; group: string; icon?: React.ReactNode; run: () => void }

/** Everything reachable by typing: pages, machines and common actions. Opens with ⌘K or Ctrl K. */
export function Palette() {
  const { open, show } = usePalette(), router = useRouter(), devices = useDevices().data, apps = useApps().data, operator = useCan("operator");
  const [text, setText] = useState(""), [at, setAt] = useState(0);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); show(!usePalette.getState().open); } };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [show]);
  useEffect(() => { if (open) { setText(""); setAt(0); } }, [open]);

  const commands = useMemo<Command[]>(() => {
    const act = (p: Promise<unknown>, done: string, ...keys: string[]) => void p.then(() => { toast("good", done); return refresh(...keys); }).catch((e: unknown) => toast("crit", say(e)));
    return [
      ...PAGES.map((p) => ({ text: p.name, group: "Go to", icon: <p.icon aria-hidden />, run: () => router.push(p.href) })),
      ...(devices ?? []).flatMap((d) => {
        const icon = <Glyph kind={kindOf(d)} />, at = { path: { device: d.id } };
        return [
          { text: d.id, group: "Machines", icon, run: () => router.push(`${isRobot(d) ? "/workspace/" : "/devices/"}?device=${encodeURIComponent(d.id)}`) },
          ...(operator ? [d.link === "offline" || d.link === "faulted"
            ? { text: `Connect ${d.id}`, group: "Actions", icon, run: () => act(yantra.post("/api/v1/devices/{device}/connect", at), `${d.id} is online`, "devices") }
            : { text: `Disconnect ${d.id}`, group: "Actions", icon, run: () => act(yantra.post("/api/v1/devices/{device}/disconnect", at), `${d.id} is disconnected`, "devices") }] : []),
        ];
      }),
      ...(apps ?? []).map((a) => ({ text: a.manifest.title ?? a.name, group: "Applications", run: () => router.push(`/apps/?app=${encodeURIComponent(a.name)}`) })),
      { text: "Light theme", group: "Actions", run: () => chooseTheme("light") }, { text: "Dark theme", group: "Actions", run: () => chooseTheme("dark") },
    ];
  }, [devices, apps, operator, router]);
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const found = commands.filter((c) => words.every((w) => `${c.group} ${c.text}`.toLowerCase().includes(w))).slice(0, 40);
  const choose = (c: Command | undefined) => { if (c) { show(false); c.run(); } };

  return (
    <DialogPrimitive.Root open={open} onOpenChange={show}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-navy/45" />
        <DialogPrimitive.Content aria-describedby={undefined} className="fixed top-[14dvh] left-1/2 z-50 w-[calc(100vw-2rem)] max-w-lg -translate-x-1/2 overflow-hidden rounded-lg border bg-surface shadow-float data-[state=open]:animate-fade">
          <DialogPrimitive.Title className="sr-only">Commands</DialogPrimitive.Title>
          <div className="flex items-center gap-2.5 border-b px-4"><Search className="size-4 stroke-[1.5] text-ink-3" aria-hidden />
            <input autoFocus role="combobox" aria-expanded aria-controls="commands" aria-activedescendant={found[at] ? `command-${at}` : undefined} aria-label="Search pages, machines and actions" placeholder="Search" value={text}
              onChange={(e) => { setText(e.target.value); setAt(0); }}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setAt((i) => (found.length ? (i + (e.key === "ArrowDown" ? 1 : -1) + found.length) % found.length : 0)); }
                if (e.key === "Enter") { e.preventDefault(); choose(found[at]); }
              }}
              className="h-12 flex-1 bg-transparent text-base outline-none placeholder:text-ink-3" /><Keycap>esc</Keycap></div>
          <ul id="commands" role="listbox" className="max-h-80 overflow-y-auto p-1">
            {found.map((c, i) => (
              <li key={`${c.group}-${c.text}`} id={`command-${i}`} role="option" aria-selected={i === at} ref={(el) => { if (i === at) el?.scrollIntoView({ block: "nearest" }); }} onPointerMove={() => setAt(i)} onClick={() => choose(c)}
                className={cn("flex h-9 cursor-pointer items-center gap-2.5 rounded-sm px-3 [&_svg]:size-4 [&_svg]:stroke-[1.5] [&_svg]:text-ink-3", i === at && "bg-hover")}>
                <span className="grid w-4 place-items-center">{c.icon}</span><span className="flex-1 truncate">{c.text}</span><span className="text-xs text-ink-3">{c.group}</span>
              </li>
            ))}
            {!found.length && <li className="px-3 py-8 text-center text-ink-3">Nothing matches</li>}
          </ul>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
