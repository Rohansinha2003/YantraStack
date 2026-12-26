import { cn } from "@/lib/utils";

/** Simulated or real? A dashed edge is simulated, a solid orange one is hardware, as in a technical drawing. */
export function Reality({ simulated, className, short }: { simulated: boolean; className?: string; short?: boolean }) {
  return (
    <span title={simulated ? "A simulation. Nothing physical moves." : "A physical device."} className={cn("inline-flex h-5 items-center rounded-sm px-1.5 text-xs font-medium whitespace-nowrap", simulated ? "border border-dashed border-accent-line text-accent-ink" : "border border-hot bg-hot-wash text-hot-ink", className)}>
      {simulated ? (short ? "Sim" : "Simulated") : "Hardware"}
    </span>
  );
}
export const edge = (simulated: boolean) => (simulated ? "border-dashed border-accent-line" : "border-solid border-hot");
