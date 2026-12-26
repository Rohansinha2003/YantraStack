"use client";

import { ChevronRight } from "lucide-react";
import { useMemo, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Segmented, Select, Switch } from "@/components/ui/input";
import { Empty, Loaded, State, Table } from "@/components/ui/panel";
import { yantra } from "@/lib/api";
import { moment } from "@/lib/format";
import { cn } from "@/lib/utils";
import { capital, sentence, toneOf } from "@/lib/words";

const TOPICS = [{ value: "", label: "Everything" }, { value: "device.*", label: "Machines" }, { value: "task.*", label: "Tasks" }, { value: "app.*", label: "Applications" }, { value: "system.*", label: "Runtime" }, { value: "config.*", label: "Settings" }];
const SEVERITIES = [{ value: "", label: "All" }, { value: "warning,error,critical", label: "Warnings and errors" }, { value: "error,critical", label: "Errors" }] as const;
const bar = "flex shrink-0 flex-wrap items-center gap-2 border-b bg-surface px-4 py-2";

/** Everything that happened, from the database. */
export function Events() {
  const [topic, setTopic] = useState(""), [severity, setSeverity] = useState<(typeof SEVERITIES)[number]["value"]>(""), [open, setOpen] = useState<number | null>(null);
  const pages = useInfiniteQuery({
    queryKey: ["events", "list", topic, severity], initialPageParam: undefined as number | undefined, refetchInterval: 4_000,
    queryFn: ({ pageParam }) => yantra.get("/api/v1/events", { query: { topic, severity, limit: 100, ...(pageParam ? { before: pageParam } : {}) } }), getNextPageParam: (last) => last.next ?? undefined,
  });
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className={bar}><Select aria-label="About" className="w-40" value={topic} onChange={setTopic} options={TOPICS} /><Segmented label="Severity" value={severity} onChange={setSeverity} options={[...SEVERITIES]} /></div>
      <div className="min-h-0 flex-1 overflow-y-auto bg-surface">
        <Loaded query={{ data: pages.data?.pages.flatMap((p) => p.items), error: pages.error, refetch: pages.refetch }} what="The events" empty={<Empty title="No event matches" />}>{(items) => (
          <ol>{items.map((e) => (
            <li key={e.id} className="border-b">
              <button type="button" aria-expanded={open === e.id} onClick={() => setOpen(open === e.id ? null : e.id)} className="focus-inset grid w-full grid-cols-[1rem_9rem_0.875rem_minmax(0,1fr)_auto] items-baseline gap-2 px-4 py-1.5 text-left hover:bg-hover">
                <ChevronRight className={cn("size-3.5 self-center stroke-[1.5] text-ink-3 transition-transform", open === e.id && "rotate-90")} aria-hidden /><time className="tabular font-mono text-xs text-ink-3" dateTime={e.at}>{moment(e.at)}</time><State tone={toneOf(e.severity)}><span className="sr-only">{e.severity}</span></State><span className="break-words">{sentence(e)}</span><span className="font-mono text-xs text-ink-3">{e.topic}</span>
              </button>
              {open === e.id && <pre className="overflow-x-auto bg-inset px-12 py-3 font-mono text-xs">{JSON.stringify({ id: e.id, source: e.source, severity: e.severity, data: e.data }, null, 2)}</pre>}
            </li>
          ))}</ol>
        )}</Loaded>
        {pages.hasNextPage && <div className="p-3 text-center"><Button size="sm" busy={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>Show older</Button></div>}
      </div>
    </div>
  );
}

interface Entry { ts: string; level: string; component: string; message: string; fields?: Record<string, unknown> }
/** The structured log of the runtime, newest first. */
export function Logs() {
  const [level, setLevel] = useState(""), [component, setComponent] = useState(""), [follow, setFollow] = useState(true);
  const log = useQuery({ queryKey: ["logs", level, component], queryFn: () => yantra.get("/api/v1/logs", { query: { limit: 500, level, component } }) as Promise<unknown> as Promise<Entry[]>, refetchInterval: follow ? 2_000 : false });
  const every = useQuery({ queryKey: ["logs", "", ""], queryFn: () => yantra.get("/api/v1/logs", { query: { limit: 500 } }) as Promise<unknown> as Promise<Entry[]> }), components = useMemo(() => [...new Set(every.data?.map((e) => e.component))].sort(), [every.data]);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className={bar}>
        <Select aria-label="Least level" className="w-44" value={level} onChange={setLevel} options={[{ value: "", label: "Every level" }, { value: "info", label: "Information and above" }, { value: "warning", label: "Warnings and above" }, { value: "error", label: "Errors only" }]} />
        <Select aria-label="Part of the runtime" className="w-44" value={component} onChange={setComponent} options={[{ value: "", label: "Every part" }, ...components.map((c) => ({ value: c, label: capital(c) }))]} />
        <label className="ml-auto flex items-center gap-2 text-ink-2">Follow<Switch checked={follow} onCheckedChange={setFollow} /></label>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto bg-surface">
        <Loaded query={log} what="The log" empty={<Empty title="No line matches" />}>{(lines) => (
          <Table className="font-mono text-xs [&_td]:h-7 [&_td]:py-1 [&_td]:align-top [&_th]:font-sans"><thead className="sticky top-0 bg-surface"><tr><th>Time</th><th>Level</th><th>Part</th><th>Message</th></tr></thead>
            <tbody>{[...lines].reverse().map((l, i) => <tr key={`${l.ts}${i}`}><td className="tabular whitespace-nowrap text-ink-3">{moment(l.ts)}</td><td className="font-sans"><State tone={l.level === "error" ? "crit" : l.level === "warning" ? "warn" : "neutral"}>{l.level}</State></td><td className="text-ink-2">{l.component}</td><td className="w-full break-words">{l.message}{Object.keys(l.fields ?? {}).length > 0 && <span className="text-ink-3"> {Object.entries(l.fields!).map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`).join("  ")}</span>}</td></tr>)}</tbody></Table>
        )}</Loaded>
      </div>
    </div>
  );
}
