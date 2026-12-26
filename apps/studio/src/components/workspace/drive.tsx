"use client";

import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Gamepad2 } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState, type PointerEvent } from "react";
import { Robot } from "@yantrastack/sdk";
import { edge } from "@/components/machine/reality";
import { Button } from "@/components/ui/button";
import { Note, State } from "@/components/ui/panel";
import { refresh, useCan, useDeviceState, yantra, type Capability } from "@/lib/api";
import { quantity, type Quantity } from "@/lib/format";
import { IDLE, isDriveKey, Steering, stickOf, velocity, type Reach, type Steered, type Stick } from "@/lib/steering";
import { useUi } from "@/lib/store";
import { cn } from "@/lib/utils";
import type { Device } from "@/lib/words";
import { ConfirmMotion, isArmed, NotArmed } from "./operation.tsx";

/** A pad can stand for a capability that is steered with a speed and a turn rate. */
export const isDrivable = (c: Capability) => c.steering != null && ["speed", "turn_rate"].every((name) => c.steering!.params[name]?.max != null && c.steering!.params[name]?.min != null);
/** Control over hardware is given back when nobody has used it for this long, so that a stray key moves nothing. */
const UNUSED_MS = 60_000;
/** Near the middle the pad means "stand still". */
const DEAD = 0.1;

/** Driving by hand. Letting go, leaving the page and losing the connection all stop the machine. */
export function Drive({ device, capability }: { device: Device; capability: Capability }) {
  const hot = !device.simulated, armed = isArmed(device), can = useCan("operator"), units = useUi((s) => s.units);
  const [taken, setTaken] = useState(false), [asking, setAsking] = useState(false), [stick, setStick] = useState<Stick | null>(null), [share, setShare] = useState(50), [state, setState] = useState<Steered>(IDLE);
  const pad = useRef<HTMLDivElement>(null), keys = useRef(new Set<string>()), steering = useRef<Steering | null>(null), help = useId(), limit = useId();
  const reach = (name: string) => capability.steering!.params[name] as unknown as Reach, speed = reach("speed"), turn = reach("turn_rate");
  const ready = device.link === "online" && can && (!hot || (armed && taken));
  const base = useDeviceState(device.link === "online" ? device.id : null, ["base"], 10)?.channels["base"] as { speed?: Quantity; turn_rate?: Quantity } | undefined;
  const stage = useUi((s) => (state.task ? s.progress[state.task]?.stage : undefined)), rolls = [base?.speed, base?.turn_rate].some((q) => Math.abs(Number(q?.value ?? 0)) > 0.02);
  const now = state.phase === "starting" ? <State tone="accent">Starting</State>
    : state.phase === "moving" ? (/^Held back/.test(stage ?? "") ? <State tone="warn">Held back by an obstacle</State> : <State tone={hot ? "hot" : "accent"}>Driving</State>)
    : rolls ? <State tone="accent">Slowing down</State> : <State tone="neutral">Standing still</State>;

  const move = useCallback((to: Stick | null) => {
    setStick(to);
    steering.current ??= new Steering({
      make: () => new Robot(yantra, device).tasks.create(capability.name, "linger" in capability.params ? { linger: { value: 2, unit: "s" } } : {}, { timeout_s: 600, on_busy: "reject" }),
      still: velocity([0, 0], 1, speed, turn), timeout_ms: capability.steering!.timeout_ms,
      changed: (s) => { setState(s); if (s.phase === "idle") void refresh("tasks", "query"); },
    });
    steering.current.hold(to && velocity(to, share / 100, speed, turn));
  }, [device, capability, share]); // eslint-disable-line react-hooks/exhaustive-deps
  const release = useCallback(() => { keys.current.clear(); setStick(null); steering.current?.hold(null); }, []);

  // Whatever takes the control out of the person's hands also stops the machine.
  useEffect(() => {
    const hidden = () => { if (document.hidden) release(); };
    window.addEventListener("blur", release);
    document.addEventListener("visibilitychange", hidden);
    return () => { window.removeEventListener("blur", release); document.removeEventListener("visibilitychange", hidden); release(); };
  }, [release]);
  useEffect(() => { if (!ready) release(); }, [ready, release]);
  useEffect(() => { if (hot && !armed) setTaken(false); }, [hot, armed]);
  useEffect(() => {
    if (!hot || !taken || stick) return;
    const timer = setTimeout(() => setTaken(false), UNUSED_MS);
    return () => clearTimeout(timer);
  }, [hot, taken, stick]);

  const point = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect(), half = box.width / 2 - 20, to = (v: number) => { const part = Math.max(-1, Math.min(1, v / half)); return Math.abs(part) < DEAD ? 0 : part; };
    move([to(e.clientX - box.left - box.width / 2), to(box.top + box.height / 2 - e.clientY)]);
  };
  const say = (q: Quantity | undefined) => (q ? quantity(q, { ...units, length: "m" }, q.unit === "m/s" ? 2 : undefined) : "–");
  const highest = velocity([0, 1], share / 100, speed, turn)["speed"] as Quantity;
  return (
    <div className="grid gap-3">
      <div className="flex gap-4">
        <div ref={pad} role="application" aria-label={`Drive ${device.id}`} aria-describedby={help} aria-disabled={!ready} tabIndex={ready ? 0 : -1}
          onPointerDown={(e) => { if (!ready || e.button !== 0) return; e.currentTarget.setPointerCapture(e.pointerId); point(e); }}
          onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) point(e); }}
          onLostPointerCapture={release} onContextMenu={(e) => e.preventDefault()} onBlur={release}
          onKeyDown={(e) => {
            if (!ready || !isDriveKey(e.code) || e.ctrlKey || e.metaKey || e.altKey) return e.key === "Escape" ? release() : undefined;
            e.preventDefault();
            if (!e.repeat) { keys.current.add(e.code); move(stickOf(keys.current)); }
          }}
          onKeyUp={(e) => { if (keys.current.delete(e.code)) { if (keys.current.size) move(stickOf(keys.current)); else release(); } }}
          className={cn("relative size-40 shrink-0 touch-none rounded-lg border bg-inset select-none", edge(device.simulated), ready ? "cursor-grab active:cursor-grabbing" : "opacity-60")}>
          <span className="absolute inset-x-3 top-1/2 h-px bg-line" aria-hidden /><span className="absolute inset-y-3 left-1/2 w-px bg-line" aria-hidden />
          {([[ArrowUp, "top-1.5 left-1/2 -translate-x-1/2"], [ArrowDown, "bottom-1.5 left-1/2 -translate-x-1/2"], [ArrowLeft, "left-1.5 top-1/2 -translate-y-1/2"], [ArrowRight, "right-1.5 top-1/2 -translate-y-1/2"]] as const).map(([Icon, at]) => <Icon key={at} className={cn("absolute size-3.5 bg-inset stroke-[1.5] text-ink-3", at)} aria-hidden />)}
          <span className={cn("absolute top-1/2 left-1/2 -mt-4 -ml-4 size-8 rounded-full border-2 border-surface shadow-panel", stick ? (hot ? "bg-hot" : "bg-accent") : "bg-ink-3")} style={{ transform: `translate(${(stick?.[0] ?? 0) * 60}px, ${(stick?.[1] ?? 0) * -60}px)` }} aria-hidden />
        </div>
        <dl className="grid min-w-0 content-between">
          <Reading name="Speed" value={say(base?.speed)} />
          <Reading name="Turning" value={say(base?.turn_rate)} />
          <div aria-live="polite"><dt className="sr-only">State</dt><dd>{now}</dd></div>
        </dl>
      </div>
      <div className="grid gap-1">
        <div className="flex items-baseline justify-between"><label htmlFor={limit} className="text-xs font-medium text-ink-2">Highest speed</label><span className="tabular font-mono text-xs">{say(highest)}</span></div>
        <input id={limit} type="range" min={10} max={100} step={10} value={share} aria-valuetext={say(highest)} disabled={!can} onChange={(e) => setShare(Number(e.target.value))} className="slider w-full" />
      </div>
      <p id={help} className="text-xs text-ink-3">{can ? "Hold the pad and drag, or press the arrow keys. The machine stops when you let go." : "Your role can watch, but not run tasks."}</p>
      {hot && !armed && <NotArmed device={device} />}
      {hot && armed && can && (taken
        ? <Button className="justify-self-start" onClick={() => setTaken(false)}>Give up control</Button>
        : <Button variant="hot" className="justify-self-start" onClick={() => setAsking(true)}><Gamepad2 aria-hidden />Take control</Button>)}
      {state.problem && <Note tone="crit" title="It does not follow">{state.problem}</Note>}
      {state.result && !state.result.ok && <Note tone={state.result.state === "cancelled" ? "neutral" : "crit"} title={{ cancelled: "The drive was cancelled", faulted: "Control was lost" }[state.result.state as string] ?? "The drive failed"}>{state.result.error?.message}</Note>}
      <ConfirmMotion open={asking} onOpenChange={setAsking} title={`Drive ${device.id} by hand`} action="Take control" onConfirm={() => { setTaken(true); requestAnimationFrame(() => pad.current?.focus()); }} />
    </div>
  );
}

const Reading = ({ name, value }: { name: string; value: string }) => <div><dt className="text-xs text-ink-3">{name}</dt><dd className="tabular font-mono text-lg">{value}</dd></div>;
