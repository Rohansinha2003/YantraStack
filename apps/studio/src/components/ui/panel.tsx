import { CircleAlert, CircleCheck, LoaderCircle, OctagonAlert, TriangleAlert } from "lucide-react";
import { Tabs as TabsPrimitive } from "radix-ui";
import { type ComponentProps, type ReactNode, useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import type { Tone } from "@/lib/words";
import { Button } from "./button.tsx";

export function Panel({ title, note, actions, children, className, flush }: { title?: ReactNode; note?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; flush?: boolean }) {
  return (
    <section className={cn("flex min-w-0 flex-col rounded-lg border bg-surface shadow-panel", className)}>
      {(title || actions) && (
        <header className="flex min-h-11 items-center justify-between gap-3 px-4 py-1.5">
          <div className="flex min-w-0 items-baseline gap-2"><h2 className="truncate text-base">{title}</h2>{note && <span className="truncate text-xs text-ink-3">{note}</span>}</div>
          {actions && <div className="flex shrink-0 items-center gap-1.5">{actions}</div>}
        </header>
      )}
      <div className={cn("min-h-0 min-w-0 flex-1", !flush && "px-4 pb-4", !flush && !title && !actions && "pt-4")}>{children}</div>
    </section>
  );
}

const TONES: Record<Tone, string> = { neutral: "text-ink-3", accent: "text-accent-ink", good: "text-good-ink", warn: "text-warn-ink", crit: "text-crit-ink", hot: "text-hot-ink" };
const DOTS: Record<Tone, string> = { neutral: "bg-ink-3", accent: "bg-accent-line", good: "bg-good", warn: "bg-warn", crit: "bg-crit", hot: "bg-hot" };
/** A state: always a mark and a word, never a colour alone. */
export function State({ tone, children, className }: { tone: Tone; children: ReactNode; className?: string }) {
  const Icon = tone === "crit" ? OctagonAlert : tone === "warn" ? TriangleAlert : null;
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap", className)}>
      {Icon ? <Icon className={cn("size-3.5 stroke-[1.75]", TONES[tone])} aria-hidden /> : <span className={cn("size-2 rounded-full", tone === "neutral" ? "border-[1.5px] border-ink-3" : DOTS[tone])} aria-hidden />}
      {children}
    </span>
  );
}
export const toneText = (tone: Tone) => TONES[tone];

export function Badge({ children, className, ...rest }: ComponentProps<"span">) {
  return <span className={cn("inline-flex h-5 items-center rounded-sm border bg-inset px-1.5 text-xs whitespace-nowrap text-ink-2", className)} {...rest}>{children}</span>;
}

export function Note({ tone = "neutral", title, children, className }: { tone?: "neutral" | "warn" | "crit" | "good" | "hot"; title?: ReactNode; children?: ReactNode; className?: string }) {
  const Icon = tone === "crit" ? OctagonAlert : tone === "warn" || tone === "hot" ? TriangleAlert : tone === "good" ? CircleCheck : CircleAlert;
  const look = { neutral: "bg-inset", warn: "bg-warn-wash", crit: "bg-crit-wash", good: "bg-good-wash", hot: "bg-hot-wash" }[tone];
  return (
    <div role={tone === "crit" ? "alert" : undefined} className={cn("flex gap-2.5 rounded-md border border-transparent px-3 py-2.5", look, className)}>
      <Icon className={cn("mt-0.5 size-4 shrink-0 stroke-[1.5]", TONES[tone])} aria-hidden />
      <div className="grid min-w-0 gap-0.5 break-words">{title && <p className="font-medium">{title}</p>}{children && <div className="text-ink-2">{children}</div>}</div>
    </div>
  );
}

export function Empty({ title, children, action, icon }: { title: ReactNode; children?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="grid justify-items-center gap-1 px-6 py-10 text-center">
      {icon && <div className="mb-2 text-ink-3 [&_svg]:size-8 [&_svg]:stroke-1">{icon}</div>}
      <p className="font-medium">{title}</p>
      {children && <div className="max-w-96 text-ink-2">{children}</div>}
      {action && <div className="mt-3 flex gap-2">{action}</div>}
    </div>
  );
}

export const Loading = ({ children = "Loading" }: { children?: ReactNode }) => (
  <div role="status" className="flex items-center justify-center gap-2 px-6 py-10 text-ink-3"><LoaderCircle className="size-4 animate-spin stroke-[1.5]" aria-hidden />{children}</div>
);

/** What a page shows while a request runs, when it failed, and when there is nothing. */
export function Loaded<T>({ query, children, empty, what }: { query: { data: T | undefined; error: Error | null; refetch: () => unknown }; children: (data: T) => ReactNode; empty?: ReactNode; what: string }) {
  if (query.data === undefined) {
    return query.error ? <Empty title={`${what} could not be loaded`} action={<Button size="sm" onClick={() => void query.refetch()}>Try again</Button>}>{query.error.message}</Empty> : <Loading />;
  }
  if (empty && Array.isArray(query.data) && query.data.length === 0) return <>{empty}</>;
  return <>{children(query.data)}</>;
}

/** Pairs of a name and a value. */
export function Facts({ items, className }: { items: [ReactNode, ReactNode][]; className?: string }) {
  return (
    <dl className={cn("grid grid-cols-[minmax(6.5rem,auto)_1fr] gap-x-4", className)}>
      {items.map(([name, value], i) => (
        <div key={i} className="col-span-2 grid grid-cols-subgrid border-t py-1.5 first:border-t-0">
          <dt className="text-ink-3">{name}</dt><dd className="min-w-0 break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** A box that scrolls sideways when its content is wider. As long as it does, the keyboard can reach it too. */
function Sideways({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null), [wide, setWide] = useState(false);
  useEffect(() => {
    const el = box.current!, watch = new ResizeObserver(() => setWide(el.scrollWidth > el.clientWidth));
    watch.observe(el);
    if (el.firstElementChild) watch.observe(el.firstElementChild);
    return () => watch.disconnect();
  }, []);
  return <div ref={box} className="focus-inset relative overflow-x-auto" {...(wide ? { tabIndex: 0, role: "group", "aria-label": "Table, wider than the screen" } : {})}>{children}</div>;
}

export function Table({ className, ...rest }: ComponentProps<"table">) {
  return <Sideways><table className={cn("w-full border-collapse text-left [&_td]:h-9 [&_td]:border-t [&_td]:px-3 [&_td]:py-1.5 [&_td:first-child]:pl-4 [&_td:last-child]:pr-4 [&_th]:h-8 [&_th]:px-3 [&_th]:text-xs [&_th]:font-medium [&_th]:whitespace-nowrap [&_th]:text-ink-3 [&_th:first-child]:pl-4 [&_th:last-child]:pr-4", className)} {...rest} /></Sideways>;
}

export function Tabs({ value, onChange, tabs, children, className, bar }: { value: string; onChange: (value: string) => void; tabs: { value: string; label: ReactNode; hidden?: boolean }[]; children: ReactNode; className?: string; bar?: string }) {
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => { list.current?.querySelector("[data-state=active]")?.scrollIntoView({ block: "nearest", inline: "center" }); }, [value]);
  return (
    <TabsPrimitive.Root value={value} onValueChange={onChange} className={cn("flex min-h-0 min-w-0 flex-col", className)}>
      <TabsPrimitive.List ref={list} className={cn("flex shrink-0 gap-4 overflow-x-auto border-b px-4", bar)}>
        {tabs.filter((t) => !t.hidden).map((t) => (
          <TabsPrimitive.Trigger key={t.value} value={t.value} className="focus-inset -mb-px h-10 border-b-2 border-transparent whitespace-nowrap text-ink-2 transition-colors hover:text-ink data-[state=active]:border-accent-line data-[state=active]:font-medium data-[state=active]:text-ink">{t.label}</TabsPrimitive.Trigger>
        ))}
      </TabsPrimitive.List>
      {children}
    </TabsPrimitive.Root>
  );
}
export function TabPanel({ className, ...rest }: ComponentProps<typeof TabsPrimitive.Content>) {
  return <TabsPrimitive.Content className={cn("min-h-0 flex-1 overflow-y-auto outline-none", className)} {...rest} />;
}

/** Progress, or a value against its limit. The fill carries the severity. */
export function Meter({ value, tone = "accent", label, className }: { value: number; tone?: Tone; label: string; className?: string }) {
  const part = Math.min(1, Math.max(0, value));
  return (
    <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(part * 100)} className={cn("h-1.5 w-full overflow-hidden rounded-full", { neutral: "bg-line", accent: "bg-accent-wash", good: "bg-good-wash", warn: "bg-warn-wash", crit: "bg-crit-wash", hot: "bg-hot-wash" }[tone], className)}>
      <div className={cn("h-full w-full origin-left rounded-full transition-transform duration-200 ease-out", DOTS[tone])} style={{ transform: `scaleX(${part})` }} />
    </div>
  );
}

export const Keycap = ({ children }: { children: ReactNode }) => <kbd className="inline-grid h-5 min-w-5 place-items-center rounded-sm border border-line-strong bg-inset px-1 font-mono text-[11px] text-ink-3">{children}</kbd>;
