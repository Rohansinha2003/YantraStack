"use client";

import { useEffect } from "react";
import { usePreferences, prefer } from "@/lib/api";
import type { Units } from "@/lib/format";
import { useUi, type Theme } from "@/lib/store";

function apply(theme: Theme) {
  const dark = theme === "dark" || (theme === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset["theme"] = dark ? "dark" : "light";
  localStorage.setItem("yantra.theme", theme);
}
export function chooseTheme(theme: Theme) {
  useUi.getState().set({ theme });
  apply(theme);
  void prefer("theme", theme).catch(() => {});
}
export function chooseUnits(units: Units) {
  useUi.getState().set({ units });
  void prefer("units", units).catch(() => {});
}

/** Loads what the person chose earlier, on any browser. */
export function Preferences() {
  const saved = usePreferences().data, set = useUi((s) => s.set), theme = useUi((s) => s.theme);
  useEffect(() => {
    const t = (saved?.["theme"] ?? localStorage.getItem("yantra.theme") ?? "system") as Theme;
    set({ theme: t, ...(saved?.["units"] ? { units: saved["units"] as Units } : {}) });
    apply(t);
  }, [saved, set]);
  useEffect(() => {
    if (theme !== "system") return;
    const media = matchMedia("(prefers-color-scheme: dark)"), follow = () => apply("system");
    media.addEventListener("change", follow);
    return () => media.removeEventListener("change", follow);
  }, [theme]);
  return null;
}

/** "light" or "dark", for things that cannot use CSS colours. */
export function useShade(): "light" | "dark" {
  useUi((s) => s.theme);
  return typeof document !== "undefined" && document.documentElement.dataset["theme"] === "dark" ? "dark" : "light";
}
