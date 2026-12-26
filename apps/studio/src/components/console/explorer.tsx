"use client";

import { Search, Send } from "lucide-react";
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAddress } from "@/components/shell/hooks";
import { Button } from "@/components/ui/button";
import { Code } from "@/components/ui/code";
import { Field, Input, Segmented, Select, Textarea } from "@/components/ui/input";
import { Badge, Loaded, Note, State } from "@/components/ui/panel";
import { refresh, useAction, useDevices } from "@/lib/api";
import { bytes, duration } from "@/lib/format";
import { operations, sample, snippets, type Document, type Operation, type Prepared } from "@/lib/openapi";
import { cn } from "@/lib/utils";
import { capital } from "@/lib/words";

/** Every operation of the API, from its own description. What is sent here really happens. */
export function Explorer() {
  const doc = useQuery({ queryKey: ["openapi"], queryFn: async () => { const r = await fetch("/api/v1/openapi.json"); if (!r.ok) throw new Error(`The service answered with ${r.status}.`); return (await r.json()) as Document; }, staleTime: Infinity });
  return <Loaded query={doc} what="The API description">{(d) => <Browser doc={d} />}</Loaded>;
}

function Browser({ doc }: { doc: Document }) {
  const all = useMemo(() => operations(doc), [doc]), [chosen, choose] = useAddress("op", "get /api/v1/devices"), [text, setText] = useState(""), op = all.find((o) => o.id === chosen);
  const words = text.toLowerCase().split(/\s+/).filter(Boolean), found = all.filter((o) => words.every((w) => `${o.method} ${o.path} ${o.about}`.toLowerCase().includes(w))), groups = [...new Set(found.map((o) => o.group))];
  return (
    <div className="flex min-h-0 flex-1 max-lg:flex-col">
      <nav aria-label="Operations of the API" className="flex min-h-0 shrink-0 flex-col border-line bg-surface max-lg:h-56 max-lg:border-b lg:w-80 lg:border-r">
        <div className="relative border-b p-3"><Search className="pointer-events-none absolute top-5 left-5.5 size-4 stroke-[1.5] text-ink-3" aria-hidden /><Input aria-label="Search the API" placeholder="Search" className="pl-8" value={text} onChange={(e) => setText(e.target.value)} /></div>
        <div className="min-h-0 flex-1 overflow-y-auto pb-3">
          {groups.map((g) => <section key={g}><h2 className="sticky top-0 bg-surface px-4 pt-3 pb-1 text-xs font-medium text-ink-2">{capital(g)}</h2><ul>{found.filter((o) => o.group === g).map((o) => (
            <li key={o.id}><button type="button" onClick={() => choose(o.id)} aria-current={o.id === chosen ? "true" : undefined} className={cn("focus-inset grid w-full grid-cols-[3.25rem_1fr] items-baseline gap-2 px-4 py-1 text-left hover:bg-hover", o.id === chosen && "bg-accent-wash hover:bg-accent-wash")}><span className="font-mono text-[11px] text-ink-3">{o.method}</span><span className="truncate" title={o.path}>{o.about}</span></button></li>
          ))}</ul></section>)}
          {!found.length && <p className="px-4 py-6 text-center text-ink-3">Nothing matches</p>}
        </div>
      </nav>
      <div className="min-h-0 min-w-0 flex-1 overflow-y-auto p-5">{op ? <Request key={op.id} op={op} doc={doc} /> : <p className="text-ink-2">Choose an operation.</p>}</div>
    </div>
  );
}

function Request({ op, doc }: { op: Operation; doc: Document }) {
  const devices = useDevices().data, [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(op.parameters.map((p) => [p.name, p.in === "path" || p.required ? "" : String(p.schema.default ?? "")])));
  const [body, setBody] = useState(() => (op.body ? JSON.stringify(sample(op.body, doc.components.schemas), null, 2) : "")), [language, setLanguage] = useState("Terminal");
  const at = (name: string) => values[name] || (name === "device" ? (devices?.find((d) => d.link === "online") ?? devices?.[0])?.id ?? "" : "");
  const path = Object.fromEntries(op.parameters.filter((p) => p.in === "path").map((p) => [p.name, at(p.name)])), query = Object.fromEntries(op.parameters.filter((p) => p.in === "query" && values[p.name] !== "" && values[p.name] !== String(p.schema.default ?? "")).map((p) => [p.name, values[p.name]!]));
  const address = op.path.replace(/\{(\w+)\}/g, (_, n: string) => encodeURIComponent(path[n] ?? "")) + (Object.keys(query).length ? `?${new URLSearchParams(query)}` : ""), prepared: Prepared = { method: op.method, address, path: op.path, values: path, query, body: op.body ? body : null };
  const missing = Object.entries(path).filter(([, v]) => !v).map(([k]) => k);
  const send = useAction(async () => {
    if (op.body) JSON.parse(body);
    const started = performance.now(), r = await fetch(address, { method: op.method, ...(op.body ? { headers: { "content-type": "application/json" }, body } : {}) }), text = await r.text();
    let shown = text;
    try { shown = JSON.stringify(JSON.parse(text), null, 2); } catch { /* not JSON */ }
    return { status: r.status, ok: r.ok, ms: performance.now() - started, size: text.length, text: shown.length > 200_000 ? `${shown.slice(0, 200_000)}\n... ${shown.length - 200_000} more characters` : shown };
  }, { quiet: true, onDone: () => { if (op.method !== "GET") void refresh("devices", "tasks", "apps", "settings", "events"); } });
  const examples = snippets(prepared, typeof location === "undefined" ? "" : location.origin), danger = op.method === "DELETE";
  return (
    <div className="mx-auto grid max-w-4xl gap-5">
      <header className="grid gap-1.5"><h2 className="text-lg">{op.about}</h2><div className="flex items-center gap-2"><Badge className="font-mono">{op.method}</Badge><code className="min-w-0 break-all font-mono text-xs text-ink-2">{op.path}</code></div>{op.more && <p className="max-w-2xl text-ink-2">{op.more}</p>}</header>
      {op.upload ? <Note title="This operation takes a file">Send the package as the body of the request. In Studio, use the button on the page for applications or firmware.</Note> : (
        <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (!missing.length) send.mutate(); }}>
          {op.parameters.length > 0 && <div className="grid gap-3 sm:grid-cols-2">{op.parameters.map((p) => {
            const options = p.schema.enum?.map(String) ?? (p.schema.type === "boolean" ? ["true", "false"] : p.name === "device" ? devices?.map((d) => d.id) : undefined), set = (v: string) => setValues({ ...values, [p.name]: v });
            return <Field key={p.name} label={<><span className="font-mono">{p.name}</span>{p.in === "query" && !p.required && <span className="font-normal text-ink-3"> optional</span>}</>} hint={p.description}>{(ids) => options ? <Select {...ids} value={at(p.name)} onChange={set} options={[...(p.in === "path" || p.required ? [] : [{ value: "", label: "Not given" }]), ...options.map((o) => ({ value: o, label: o }))]} /> : <Input {...ids} value={values[p.name] ?? ""} onChange={(e) => set(e.target.value)} spellCheck={false} />}</Field>;
          })}</div>}
          {op.body && <Field label="Body">{(ids) => <Textarea {...ids} rows={Math.min(16, body.split("\n").length + 1)} className="font-mono text-xs leading-5" spellCheck={false} value={body} onChange={(e) => setBody(e.target.value)} />}</Field>}
          <div className="flex items-center gap-3"><Button type="submit" variant={danger ? "danger" : "primary"} busy={send.isPending} disabled={missing.length > 0}><Send aria-hidden />Send</Button>{missing.length > 0 ? <span className="text-ink-3">Needs {missing.join(", ")}</span> : op.method !== "GET" && <span className="text-ink-3">This is carried out, as with every other program that uses the API</span>}</div>
        </form>
      )}
      {send.error && <Note tone="crit" title="It was not sent">{send.error.message}</Note>}
      {send.data && <section className="grid gap-2" aria-label="Reply"><div className="flex items-center gap-3"><h3 className="text-base">Reply</h3><State tone={send.data.ok ? "good" : "crit"}>{send.data.status}</State><span className="text-ink-3">{duration(send.data.ms / 1000)}, {bytes(send.data.size)}</span></div><Code max="28rem">{send.data.text || "(empty)"}</Code></section>}
      {!op.upload && <section className="grid gap-2"><div className="flex items-center justify-between gap-3"><h3 className="text-base">The same request from a program</h3><Segmented label="Language" value={language} onChange={setLanguage} options={examples.map((e) => ({ value: e.name, label: e.name }))} /></div><Code>{examples.find((e) => e.name === language)!.code}</Code><p className="text-xs text-ink-3">Programs outside Studio need a token. Create one in Settings, Security.</p></section>}
    </div>
  );
}
