"use client";

import { AppWindow, Upload } from "lucide-react";
import { useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import type { Schemas } from "@yantrastack/sdk";
import { Button } from "@/components/ui/button";
import { Loading, State } from "@/components/ui/panel";
import { useAction, useCan, yantra, type App } from "@/lib/api";
import { cn } from "@/lib/utils";

export type Package = Schemas["PackageOut"];
export const useRegistry = () => useQuery({ queryKey: ["registry"], queryFn: () => yantra.get("/api/v1/apps/registry"), staleTime: 30_000 });

/** Files such as packages are sent as they are. */
export async function send<T>(path: string, file: File): Promise<T> {
  const r = await fetch(path, { method: "POST", headers: { "content-type": "application/octet-stream" }, body: file }), body = await r.json().catch(() => null) as { error?: { message: string } } | null;
  if (!r.ok) throw new Error(body?.error?.message ?? `The service answered with ${r.status}.`);
  return body as T;
}

export function AppList({ apps, packages, chosen, onChoose }: { apps: App[] | undefined; packages: Package[] | undefined; chosen: string | null; onChoose: (name: string) => void }) {
  const admin = useCan("admin"), file = useRef<HTMLInputElement>(null);
  const upload = useAction((f: File) => send<Package>("/api/v1/apps/packages", f), { stale: ["registry"], done: (p) => `${p.title} ${p.version} can be installed now`, onDone: (p) => onChoose(p.name) });
  const free = [...new Map(packages?.filter((p) => !p.installed_version).reverse().map((p) => [p.name, p])).values()].reverse();
  const row = (name: string, title: string, note: string, state?: React.ReactNode) => (
    <li key={name}><button type="button" onClick={() => onChoose(name)} aria-current={name === chosen ? "true" : undefined} className={cn("focus-inset mx-2 grid w-[calc(100%-1rem)] grid-cols-[1.25rem_1fr_auto] items-center gap-x-2.5 rounded-md px-2 py-1.5 text-left hover:bg-hover", name === chosen && "bg-accent-wash hover:bg-accent-wash")}>
      <AppWindow className="size-4 stroke-[1.5] text-ink-3" aria-hidden /><span className="min-w-0"><span className="block truncate font-medium">{title}</span><span className="block truncate text-xs text-ink-3">{note}</span></span>{state}
    </button></li>
  );
  return (
    <nav aria-label="Applications" className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto py-3">
        <h2 className="px-4 pb-1.5 text-xs font-medium text-ink-2">Installed</h2>
        {!apps ? <Loading /> : apps.length ? <ul role="list" className="grid gap-0.5">{apps.map((a) => row(a.name, a.manifest.title || a.name, a.run ? `On ${a.run.device || "no machine"}` : a.version, a.run && <State tone="accent" className="text-xs text-ink-2">Running</State>))}</ul> : <p className="px-4 text-ink-3">None yet. Choose one from this computer below.</p>}
        <h2 className="px-4 pt-5 pb-1.5 text-xs font-medium text-ink-2">On this computer</h2>
        {!packages ? <Loading /> : free.length ? <ul role="list" className="grid gap-0.5">{free.map((p) => row(p.name, p.title, p.description))}</ul> : <p className="px-4 text-ink-3">Everything is installed.</p>}
      </div>
      {admin && <div className="border-t p-3"><input ref={file} type="file" accept=".yapp" hidden aria-label="Application package" onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} /><Button className="w-full" busy={upload.isPending} onClick={() => file.current?.click()}><Upload aria-hidden />Add a package file</Button></div>}
    </nav>
  );
}
