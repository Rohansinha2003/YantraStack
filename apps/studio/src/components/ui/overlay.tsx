"use client";

import { X } from "lucide-react";
import { Dialog as DialogPrimitive, DropdownMenu, Popover as PopoverPrimitive, Tooltip as TooltipPrimitive } from "radix-ui";
import { useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Button } from "./button.tsx";

export function Dialog({ open, onOpenChange, title, description, children, footer, wide }: { open: boolean; onOpenChange: (open: boolean) => void; title: ReactNode; description?: ReactNode; children?: ReactNode; footer?: ReactNode; wide?: boolean }) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-navy/45 data-[state=open]:animate-fade" />
        <DialogPrimitive.Content {...(description ? {} : { "aria-describedby": undefined })} onOpenAutoFocus={(e) => { const first = (e.currentTarget as HTMLElement).querySelector<HTMLElement>("[data-body] :is(input, textarea, button):not([hidden], :disabled), footer button"); if (first) { e.preventDefault(); first.focus(); } }} className={cn("fixed top-1/2 left-1/2 z-50 grid max-h-[86dvh] w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 grid-rows-[auto_1fr_auto] rounded-lg border bg-surface shadow-float data-[state=open]:animate-fade", wide ? "max-w-3xl" : "max-w-lg")}>
          <header className="flex items-start justify-between gap-4 px-5 pt-4 pb-3">
            <div className="grid gap-1">
              <DialogPrimitive.Title className="text-lg font-semibold">{title}</DialogPrimitive.Title>
              {description && <DialogPrimitive.Description className="text-ink-2">{description}</DialogPrimitive.Description>}
            </div>
            <DialogPrimitive.Close asChild><Button variant="ghost" size="icon-sm" aria-label="Close" className="-mr-2"><X /></Button></DialogPrimitive.Close>
          </header>
          <div data-body className="min-h-0 overflow-y-auto px-5 pb-4">{children}</div>
          {footer && <footer className="flex justify-end gap-2 border-t px-5 py-3">{footer}</footer>}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

/** Asks before something that cannot be undone. */
export function Confirm({ trigger, title, children, action, onConfirm, variant = "danger", disabled }: { trigger: ReactNode; title: string; children: ReactNode; action: string; onConfirm: () => void; variant?: "danger" | "primary" | "hot"; disabled?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <span className="contents" onClick={() => !disabled && setOpen(true)}>{trigger}</span>
      <Dialog open={open} onOpenChange={setOpen} title={title} footer={<>
        <Button onClick={() => setOpen(false)}>Keep as it is</Button>
        <Button variant={variant} onClick={() => { setOpen(false); onConfirm(); }}>{action}</Button>
      </>}>
        <div className="grid gap-2 text-ink-2">{children}</div>
      </Dialog>
    </>
  );
}

export function Tooltip({ text, children, side = "top" }: { text: ReactNode; children: ReactNode; side?: "top" | "right" | "bottom" | "left" }) {
  return (
    <TooltipPrimitive.Root>
      <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content side={side} sideOffset={6} collisionPadding={8} className="z-50 max-w-72 rounded-md bg-navy px-2 py-1 text-xs text-white shadow-float data-[state=delayed-open]:animate-fade dark:border dark:border-line-strong">{text}</TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  );
}
export const TooltipProvider = TooltipPrimitive.Provider;

export function Popover({ trigger, children, align = "end", className, onOpenChange }: { trigger: ReactNode; children: ReactNode; align?: "start" | "center" | "end"; className?: string; onOpenChange?: (open: boolean) => void }) {
  return (
    <PopoverPrimitive.Root {...(onOpenChange ? { onOpenChange } : {})}>
      <PopoverPrimitive.Trigger asChild>{trigger}</PopoverPrimitive.Trigger>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content align={align} sideOffset={6} collisionPadding={8} className={cn("z-50 rounded-lg border bg-surface shadow-float data-[state=open]:animate-rise", className)}>{children}</PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  );
}

export interface MenuItem { label: ReactNode; icon?: ReactNode; onSelect: () => void; danger?: boolean; disabled?: boolean }
export function Menu({ trigger, items, align = "end", header }: { trigger: ReactNode; items: (MenuItem | "line")[]; align?: "start" | "end"; header?: ReactNode }) {
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>{trigger}</DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align={align} sideOffset={4} collisionPadding={8} className="z-50 min-w-48 rounded-lg border bg-surface p-1 shadow-float data-[state=open]:animate-rise">
          {header && <div className="border-b px-2 pt-1 pb-2 mb-1">{header}</div>}
          {items.map((item, i) => item === "line" ? <DropdownMenu.Separator key={i} className="my-1 h-px bg-line" /> : (
            <DropdownMenu.Item key={i} disabled={item.disabled ?? false} onSelect={item.onSelect} className={cn("flex h-8 cursor-pointer items-center gap-2 rounded-sm px-2 outline-none select-none data-[disabled]:cursor-not-allowed data-[highlighted]:bg-hover data-[disabled]:opacity-45 [&_svg]:size-4 [&_svg]:stroke-[1.5] [&_svg]:text-ink-3", item.danger && "text-crit-ink")}>
              {item.icon}{item.label}
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
