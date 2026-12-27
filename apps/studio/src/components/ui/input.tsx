import { Check, ChevronDown } from "lucide-react";
import { Checkbox as CheckboxPrimitive, Select as SelectPrimitive, Switch as SwitchPrimitive } from "radix-ui";
import { useId, type ComponentProps, type KeyboardEvent, type ReactNode } from "react";
import { cn } from "@/lib/utils";

const box = "w-full rounded-md border border-line-strong bg-surface text-ink transition-colors placeholder:text-ink-3 hover:border-ink-3 focus-visible:border-accent-line focus-visible:outline-offset-0 disabled:bg-inset disabled:text-ink-3 aria-invalid:border-crit";

export function Input({ className, ...rest }: ComponentProps<"input">) {
  return <input className={cn(box, "h-8 px-2.5", rest.type === "number" && "tabular font-mono text-xs", className)} {...rest} />;
}
export function Textarea({ className, ...rest }: ComponentProps<"textarea">) {
  return <textarea className={cn(box, "resize-y px-2.5 py-2", className)} {...rest} />;
}

/** A label, its control, a hint and an error, connected for screen readers. */
export function Field({ label, hint, error, children, className }: { label: ReactNode; hint?: ReactNode; error?: ReactNode; className?: string; children: (ids: { id: string; "aria-describedby"?: string; "aria-invalid"?: true }) => ReactNode }) {
  const id = useId(), note = error ?? hint;
  return (
    <div className={cn("grid content-start gap-1", className)}>
      <label htmlFor={id} className="text-xs font-medium text-ink-2">{label}</label>
      {children({ id, ...(note ? { "aria-describedby": `${id}-note` } : {}), ...(error ? { "aria-invalid": true as const } : {}) })}
      {note && <p id={`${id}-note`} className={cn("text-xs", error ? "text-crit-ink" : "text-ink-3")}>{note}</p>}
    </div>
  );
}

export interface Option { value: string; label: ReactNode; disabled?: boolean; note?: string }
/** Radix refuses an empty value, so "" is stored under another name. */
const EMPTY = "\u0000";
export function Select({ value, onChange, options, placeholder = "Choose", className, size = "md", ...rest }: { value: string; onChange: (value: string) => void; options: Option[]; placeholder?: string; className?: string; size?: "sm" | "md"; id?: string; disabled?: boolean; "aria-label"?: string; "aria-describedby"?: string }) {
  const { disabled, ...trigger } = rest;
  return (
    <SelectPrimitive.Root value={value === "" && options.some((o) => o.value === "") ? EMPTY : value} onValueChange={(v) => onChange(v === EMPTY ? "" : v)} disabled={disabled ?? false}>
      <SelectPrimitive.Trigger className={cn(box, "flex items-center justify-between gap-2 text-left data-[placeholder]:text-ink-3", size === "sm" ? "h-7 px-2 text-xs" : "h-8 px-2.5", className)} {...trigger}>
        <span className="truncate"><SelectPrimitive.Value placeholder={placeholder} /></span>
        <ChevronDown className="size-3.5 shrink-0 stroke-[1.5] text-ink-3" aria-hidden />
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content position="popper" sideOffset={4} className="z-50 max-h-72 min-w-(--radix-select-trigger-width) max-w-96 overflow-hidden rounded-lg border bg-surface p-1 shadow-float data-[state=open]:animate-rise">
          <SelectPrimitive.Viewport>
            {options.map((o) => (
              <SelectPrimitive.Item key={o.value} value={o.value === "" ? EMPTY : o.value} disabled={o.disabled ?? false} className="flex min-h-8 cursor-pointer select-none items-center justify-between gap-4 rounded-sm px-2 py-1 outline-none data-[disabled]:cursor-not-allowed data-[highlighted]:bg-hover data-[disabled]:text-ink-3">
                <span className="grid"><SelectPrimitive.ItemText>{o.label}</SelectPrimitive.ItemText>{o.note && <span className="text-xs text-ink-3">{o.note}</span>}</span>
                <SelectPrimitive.ItemIndicator><Check className="size-3.5 text-accent-ink" aria-hidden /></SelectPrimitive.ItemIndicator>
              </SelectPrimitive.Item>
            ))}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}

export function Switch({ className, ...rest }: ComponentProps<typeof SwitchPrimitive.Root>) {
  return (
    <SwitchPrimitive.Root className={cn("inline-flex h-5 w-9 shrink-0 items-center rounded-full border border-line-strong bg-hover px-0.5 transition-colors data-[state=checked]:border-accent data-[state=checked]:bg-accent disabled:opacity-45", className)} {...rest}>
      <SwitchPrimitive.Thumb className="block size-3.5 rounded-full bg-ink-3 transition-transform duration-150 ease-out data-[state=checked]:translate-x-4 data-[state=checked]:bg-white" />
    </SwitchPrimitive.Root>
  );
}

export function Checkbox({ label, className, ...rest }: ComponentProps<typeof CheckboxPrimitive.Root> & { label: ReactNode }) {
  const id = useId();
  return (
    <div className={cn("flex items-start gap-2", className)}>
      <CheckboxPrimitive.Root id={id} className="mt-0.5 grid size-4 shrink-0 place-items-center rounded-sm border border-line-strong bg-surface data-[state=checked]:border-accent data-[state=checked]:bg-accent" {...rest}>
        <CheckboxPrimitive.Indicator><Check className="size-3 stroke-[2.5] text-white" aria-hidden /></CheckboxPrimitive.Indicator>
      </CheckboxPrimitive.Root>
      <label htmlFor={id}>{label}</label>
    </div>
  );
}

/** A few choices of which exactly one is active. */
export function Segmented<T extends string>({ value, onChange, options, label, className, ...ids }: { value: T; onChange: (value: T) => void; options: { value: T; label: ReactNode; title?: string }[]; label: string; className?: string; id?: string; "aria-describedby"?: string }) {
  const at = Math.max(0, options.findIndex((o) => o.value === value));
  const move = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const next = (at + step + options.length) % options.length;
    onChange(options[next]!.value);
    (e.currentTarget.children[next] as HTMLElement).focus();
  };
  return (
    <div role="radiogroup" aria-label={label} {...ids} onKeyDown={move} className={cn("inline-flex h-8 max-w-full items-stretch gap-0.5 overflow-x-auto rounded-md border border-line bg-inset p-0.5 [scrollbar-width:none]", className)}>
      {options.map((o, i) => (
        <button key={o.value} type="button" role="radio" tabIndex={i === at ? 0 : -1} aria-checked={o.value === value} title={o.title} onClick={() => onChange(o.value)}
          className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-sm px-2.5 text-xs font-medium whitespace-nowrap text-ink-2 transition-colors hover:text-ink aria-checked:bg-surface dark:aria-checked:bg-hover aria-checked:text-ink aria-checked:shadow-panel aria-checked:ring-1 aria-checked:ring-line-strong [&_svg]:size-3.5 [&_svg]:stroke-[1.5]">
          {o.label}
        </button>
      ))}
    </div>
  );
}
