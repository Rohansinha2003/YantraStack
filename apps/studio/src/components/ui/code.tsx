"use client";

import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { toast } from "@/lib/store";
import { cn } from "@/lib/utils";
import { Button } from "./button.tsx";

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  const copy = () => navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); }, () => toast("warn", "The browser did not allow copying"));
  return <Button size="icon-sm" variant="ghost" aria-label={done ? "Copied" : label} title={label} onClick={() => void copy()}>{done ? <Check className="text-good-ink" /> : <Copy />}</Button>;
}

/** Text to read and to copy. */
export function Code({ children, className, max }: { children: string; className?: string; max?: string }) {
  return (
    <div className={cn("group relative min-w-0 rounded-md border bg-inset", className)}>
      <pre className="overflow-auto px-3 py-2.5 font-mono text-xs leading-5" style={max ? { maxHeight: max } : undefined} tabIndex={0}>{children}</pre>
      <div className="absolute top-1 right-1 rounded-md bg-inset"><CopyButton text={children} /></div>
    </div>
  );
}
