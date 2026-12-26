"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Schemas } from "@yantrastack/sdk";
import { useLive } from "@/lib/api";
import { clock, moment } from "@/lib/format";
import { cn } from "@/lib/utils";
import { capital, owner, plain, type Tone } from "@/lib/words";

export interface Line { at: string; kind: "start" | "out" | "error"; text: string; fields: Record<string, unknown> | null; /** A line of the program that a message is about. */ jump: number | null }

/** "2026-12-26T08:16:26.072Z ! text": the time, a mark, and what the program printed. */
export function parse(raw: string): Line {
  const m = /^(\S+) (---|!| ) ?(.*)$/s.exec(raw), at = m?.[1] ?? "", said = m?.[3] ?? raw;
  if (m?.[2] === "---") return { at, kind: "start", text: `Started by ${owner(/started by (\S+)/.exec(said)?.[1] ?? "somebody")}`, fields: null, jump: null };
  const jump = /File ".*\/main\.py", line (\d+)/.exec(said)?.[1];
  let text = said, fields: Line["fields"] = null;
  if (said.trimStart().startsWith("{")) try { const { message, ...rest } = JSON.parse(said) as Record<string, unknown>; if (typeof message === "string") { text = message; fields = rest; } } catch { /* not a structured line */ }
  return { at, kind: m?.[2] === "!" ? "error" : "out", text: text.replace(/^ /, ""), fields, jump: jump ? Number(jump) : null };
}
export const lastRun = (lines: Line[]) => lines.slice(lines.findLastIndex((l) => l.kind === "start") + 1);

/** What an application writes, as it writes it. The second value empties the view. */
export function useOutput(app: string | null): [Line[], () => void] {
  const [seen, setSeen] = useState<{ app: string | null; lines: Line[] }>({ app, lines: [] });
  useLive(app ? { what: "log", app } : null, ({ lines, first }) => setSeen((old) => ({ app, lines: [...(first || old.app !== app ? [] : old.lines), ...lines.map(parse)].slice(-2000) })));
  return [seen.app === app ? seen.lines : [], () => setSeen({ app, lines: [] })];
}

const OUTCOMES: Record<string, { text: string; tone: Tone }> = {
  completed: { text: "Finished", tone: "good" }, stopped: { text: "Stopped", tone: "neutral" }, memory_limit: { text: "Used too much memory", tone: "crit" }, runtime_restarted: { text: "Ended when the runtime restarted", tone: "warn" },
};
/** How a run ended. */
export function ended(run: Pick<Schemas["RunRecord"], "outcome" | "details">): { text: string; tone: Tone } {
  if (!run.outcome) return { text: "Running", tone: "accent" };
  return OUTCOMES[run.outcome] ?? { text: capital(run.details.exit?.text ?? plain(run.outcome)), tone: "crit" };
}

/** Lines with their time. Follows the newest line, unless somebody scrolled up to read. */
export function Output({ lines, onJump, children, className }: { lines: Line[]; onJump?: (line: number) => void; children?: ReactNode; className?: string }) {
  const box = useRef<HTMLDivElement>(null), follow = useRef(true);
  useEffect(() => { if (follow.current && box.current) box.current.scrollTop = box.current.scrollHeight; }, [lines]);
  return (
    <div ref={box} onScroll={(e) => { const b = e.currentTarget; follow.current = b.scrollHeight - b.scrollTop - b.clientHeight < 24; }} className={cn("focus-inset min-h-0 flex-1 overflow-auto p-3", className)} tabIndex={0} role="log" aria-label="Output">
      {children}
      <div className="font-mono text-xs leading-5">
        {lines.map((l, i) => l.kind === "start" ? (
          <p key={i} className={cn("flex items-center gap-3 font-sans text-ink-3 after:h-px after:flex-1 after:bg-line", i > 0 && "mt-3")}>{l.text}, {l.at && moment(l.at)}</p>
        ) : (
          <div key={i} className={cn("grid grid-cols-[4.5rem_1fr] gap-3 whitespace-pre-wrap", l.kind === "error" && "text-crit-ink")}>
            <span className="text-ink-3 select-none">{l.at && clock(l.at)}</span>
            <span className="min-w-0 break-words">{l.jump && onJump ? <button type="button" className="text-left underline decoration-dotted underline-offset-2" onClick={() => onJump(l.jump!)}>{l.text.replace(/".*\/main\.py"/, "main.py")}</button> : l.text}{l.fields && Object.keys(l.fields).length > 0 && <span className="text-ink-3"> {JSON.stringify(l.fields)}</span>}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
