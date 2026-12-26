import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { Shell } from "@/components/shell/shell";
import { THEME_SCRIPT } from "@/lib/theme-script";
import "./globals.css";

export const metadata: Metadata = { title: { default: "Yantra Studio", template: "%s, Yantra Studio" }, description: "Install, watch and operate robots on this computer." };
export const viewport: Viewport = { themeColor: "#0a1426" };

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" data-theme="light" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} /></head>
      <body><Shell>{children}</Shell></body>
    </html>
  );
}
