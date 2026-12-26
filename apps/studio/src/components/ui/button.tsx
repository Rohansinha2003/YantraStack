import { cva, type VariantProps } from "class-variance-authority";
import { LoaderCircle } from "lucide-react";
import { Slot } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const styles = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-md border border-transparent font-medium transition-[background-color,border-color,color,transform] duration-100 ease-out active:scale-[0.985] disabled:pointer-events-none disabled:opacity-45 [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:stroke-[1.5]",
  {
    variants: {
      variant: {
        primary: "bg-accent text-white hover:bg-accent-press",
        /** Only for things that move a physical machine. */
        hot: "bg-hot text-navy hover:bg-hot-press",
        secondary: "border-line-strong bg-surface text-ink hover:bg-hover",
        ghost: "text-ink-2 hover:bg-hover hover:text-ink",
        danger: "border-line-strong bg-surface text-crit-ink hover:border-crit hover:bg-crit-wash",
      },
      size: { md: "h-8 px-3", sm: "h-7 px-2 text-xs [&_svg]:size-3.5", icon: "size-8", "icon-sm": "size-7 [&_svg]:size-3.5" },
    },
    defaultVariants: { variant: "secondary", size: "md" },
  },
);

export type ButtonProps = ComponentProps<"button"> & VariantProps<typeof styles> & { asChild?: boolean; busy?: boolean };

export function Button({ className, variant, size, asChild, busy, children, disabled, ...rest }: ButtonProps) {
  if (asChild) return <Slot.Root className={cn(styles({ variant, size }), className)} {...rest}>{children}</Slot.Root>;
  return (
    <button type="button" className={cn(styles({ variant, size }), className)} disabled={disabled || busy} aria-busy={busy || undefined} {...rest}>
      {busy && <LoaderCircle className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}
