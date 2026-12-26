"use client";

import { useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input, Select, Switch, Textarea } from "@/components/ui/input";
import { Loaded, Note } from "@/components/ui/panel";
import { useAction, useCan, yantra } from "@/lib/api";
import { num } from "@/lib/format";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";

export interface Setting { key: string; value: unknown; help: string; default: unknown; min?: number; max?: number; restart_required?: boolean }
export const useSettings = () => useQuery({ queryKey: ["settings"], queryFn: () => yantra.get("/api/v1/settings") as Promise<unknown> as Promise<Setting[]> });

/** A titled block of rows. */
export function Section({ title, note, children, actions }: { title: string; note?: ReactNode; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="min-w-0 rounded-lg border bg-surface shadow-panel">
      <header className="flex items-start justify-between gap-4 px-5 pt-4 pb-3"><div className="grid gap-0.5"><h2 className="text-base">{title}</h2>{note && <p className="max-w-2xl text-ink-2">{note}</p>}</div>{actions}</header>
      <div className="px-5 pb-4">{children}</div>
    </section>
  );
}
/** A name and an explanation on the left, the control on the right. */
export function Row({ label, help, id, children, wide }: { label: ReactNode; help?: ReactNode; id?: string | undefined; children: ReactNode; wide?: boolean }) {
  return (
    <div className={cn("grid gap-x-8 gap-y-2 border-t py-3 first:border-t-0", !wide && "sm:grid-cols-[minmax(0,1fr)_minmax(13rem,18rem)] sm:items-center")}>
      <div><label htmlFor={id} className="font-medium">{label}</label>{help && <p className="max-w-xl text-ink-2">{help}</p>}</div>
      <div className={cn("flex min-w-0 items-center gap-2", !wide && "sm:justify-end")}>{children}</div>
    </div>
  );
}

const WORDS: Record<string, { label: string; unit?: string }> = {
  "runtime.log_level": { label: "Detail of the runtime log" }, "runtime.heartbeat_ms": { label: "Ask each machine for its state every", unit: "ms" }, "runtime.heartbeat_timeout_ms": { label: "Give up on a silent driver after", unit: "ms" },
  "runtime.cancel_grace_ms": { label: "Time to confirm a stop", unit: "ms" }, "runtime.python": { label: "Python program" }, "runtime.driver_paths": { label: "More folders with drivers" }, "runtime.discovery": { label: "Watch the USB ports" },
  "runtime.event_retention": { label: "Events kept by the runtime" }, "runtime.task_retention_days": { label: "Finished tasks kept by the runtime", unit: "days" }, "safety.arm_ttl_s": { label: "Longest time a machine stays armed", unit: "s" },
  "safety.max_command_age_ms": { label: "Oldest start request that is accepted", unit: "ms" }, "safety.allow_physical_motion": { label: "Allow physical motion" }, "apps.allow_unsandboxed": { label: "Run applications without a sandbox" },
};
const LEVELS = [{ value: "debug", label: "Everything (debug)" }, { value: "info", label: "Normal (info)" }, { value: "warning", label: "Warnings and errors" }, { value: "error", label: "Errors only" }];

/** One setting of the runtime. Switches and lists are saved at once, texts and numbers with Enter or the button. */
function One({ setting: s }: { setting: Setting }) {
  const admin = useCan("admin"), { label, unit } = WORDS[s.key] ?? { label: s.key }, asText = Array.isArray(s.value) ? s.value.join("\n") : String(s.value ?? ""), [text, setText] = useState(asText), id = `setting-${s.key}`;
  useEffect(() => setText(asText), [asText]);
  const save = useAction((value: unknown) => yantra.put("/api/v1/settings/{key}", { path: { key: s.key }, body: { value } }), { stale: ["settings", "system"], done: s.restart_required ? "Saved. It is used after the runtime restarts" : "Saved" });
  const numeric = typeof s.default === "number", changed = text !== asText, value = numeric ? Number(text) : Array.isArray(s.default) ? text.split("\n").map((l) => l.trim()).filter(Boolean) : text;
  const wrong = numeric && (text.trim() === "" || !Number.isFinite(value) || (value as number) < (s.min ?? -Infinity) || (value as number) > (s.max ?? Infinity));
  const range = numeric && s.min !== undefined && s.max !== undefined ? ` From ${num(s.min)} to ${num(s.max)}${unit ? ` ${unit}` : ""}.` : "";
  const off = !admin || save.isPending;
  return (
    <Row id={id} label={label} help={<>{s.help}{range}{s.restart_required && " Used after a restart."}</>} wide={Array.isArray(s.default)}>
      {typeof s.default === "boolean" ? <Switch id={id} checked={s.value === true} disabled={off} onCheckedChange={(v) => save.mutate(v)} />
        : s.key === "runtime.log_level" ? <Select id={id} value={asText} disabled={off} onChange={(v) => save.mutate(v)} options={LEVELS} />
        : (
          <form className={cn("flex w-full gap-2", Array.isArray(s.default) ? "flex-col items-start" : "items-center")} onSubmit={(e) => { e.preventDefault(); if (changed && !wrong) save.mutate(value); }}>
            {Array.isArray(s.default) ? <Textarea id={id} rows={2} value={text} disabled={!admin} placeholder="One folder per line" className="font-mono text-xs" onChange={(e) => setText(e.target.value)} />
              : <div className="relative min-w-0 flex-1"><Input id={id} value={text} disabled={!admin} inputMode={numeric ? "decimal" : "text"} aria-invalid={wrong || undefined} spellCheck={false} className={cn(numeric ? "tabular text-right" : "font-mono text-xs", unit && "pr-12")} onChange={(e) => setText(e.target.value)} />{unit && <span className="pointer-events-none absolute inset-y-0 right-2.5 grid place-items-center text-xs text-ink-3" aria-hidden>{unit}</span>}</div>}
            {changed && <Button type="submit" size="sm" variant="primary" busy={save.isPending} disabled={wrong}>Save</Button>}
          </form>
        )}
    </Row>
  );
}

export function RuntimeSettings({ keys }: { keys: string[] }) {
  const settings = useSettings();
  return <Loaded query={settings} what="The settings">{(all) => <>{keys.map((k) => { const s = all.find((x) => x.key === k); return s && <One key={k} setting={s} />; })}</>}</Loaded>;
}

/** Restarting is refused by the service while a task is running. */
export function Restart() {
  const admin = useCan("admin"), link = useUi((s) => s.link), restart = useAction(() => yantra.post("/api/v1/system/restart"), { stale: ["system", "devices", "apps", "settings"], done: "The runtime has restarted" });
  if (!admin) return null;
  return <Row label="Restart the runtime" help="Applications end and machines are disconnected for a moment. Nothing that was running is repeated."><Button busy={restart.isPending} disabled={link !== "online" && !restart.isPending} onClick={() => restart.mutate()}>Restart</Button></Row>;
}
export const AdminsOnly = () => <Note title="Only administrators can see this" />;
