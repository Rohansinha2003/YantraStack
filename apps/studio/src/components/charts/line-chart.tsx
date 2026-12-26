"use client";

import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { digitsFor, nearest, pieces, range, ticks, timeLabel, timeTicks, type At } from "@/lib/chart";
import { clock, moment, num, withUnit } from "@/lib/format";
import { cn } from "@/lib/utils";

export interface Line { name: string; slot: 1 | 2 | 3 | 4; points: At[] }
interface Props { lines: Line[]; unit: string; label: string; height?: number; domain?: [number, number]; span?: number; from?: number; to?: number; format?: (value: number) => string; limits?: { name: string; value: number }[]; stale?: boolean; compact?: boolean; className?: string }
const INK = { 1: "var(--series-1)", 2: "var(--series-2)", 3: "var(--series-3)", 4: "var(--series-4)" };

/** Values over time. Pointing or the arrow keys read exact values; `ChartTable` has the same numbers as a table. */
export function LineChart({ lines, unit, label, height = 180, domain, span, from, to, format, limits = [], stale, compact, className }: Props) {
  const box = useRef<HTMLDivElement>(null), id = useId(), [width, setWidth] = useState(0), [cursor, setCursor] = useState<number | null>(null);
  useLayoutEffect(() => {
    const el = box.current!, watch = new ResizeObserver(([e]) => setWidth(e!.contentRect.width));
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const write = format ?? ((v: number) => withUnit(num(v), unit));
  const all = lines.flatMap((l) => l.points), x0 = from ?? Math.min(...all.map((p) => p.at)), x1 = Math.max(to ?? Math.max(...all.map((p) => p.at)), x0 + 1000);
  const count = compact ? 2 : 4, [y0, y1] = domain ?? range([...all.map((p) => p.value), ...limits.map((l) => l.value)], span, count);
  const marks = ticks(y0, y1, count), mark = format ?? ((v: number) => withUnit(num(v, digitsFor((marks[1] ?? 1) - (marks[0] ?? 0))), unit)), left = Math.max(...marks.map((m) => mark(m).length)) * 6.6 + 12, right = compact ? 8 : 12, top = 8, bottom = 22;
  const w = Math.max(0, width - left - right), h = height - top - bottom;
  const X = (at: number) => left + ((at - x0) / (x1 - x0)) * w, Y = (v: number) => top + h - ((v - y0) / (y1 - y0 || 1)) * h;
  const shapes = useMemo(() => lines.map((l) => pieces(l.points.filter((p) => p.at >= x0 && p.at <= x1))), [lines, x0, x1]);
  const draw = (points: At[]) => points.map((p, i) => `${i ? "L" : "M"}${X(p.at).toFixed(1)} ${Y(p.value).toFixed(1)}`).join("");
  const longest = lines.reduce<Line | undefined>((a, b) => ((a?.points.length ?? 0) >= b.points.length ? a : b), undefined);
  const at = cursor === null || !longest ? undefined : nearest(longest.points, cursor)?.at;
  const values = at === undefined ? [] : lines.map((l) => ({ line: l, point: nearest(l.points, at) }));

  if (!all.length) return <div ref={box} style={{ height }} className={cn("grid place-items-center text-ink-3", className)}>No values recorded yet</div>;
  const step = (by: number) => {
    const points = longest!.points, i = at === undefined ? points.length - 1 : points.findIndex((p) => p.at === at);
    setCursor(points[Math.min(points.length - 1, Math.max(0, i + by))]!.at);
  };
  return (
    <div ref={box} className={cn("relative min-w-0 transition-opacity", stale && "opacity-60", className)}>
      {width > 0 && (
        <svg width={width} height={height} role="img" aria-label={`${label}. Use the arrow keys to read values.`} tabIndex={0} className="block touch-pan-y rounded-sm"
          onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setCursor(x0 + ((e.clientX - r.left - left) / w) * (x1 - x0)); }} onPointerLeave={() => setCursor(null)} onBlur={() => setCursor(null)}
          onKeyDown={(e) => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); step((e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 10 : 1)); } if (e.key === "Escape") setCursor(null); }}>
          <defs><clipPath id={id}><rect x={left} y={0} width={w + right} height={top + h} /></clipPath></defs>
          {marks.map((m) => <g key={m}><line x1={left} x2={left + w} y1={Y(m)} y2={Y(m)} stroke={m === marks[0] ? "var(--axis)" : "var(--grid)"} /><text x={left - 8} y={Y(m)} textAnchor="end" dominantBaseline="central" className="tabular fill-ink-3 font-mono text-[11px]">{mark(m)}</text></g>)}
          {timeTicks(x0, x1, Math.max(2, Math.floor(w / 90))).map((t) => { const x = X(t); return x > left + 14 && x < left + w - 14 && <text key={t} x={x} y={height - 6} textAnchor="middle" className="tabular fill-ink-3 font-mono text-[11px]">{timeLabel(t, x1 - x0)}</text>; })}
          <g clipPath={`url(#${id})`}>
            {lines.length === 1 && shapes[0]!.map((piece, i) => piece.length > 1 && <path key={i} d={`${draw(piece)}L${X(piece.at(-1)!.at).toFixed(1)} ${top + h}L${X(piece[0]!.at).toFixed(1)} ${top + h}Z`} fill={INK[lines[0]!.slot]} opacity={0.1} />)}
            {limits.map((l) => <g key={l.name}><line x1={left} x2={left + w} y1={Y(l.value)} y2={Y(l.value)} stroke="var(--ink-2)" strokeWidth={1.5} strokeDasharray="6 4" /><text x={left + w - 4} y={Y(l.value) - 5} textAnchor="end" className="fill-ink-2 text-[11px]">{l.name} {write(l.value)}</text></g>)}
            {lines.map((l, i) => shapes[i]!.map((piece, k) => <path key={`${l.name}${k}`} d={draw(piece)} fill="none" stroke={INK[l.slot]} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />))}
            {at === undefined && lines.map((l) => { const p = l.points.at(-1); return p && <circle key={l.name} cx={X(p.at)} cy={Y(p.value)} r={4} fill={INK[l.slot]} stroke="var(--surface)" strokeWidth={2} />; })}
          </g>
          {at !== undefined && <g><line x1={X(at)} x2={X(at)} y1={top} y2={top + h} stroke="var(--ink-3)" />{values.map(({ line, point }) => point && <circle key={line.name} cx={X(point.at)} cy={Y(point.value)} r={4.5} fill={INK[line.slot]} stroke="var(--surface)" strokeWidth={2} />)}</g>}
        </svg>
      )}
      {at !== undefined && (
        <div role="status" className="pointer-events-none absolute top-1 z-10 grid gap-0.5 rounded-md border bg-surface px-2.5 py-1.5 shadow-float" style={X(at) > left + w / 2 ? { right: width - X(at) + 10 } : { left: X(at) + 10 }}>
          <span className="tabular text-xs text-ink-3">{x1 - x0 > 86_400_000 ? moment(at) : clock(at)}</span>
          {values.map(({ line, point }) => point && <span key={line.name} className="flex items-center gap-1.5 whitespace-nowrap"><span className="h-0.5 w-3 rounded-full" style={{ background: INK[line.slot] }} aria-hidden /><strong className="tabular font-semibold">{write(point.value)}</strong><span className="text-ink-2">{line.name}</span></span>)}
        </div>
      )}
    </div>
  );
}

export function Legend({ lines }: { lines: Pick<Line, "name" | "slot">[] }) {
  return <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-2">{lines.map((l) => <li key={l.name} className="flex items-center gap-1.5"><span className="h-0.5 w-3.5 rounded-full" style={{ background: INK[l.slot] }} aria-hidden />{l.name}</li>)}</ul>;
}

/** The same numbers as the chart, newest first. */
export function ChartTable({ lines, unit, format, height = 180 }: Pick<Props, "lines" | "unit" | "format" | "height">) {
  const write = format ?? ((v: number) => withUnit(num(v), unit)), first = lines.reduce((a, b) => (a.points.length >= b.points.length ? a : b), lines[0]!);
  return (
    <div style={{ height }} className="overflow-auto" tabIndex={0}>
      <table className="tabular w-full text-left text-xs"><thead className="sticky top-0 bg-surface text-ink-3"><tr><th className="py-1 pr-4 font-medium">Time</th>{lines.map((l) => <th key={l.name} className="py-1 pr-4 text-right font-medium">{l.name}</th>)}</tr></thead>
        <tbody>{[...first.points].reverse().slice(0, 500).map((p) => <tr key={p.at} className="border-t"><td className="py-1 pr-4 whitespace-nowrap">{moment(p.at)}</td>{lines.map((l) => { const v = nearest(l.points, p.at); return <td key={l.name} className="py-1 pr-4 text-right">{v ? write(v.value) : "–"}</td>; })}</tr>)}</tbody></table>
    </div>
  );
}
