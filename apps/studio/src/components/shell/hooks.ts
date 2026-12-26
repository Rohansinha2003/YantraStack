"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

/** One value kept in the address, so that a page can be linked to and reloaded. The browser changes the address at once, so several values can be set one after the other. */
export function useAddress(name: string, fallback: string): [string, (value: string | null) => void];
export function useAddress(name: string): [string | null, (value: string | null) => void];
export function useAddress(name: string, fallback: string | null = null): [string | null, (value: string | null) => void] {
  const params = useSearchParams();
  const set = useCallback((value: string | null) => {
    const next = new URLSearchParams(location.search);
    if (value === null || value === fallback) next.delete(name); else next.set(name, value);
    history.replaceState(null, "", `${location.pathname}${next.size ? `?${next}` : ""}`);
  }, [name, fallback]);
  return [params.get(name) ?? fallback, set];
}

/** The current time, renewed regularly while something on screen depends on it. */
export function useNow(every: number | null): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (every === null) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), every);
    return () => clearInterval(timer);
  }, [every]);
  return now;
}
