"use client";

import { QueryClientProvider } from "@tanstack/react-query";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { TooltipProvider } from "@/components/ui/overlay";
import { Note } from "@/components/ui/panel";
import { queries, useAction, useCan, useEvents, yantra } from "@/lib/api";
import { useUi } from "@/lib/store";
import { Gate } from "./gate.tsx";
import { Palette } from "./palette.tsx";
import { Sidebar } from "./sidebar.tsx";
import { StatusBar } from "./status-bar.tsx";
import { Preferences } from "./theme.tsx";

export function Shell({ children }: { children: ReactNode }) {
  return (
    <QueryClientProvider client={queries}>
      <TooltipProvider delayDuration={400}>
        <Gate><Frame>{children}</Frame></Gate>
      </TooltipProvider>
    </QueryClientProvider>
  );
}

function Frame({ children }: { children: ReactNode }) {
  useEvents();
  return (
    <div className="grid h-dvh grid-cols-[auto_minmax(0,1fr)] grid-rows-[minmax(0,1fr)_auto]">
      <a href="#content" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-surface focus:p-2">Skip to the content</a>
      <Preferences />
      <Sidebar />
      <main id="content" className="flex min-h-0 min-w-0 flex-col"><RuntimeNotice />{children}</main>
      <StatusBar />
      <Palette />
      <Toasts />
    </div>
  );
}

/** Shown when the service answers but yantrad does not run. */
function RuntimeNotice() {
  const link = useUi((s) => s.link), admin = useCan("admin");
  const start = useAction(() => yantra.post("/api/v1/system/start"), { stale: ["system", "devices"], done: "The runtime is running" });
  if (link === "no-runtime") return (
    <Note tone="warn" title="The runtime is not running" className="m-4 mb-0 shrink-0">
      <div className="flex flex-wrap items-center gap-3"><span>Devices cannot be read or controlled. {admin ? "" : "An administrator can start it, or run yantra start in a terminal."}</span>
        {admin && <Button size="sm" busy={start.isPending} onClick={() => start.mutate()}>Start the runtime</Button>}</div>
    </Note>
  );
  if (link === "offline") return <Note tone="warn" title="Connection to the service lost" className="m-4 mb-0 shrink-0">What you see may be out of date. Studio connects again by itself.</Note>;
  return null;
}

/** The top of a page: what it is, and what can be done here. */
export function Page({ title, note, actions, children, flush }: { title: ReactNode; note?: ReactNode; actions?: ReactNode; children: ReactNode; flush?: boolean }) {
  return (
    <>
      <header className="flex min-h-14 shrink-0 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b bg-surface px-5 py-2">
        <div className="flex min-w-0 items-center gap-3"><h1 className="shrink-0 text-lg">{title}</h1>{note && <div className="flex min-w-0 items-center gap-2 text-ink-2">{note}</div>}</div>
        {actions && <div className="flex max-w-full min-w-0 flex-wrap items-center gap-2">{actions}</div>}
      </header>
      <div className={flush ? "flex min-h-0 min-w-0 flex-1 *:min-w-0" : "min-h-0 flex-1 overflow-y-auto p-5"}>{children}</div>
    </>
  );
}

function Toasts() {
  const toasts = useUi((s) => s.toasts), dismiss = useUi((s) => s.dismiss);
  return (
    <div aria-live="polite" className="pointer-events-none fixed right-4 bottom-11 z-50 grid w-80 gap-2">
      {toasts.map((t) => (
        <div key={t.id} role={t.tone === "crit" ? "alert" : "status"} className="pointer-events-auto relative animate-rise rounded-lg border bg-surface shadow-float">
          <Note tone={t.tone} title={t.text} className="pr-9">{t.detail}</Note>
          <Button variant="ghost" size="icon-sm" className="absolute top-1.5 right-1.5" aria-label="Dismiss" onClick={() => dismiss(t.id)}><X /></Button>
        </div>
      ))}
    </div>
  );
}
